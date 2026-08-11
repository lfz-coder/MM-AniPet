"""工具检索中间件（ToolRetrievalMiddleware）—— RAG 驱动的工具筛选 + 语义缓存。

本模块是四层工具可靠性架构**第二层：推理策略层**的中枢组件。

设计理念：
    问题：全部 22+ 个工具一次性传给 LLM → 上下文占用大、干扰多、准确率低
    方案：通过 RAG 检索，根据用户意图只注入最相关的 ~8 个的工具

工作流程（在 before_model 钩子中执行）：
    1. 从消息列表中提取最新的用户消息
    2. 语义缓存检查：将用户消息向量化 → 与缓存条目做余弦相似度匹配
    3. 缓存命中 → 直接复用 → 跳过 LLM 意图提炼和 RAG 检索
    4. 缓存未命中 → 用 LLM 将用户消息提炼为「意图摘要」
    5. 将意图摘要传给 ToolRetriever → 检索 top-K 相关工具名称
    6. 从工具集合中筛选出相关工具对象
    7. 将筛选后的工具注入 state，并写入语义缓存

语义缓存特性：
    - 语义匹配：使用 BGE-M3 向量化查询，余弦相似度 ≥ 0.92 即命中
    - TTL 过期：每个缓存条目 300 秒后自动失效
    - 会话隔离：按 user_id + thread_id 划分缓存命名空间
    - LRU 淘汰：每个会话最多 32 条缓存，超出时淘汰最久未使用条目
    - 优雅降级：向量化失败时回退到精确匹配，完全失败时跳过缓存

智能跳过：
    - 纯聊天（无工具调用意图）→ 不筛选，保留全量工具（LLM 自主判断）
    - 缓存命中 → 跳过 LLM 意图提炼 + RAG 检索（节省时间和 Token）

钩子位置：
    before_model: 在 LLM 调用前执行 → 筛选相关工具子集

新版 API（类方式 + state_schema）：
    继承 AgentMiddleware[AniPetState, ContextSchema]，设置 state_schema 类属性，
    让 before_model 钩子收到类型化的 AniPetState 而非 dict[str, Any]。

使用方式：
    from src.agent.middleware import ToolRetrievalMiddleware
    agent = create_agent(..., middleware=[ToolRetrievalMiddleware()])
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage, BaseMessage
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model, get_embedding_model
from src.agent.common.session import make_session_key
from src.agent.state import AniPetState
from src.agent.tools.retriever import retrieve_tools
from src.agent.tools.collection import get_tools_by_names


# ==========================================================================
# 配置常量
# ==========================================================================

# 每次注入 LLM 的最大工具数量（少即是多，减少干扰 → 提高准确率）
MAX_TOOLS_PER_CALL = 8

# 是否启用意图提炼（用 LLM 先把用户消息提炼为关键词再检索）
# 开启后检索更精准，但多一次 LLM 调用；关闭则直接用原始消息检索
ENABLE_INTENT_REFINEMENT = True

# ---------------------------------------------------------------------------
# 语义缓存配置
# ---------------------------------------------------------------------------

# 语义相似度阈值（余弦相似度 ≥ 此值即视为缓存命中，范围 [0, 1]）
SEMANTIC_SIMILARITY_THRESHOLD = 0.92

# 缓存条目 TTL（秒），过期自动淘汰
CACHE_TTL_SECONDS = 300  # 5 分钟

# 每个会话的最大缓存条目数（超出时 LRU 淘汰最久未使用的条目）
MAX_CACHE_ENTRIES_PER_SESSION = 32

# 是否启用语义缓存（False 时回退到精确字符串匹配）
ENABLE_SEMANTIC_CACHE = True


# ==========================================================================
# 用户意图提炼（可选优化）
# ==========================================================================

async def _refine_user_intent(
    user_message: str,
    messages: list[BaseMessage] | None = None,
) -> str:
    """用轻量级 LLM 调用将用户消息提炼为工具检索关键词，支持上下文指代消解。

    核心改进：当提供 messages 时，会从历史对话中提取上下文窗口，
    让 LLM 能够消解代词、省略和指代，生成完整无歧义的检索查询。

    工作模式：
        - 有上下文 + LLM 模式：根据对话历史改写模糊追问为完整查询
          例："过两天的是怎么样的" + 前文"查看明天的天气情况"
          → "查询后天天气情况"
        - 无上下文 + LLM 模式：与旧版行为一致，直接提取意图
        - 非 LLM 模式（ENABLE_INTENT_REFINEMENT=False）：拼接上下文后返回

    Args:
        user_message: 用户的最新消息文本
        messages: 完整对话历史（可选，用于上下文指代消解）

    Returns:
        str: 提炼后的意图关键词（用于向量检索）
    """
    # 过滤掉无效或过短的输入
    if not user_message or len(user_message.strip()) < 3:
        return user_message

    # 构建上下文窗口（仅当存在多轮对话时）
    context = ""
    if messages and len(messages) > 1:
        context = _build_context_window(messages, max_turns=3)

    # ------------------------------------------------------------------
    # 非 LLM 模式：直接拼接上下文 + 当前追问作为检索查询
    # ------------------------------------------------------------------
    if not ENABLE_INTENT_REFINEMENT:
        if context:
            return f"{context}\n当前追问：{user_message}"
        return user_message

    # ------------------------------------------------------------------
    # LLM 模式：用上下文做指代消解，改写为完整查询
    # ------------------------------------------------------------------
    try:
        from langchain_core.messages import SystemMessage

        if context:
            system_prompt = (
                "你是意图提取专家。根据对话历史上下文，"
                "将用户的追问改写为完整、无歧义的检索查询语句。"
                "消解代词、省略和指代，补全缺失的话题信息。"
                "用 5-15 个中文词概括。只输出关键词，不要其他内容。"
            )
            user_content = (
                f"对话历史：\n{context}\n\n"
                f"当前追问：{user_message[:300]}"
            )
        else:
            system_prompt = (
                "你是意图提取专家。从用户消息中提取核心任务意图，"
                "用 5-15 个中文词概括。只输出关键词，不要其他内容。"
            )
            user_content = user_message[:500]

        response = await model.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_content),
        ])
        refined = (response.content or "").strip()
        # 防止 LLM 返回过长内容
        return refined if refined and len(refined) <= 100 else user_message[:200]
    except Exception:
        # 提炼失败 → 降级：至少拼接上下文，不丢失话题信息
        if context:
            return f"{context}\n当前追问：{user_message}"
        return user_message


# ==========================================================================
# 语义缓存
# ==========================================================================

@dataclass
class _CacheEntry:
    """单条语义缓存条目。

    Attributes:
        query_text: 原始查询文本（用于精确字符串匹配回退）
        query_embedding: 查询文本的归一化向量（BGE-M3 / m3e dense embedding）
        tool_names: 该查询对应的工具名称列表
        timestamp: 创建时间戳（time.time()），用于 TTL 过期判定
        access_count: 命中次数（预留，可用于热度统计）
    """
    query_text: str
    query_embedding: np.ndarray
    tool_names: list[str]
    timestamp: float = field(default_factory=time.time)
    access_count: int = 0


class SemanticCache:
    """基于向量相似度的语义缓存。

    特性：
    - 语义匹配：BGE-M3 向量化查询 → 余弦相似度与缓存条目匹配
    - TTL 过期：超过 CACHE_TTL_SECONDS 的条目自动失效
    - 会话隔离：按 session_key 划分独立命名空间
    - LRU 淘汰：每会话最多 MAX_CACHE_ENTRIES_PER_SESSION 条
    - 优雅降级：向量化失败时回退到精确字符串匹配

    为什么不用 Redis？
    - AniPet 是桌面应用，非分布式服务，不需要外部缓存依赖
    - 进程内 dict + numpy 向量存储足够（< 32 条/会话，每条 1024 维 → ~128KB）
    - 零运维、零依赖、零网络开销
    """

    def __init__(
        self,
        ttl: int = CACHE_TTL_SECONDS,
        max_entries: int = MAX_CACHE_ENTRIES_PER_SESSION,
        similarity_threshold: float = SEMANTIC_SIMILARITY_THRESHOLD, # 向量余弦相似度达到或超过这个数字，就认为两句话语义差不多，缓存命中
    ):
        self._ttl = ttl
        self._max_entries = max_entries
        self._similarity_threshold = similarity_threshold
        # 会话命名空间 → LRU 条目列表
        # key: "{user_id}:{thread_id}"
        # value: list[_CacheEntry] — 按访问时间排序，末尾为最近使用
        self._cache: dict[str, list[_CacheEntry]] = {}

    # ------------------------------------------------------------------
    # 会话隔离
    # ------------------------------------------------------------------

    @staticmethod
    def _make_session_key(runtime: Runtime[ContextSchema] | None) -> str:
        """从 runtime 和当前 LangGraph 配置中提取会话标识符（委托给公共工具函数）。"""
        return make_session_key(runtime)

    # ------------------------------------------------------------------
    # 向量化
    # ------------------------------------------------------------------

    @staticmethod
    def _encode_query(query: str) -> np.ndarray | None:
        """将查询文本编码为稠密归一化向量。

        Args:
            query: 查询文本

        Returns:
            np.ndarray | None: 向量，失败时返回 None
        """
        try:
            embedding_model = get_embedding_model()
            embeddings = embedding_model.encode(
                [query],
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return embeddings[0]
        except Exception:
            return None

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def lookup(self, query: str, session_key: str) -> list[str] | None:
        """在语义缓存中查找与 query 语义相似的缓存条目。

        流程：
        1. 获取当前会话的缓存条目列表
        2. 原地过滤过期条目
        3. 向量化 query
        4. 逐个计算余弦相似度（内积，因为向量已 L2 归一化）
        5. 遍历全部候选，选取相似度最高且 ≥ 阈值的条目 → 命中，将该条目移到 LRU 末尾

        Args:
            query: 用户原始消息或提炼后的意图文本
            session_key: 会话标识符（{user_id}:{thread_id}）

        Returns:
            list[str] | None: 缓存命中的工具名称列表，未命中返回 None
        """
        entries = self._cache.get(session_key)
        if not entries:
            return None

        # 提前过滤过期条目（原地修改列表，保留对象引用，不破坏LRU顺序）
        now = time.time()
        entries[:] = [e for e in entries if now - e.timestamp <= self._ttl]
        if not entries:
            self._cache.pop(session_key, None)
            return None

        # 语义匹配：需向量化 query
        if not ENABLE_SEMANTIC_CACHE:
            return None

        query_emb = self._encode_query(query)
        if query_emb is None:
            # 向量化失败 → 回退到精确字符串匹配
            return self._exact_lookup(query, entries)

        # 余弦相似度匹配（向量已 L2 归一化，内积 = 余弦相似度）
        best_idx: int | None = None
        best_similarity = 0.0
        for i, entry in enumerate(entries):
            similarity = float(np.dot(entry.query_embedding, query_emb))
            if similarity >= self._similarity_threshold and similarity > best_similarity:
                best_similarity = similarity
                best_idx = i

        if best_idx is not None:
            hit_entry = entries.pop(best_idx)
            hit_entry.access_count += 1
            # 如需滑动TTL(访问续期)打开下面一行
            # hit_entry.timestamp = time.time()
            entries.append(hit_entry)
            return hit_entry.tool_names

        return None

    def _exact_lookup(self, query: str, entries: list[_CacheEntry]) -> list[str] | None:
        """精确字符串匹配（语义缓存不可用时的回退策略）。

        遍历缓存条目，检查 query 是否与条目的 query_text 完全相同。
        匹配成功时将条目移到 LRU 末尾（最近使用）并更新访问计数。

        Args:
            query: 用户原始消息文本
            entries: 当前会话的有效缓存条目列表

        Returns
            list[str] | None: 精确匹配命中的工具名称列表，未命中返回 None
        """
        for i, entry in enumerate(entries):
            if entry.query_text == query:
                entry.access_count += 1
                entries.pop(i)
                entries.append(entry)
                return entry.tool_names
        return None

    # ------------------------------------------------------------------
    # 存储
    # ------------------------------------------------------------------

    def store(self, query: str, session_key: str, tool_names: list[str]):
        """将查询结果写入语义缓存。

        Args:
            query: 查询文本（用于计算向量）
            session_key: 会话标识符
            tool_names: 该查询对应的工具名称列表
        """
        if not ENABLE_SEMANTIC_CACHE:
            return

        query_emb = self._encode_query(query)
        if query_emb is None:
            return  # 向量化失败 → 不缓存

        entry = _CacheEntry(
            query_text=query,
            query_embedding=query_emb,
            tool_names=list(tool_names),
        )

        if session_key not in self._cache:
            self._cache[session_key] = []

        entries = self._cache[session_key]
        entries.append(entry)

        # LRU 淘汰：超出容量时移除最久未使用的条目（列表头部）
        while len(entries) > self._max_entries:
            entries.pop(0)

    # ------------------------------------------------------------------
    # 维护
    # ------------------------------------------------------------------

    def evict_session(self, session_key: str):
        """手动清空指定会话的缓存（如用户登出时调用）。

        Args:
            session_key: 会话标识符
        """
        self._cache.pop(session_key, None)

    def prune_expired(self):
        """清理所有会话中的过期条目。

        调用频率：每次 abefore_model 时调用（开销极低，仅遍历少量条目）。
        确保长时间运行的进程不会累积死缓存。
        """
        now = time.time()
        expired_keys: list[str] = []
        for key, entries in self._cache.items():
            # entries[:] = ... 原地修改列表，不换新对象，保留剩余元素的LRU先后顺序
            entries[:] = [e for e in entries if now - e.timestamp <= self._ttl]
            if not entries:
                expired_keys.append(key)
        for key in expired_keys:
            del self._cache[key]

    def stats(self) -> dict[str, Any]:
        """返回缓存统计信息（用于调试和监控）。

        Returns:
            dict: 包含 total_sessions, total_entries, hit_rate 等统计
        """
        total_entries = sum(len(v) for v in self._cache.values())
        total_hits = sum(e.access_count for entries in self._cache.values() for e in entries)
        return {
            "total_sessions": len(self._cache),
            "total_entries": total_entries,
            "total_hits": total_hits,
            "ttl_seconds": self._ttl,
            "max_entries_per_session": self._max_entries,
            "similarity_threshold": self._similarity_threshold,
        }


# ==========================================================================
# 全局语义缓存实例（进程级单例）
# ==========================================================================

_semantic_cache = SemanticCache()


# ==========================================================================
# 工具函数：提取用户消息
# ==========================================================================

def _extract_user_message(messages: list[BaseMessage]) -> str:
    """从消息列表中提取最新一条用户消息的文本内容。

    支持两种消息格式：
    - 纯文本：HumanMessage(content="帮我找一下昨天的日志")
    - 多模态：HumanMessage(content=[{"type": "text", "text": "描述这张图片"}, ...])

    Args:
        messages: LangChain 消息列表

    Returns:
        str: 最新用户消息的文本内容，没有则返回空字符串
    """
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            content = msg.content
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                text_parts = [
                    block.get("text", "")
                    for block in content
                    if isinstance(block, dict) and "text" in block
                ]
                return " ".join(text_parts)
            break  # 最新 HumanMessage 的 content 不是 str 也不是 list → 放弃
    return ""


# ==========================================================================
# 上下文窗口构建 —— 解决 RAG 检索的语义断裂问题
# ==========================================================================

def _extract_message_text(msg: BaseMessage) -> str:
    """从任意 LangChain 消息对象提取纯文本内容。

    支持纯文本和多模态（content 为 list[dict]）两种格式。

    Args:
        msg: LangChain 消息对象（HumanMessage / AIMessage / ToolMessage 等）

    Returns:
        str: 提取的文本内容，失败返回空字符串
    """
    content = getattr(msg, 'content', '')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and "text" in block
        ]
        return " ".join(parts)
    return ""


def _build_context_window(
    messages: list[BaseMessage],
    max_turns: int = 3,
    max_chars: int = 600,
) -> str:
    """从消息历史构建最近 N 轮对话上下文窗口。

    用于给 RAG 检索和意图提炼提供话题上下文，
    解决用户省略主语 / 使用代词 / 指代不明时的语义断裂问题。

    典型场景：
        用户第1轮：查看明天的天气情况
        助手第1轮：明天北京晴转多云…
        用户第2轮：过两天的是怎么样的
        →
        上下文窗口：
          用户：查看明天的天气情况
          助手：明天北京晴转多云…
          用户：过两天的是怎么样的

    Args:
        messages: 完整消息列表（按时间正序排列）
        max_turns: 最多取最近 N 轮对话（一轮 = 用户消息 + 助手回复）
        max_chars: 上下文文本最大字符数，超出时截断

    Returns:
        str: 格式化的对话上下文文本，无历史则返回空字符串
    """
    if not messages or len(messages) <= 1:
        return ""

    turns: list[str] = []
    char_count = 0

    # 从后往前遍历，收集最近 N 轮对话
    for msg in reversed(messages):
        if len(turns) >= max_turns * 2:  # 每轮 = 用户消息 + 助手回复，最多两条
            break
        if char_count >= max_chars:
            break

        if isinstance(msg, HumanMessage):
            text = _extract_message_text(msg)
            if text and text.strip():
                line = f"用户：{text}"
                turns.append(line)
                char_count += len(line)
        elif turns and hasattr(msg, 'content'):
            # 只在已收集到用户消息后才收集助手回复（提供话题上下文）
            text = _extract_message_text(msg)
            if text and text.strip():
                # 助手回复截断到 100 字符，只保留关键语义信号
                short = text[:100] + "…" if len(text) > 100 else text
                line = f"助手：{short}"
                turns.append(line)
                char_count += len(line)

    if not turns:
        return ""

    # 反转回时间正序
    turns.reverse()
    return "\n".join(turns)


# ==========================================================================
# ToolRetrievalMiddleware
# ==========================================================================

class ToolRetrievalMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """工具检索中间件 —— RAG 驱动的工具筛选 + 语义缓存 + MCP 动态注入。

    在每次 LLM 调用前（before_model），从全部工具中筛选
    最相关的 ~8 个，减少 LLM 上下文干扰，提高工具调用准确率。

    三个钩子协同工作：
        abefore_model:    RAG 检索 → 产出精选工具列表 → 写入 state._active_tools
        awrap_model_call: 读 _active_tools → 替换 request.tools → LLM 只看到精选工具
        awrap_tool_call:  拦截 mcp__* 工具 → MCP adapter 执行（不在 ToolNode 中）

    设计原则：
        - "少即是多"：只注入相关工具 → 干扰少 → 准确率高
        - "优雅降级"：检索失败时回退到全量工具（保底，不阻塞）
        - "智能跳过"：纯聊天场景可跳过检索、语义缓存命中可跳过 LLM 调用
        - "会话隔离"：不同用户/对话的缓存互不干扰（隐私 + 准确性）
        - "MCP 平权"：MCP 工具与原生工具经过同一 RAG 管线

    新版 API：state_schema = AniPetState 让 state 参数获得完整类型提示。
    """

    state_schema = AniPetState

    async def abefore_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 调用前：根据用户意图筛选相关工具子集。

        执行流程：
        1. 提取最新的用户消息
        2. 语义缓存查找（相同用户 + 相同 thread 内做语义匹配）
        3. 缓存命中 → 直接返回缓存的工具列表
        4. 意图提炼 → 向量检索 → 得到相关工具名称列表
        5. 从工具集合中按名称筛选
        6. 写入语义缓存
        7. 将筛选后的工具存入 state["_active_tools"]

        跳过条件：
        - 没有用户消息（如纯 SystemMessage 场景）

        Args:
            state: 当前 Agent 状态（AniPetState，含 messages）
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 如果筛选了工具，返回 {"_active_tools": [...]}
                         返回 None 表示不做处理（保留全量工具）
        """
        # 惰性加载 MCP —— 首次请求时在 event loop 内完成初始化
        from src.agent.mcp.adapter import ensure_mcp_loaded
        await ensure_mcp_loaded()

        messages: list[BaseMessage] = list(state["messages"])
        if not messages:
            return None

        # 提取最新的用户消息
        user_message = _extract_user_message(messages)
        if not user_message or not user_message.strip():
            return None  # 没有用户消息，不筛选

        # 会话隔离键
        session_key = SemanticCache._make_session_key(runtime)

        # 定期清理过期缓存（极低成本，仅遍历少量条目）
        _semantic_cache.prune_expired()

        # ------------------------------------------------------------------
        # 语义缓存查找
        # ------------------------------------------------------------------
        cached_tool_names = _semantic_cache.lookup(user_message, session_key)
        if cached_tool_names is not None:
            filtered = get_tools_by_names(cached_tool_names)
            if filtered:
                try:
                    from langgraph.config import get_stream_writer
                    writer = get_stream_writer()
                    writer({
                        "type": "retrieval",
                        "cache": "hit",
                        "tool_count": len(filtered),
                    })
                except Exception:
                    pass
                return {"_active_tools": filtered}
            # 缓存的工具名全都不再可用（如 MCP 工具断连）→ 继续走检索流程

        # ------------------------------------------------------------------
        # 缓存未命中 → 完整检索流程
        # ------------------------------------------------------------------

        # 步骤 1：提炼用户意图（带对话历史上下文做指代消解）
        refined_query = await _refine_user_intent(user_message, messages)

        # 步骤 2：向量检索 top-K 工具
        try:
            tool_names = retrieve_tools(
                query=refined_query,
                top_k=MAX_TOOLS_PER_CALL,
                include_fallback=True,
            )
        except Exception:
            # 检索失败：回退到全量工具（优雅降级）
            return None

        if not tool_names:
            return None

        # 步骤 3：按名称筛选工具对象
        filtered_tools = get_tools_by_names(tool_names)
        if not filtered_tools:
            return None  # 如果筛选结果为空，保留全量工具

        # 步骤 4：写入语义缓存
        # 用 user_message 而非 refined_query 作为缓存键的向量输入：
        # lookup 在意图提炼之前用 user_message 查询 → store 必须用同样的文本
        # 确保缓存查找和存储使用一致的向量化输入
        _semantic_cache.store(user_message, session_key, tool_names)

        # 步骤 5：将筛选后的工具存入 state
        try:
            from langgraph.config import get_stream_writer
            writer = get_stream_writer()
            writer({
                "type": "retrieval",
                "cache": "miss",
                "tool_count": len(filtered_tools),
            })
        except Exception:
            pass
        return {"_active_tools": filtered_tools}

    # =====================================================================
    # 动态工具注入（awrap_model_call）—— RAG 检索结果在此刻真正生效
    # =====================================================================

    async def awrap_model_call(self, request, handler):
        """替换 request.tools 为 RAG 检索筛选后的工具子集。

        RAG 检索命中时：request.tools = RAG 精选工具（含 MCP）
        RAG 检索跳过时：request.tools = 默认原生工具 + MCP 工具（不丢失外部能力）
        """
        active_tools = request.state.get("_active_tools")
        if active_tools:
            request = request.override(tools=list(active_tools))
        else:
            # RAG 跳过（无用户消息/检索失败）→ 追加 MCP 工具，不让外部能力丢失
            from src.agent.mcp.adapter import get_mcp_tools
            mcp = get_mcp_tools()
            if mcp:
                request = request.override(tools=list(request.tools) + mcp)
        return await handler(request)

    # =====================================================================
    # MCP 工具执行拦截（awrap_tool_call）—— 动态工具不在 ToolNode 中
    # =====================================================================

    async def awrap_tool_call(self, request, handler):
        """拦截 MCP 工具调用，委托给 MCP adapter 执行。

        MCP 工具未在 ToolNode 中注册（图编译时只有原生工具），
        因此必须在此拦截 mcp__* 调用并自行执行。

        原生工具 → handler(request) → ToolNode 正常执行
        MCP 工具  → MCP executor 直接执行
        """
        name = request.tool_call["name"]
        if name.startswith("mcp__"):
            from langchain_core.messages import ToolMessage
            from src.agent.mcp.adapter import get_mcp_executor
            executor = get_mcp_executor(name)
            if executor is not None:
                try:
                    result = await executor(**request.tool_call["args"])
                    return ToolMessage(
                        content=result,
                        tool_call_id=request.tool_call["id"],
                        name=name,
                    )
                except Exception as e:
                    return ToolMessage(
                        content=f"MCP 工具执行失败 [{name}]: {e}",
                        tool_call_id=request.tool_call["id"],
                        name=name,
                    )
            return ToolMessage(
                content=f"MCP 工具未找到: {name}",
                tool_call_id=request.tool_call["id"],
                name=name,
            )
        # 原生工具 → ToolNode 执行
        return await handler(request)
