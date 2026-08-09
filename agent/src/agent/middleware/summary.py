"""对话摘要中间件（SummaryMiddleware）。

基于 LangChain AgentMiddleware，在 Agent 循环的 before_model 阶段
自动管理长对话上下文 —— 旧对话 → 语义摘要，新对话 → 保留原文。

这替代了旧 node/chat.py 的手写摘要逻辑，采用官方中间件模式：

钩子位置：
    before_model: 检查消息队列长度 → 超阈值则摘要旧消息 + 裁剪
    after_agent:  将摘要保存到 LangGraph Store（跨线程记忆）

配置：
    MAX_RECENT_TURNS: 始终保留原文的最近对话轮数（默认 4）
    MAX_CONTEXT_TOKENS: LLM 上下文 Token 预算（默认 4000）

Store 策略（与旧 chat_node 一致）：
    - 只存摘要这份关键信息，不存每轮对话原文
    - InMemoryStore 在线程间共享，新 thread 可读旧 thread 的摘要
    - Store 定位为"跨线程关键信息传递"，不是"对话日志"

新版 API（类方式 + state_schema）：
    state_schema = AniPetState 让 before_model / after_agent 钩子
    收到类型化的 AniPetState 而非 dict[str, Any]。

使用方式：
    from src.agent.middleware import SummaryMiddleware
    agent = create_agent(..., middleware=[SummaryMiddleware()])
"""

"""
    效果:    
    原始消息列表（假设有7轮对话，超过阈值）
    # 阈值设定：MIN_RECENT_TURNS = 4（保留最近4轮）
    messages = [
        # ========== 系统消息 ==========
        SystemMessage(content="你是一个天气助手，可以查询天气、温度、空气质量"),
        
        # ========== 第1轮：纯对话 ==========
        HumanMessage(content="你好"),
        AIMessage(content="你好！请问需要查询哪里的天气？"),
        
        # ========== 第2轮：工具调用（北京天气） ==========
        HumanMessage(content="北京今天天气怎么样？"),
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_001",
                "name": "get_weather",
                "args": {"city": "北京", "date": "2026-08-08"}
            }]
        ),
        ToolMessage(
            content="北京今天晴天，气温25-32°C，空气质量良",
            tool_call_id="call_001"
        ),
        AIMessage(content="北京今天晴天，气温25-32°C，空气质量良，适合户外活动。"),
        
        # ========== 第3轮：纯对话 ==========
        HumanMessage(content="那上海呢？"),
        AIMessage(content="上海今天多云，气温26-30°C，空气质量优。"),
        
        # ========== 第4轮：工具调用（深圳天气） ==========
        HumanMessage(content="深圳天气如何？"),
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_002",
                "name": "get_weather",
                "args": {"city": "深圳", "date": "2026-08-08"}
            }]
        ),
        ToolMessage(
            content="深圳今天阵雨，气温27-31°C，湿度80%",
            tool_call_id="call_002"
        ),
        AIMessage(content="深圳今天有阵雨，气温27-31°C，湿度较大，建议带伞。"),
        
        # ========== 第5轮：工具调用（广州+空气质量） ==========
        HumanMessage(content="广州天气和空气质量怎么样？"),
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_003",
                "name": "get_weather",
                "args": {"city": "广州", "date": "2026-08-08"}
            }]
        ),
        ToolMessage(
            content="广州今天多云转晴，气温28-33°C",
            tool_call_id="call_003"
        ),
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_004",
                "name": "get_air_quality",
                "args": {"city": "广州"}
            }]
        ),
        ToolMessage(
            content="广州空气质量指数AQI=85，等级良",
            tool_call_id="call_004"
        ),
        AIMessage(content="广州今天多云转晴，气温28-33°C，空气质量良（AQI 85），适合出行。"),
        
        # ========== 第6轮：纯对话 ==========
        HumanMessage(content="那哪个城市最适合旅游？"),
        AIMessage(content="根据天气情况，北京和广州天气都不错，但北京更晴朗。"),
        
        # ========== 第7轮：纯对话 ==========
        HumanMessage(content="好的，谢谢"),
        AIMessage(content="不客气！祝您旅途愉快！"),
    ]
    
    ///////////////////////////////////////////////////////////////////
    Step 1: _messages_to_pairs() 处理
    ///////////////////////////////////////////////////////////////////
    # 调用 _messages_to_pairs(messages)
    
    pairs, unpaired = _messages_to_pairs(messages)
    
    # 结果：
    pairs = [
        # 第1轮（纯对话）
        ("你好", "你好！请问需要查询哪里的天气？"),
        
        # 第3轮（纯对话）
        ("那上海呢？", "上海今天多云，气温26-30°C，空气质量优。"),
        
        # 第6轮（纯对话）
        ("那哪个城市最适合旅游？", "根据天气情况，北京和广州天气都不错，但北京更晴朗。"),
        
        # 第7轮（纯对话）
        ("好的，谢谢", "不客气！祝您旅途愉快！"),
    ]
    
    unpaired = [
        # ===== 第2轮（北京天气 - 工具调用） =====
        HumanMessage(content="北京今天天气怎么样？"),
        AIMessage(tool_calls=[{"id": "call_001", "name": "get_weather", ...}]),
        ToolMessage(content="北京今天晴天...", tool_call_id="call_001"),
        AIMessage(content="北京今天晴天，气温25-32°C..."),
        
        # ===== 第4轮（深圳天气 - 工具调用） =====
        HumanMessage(content="深圳天气如何？"),
        AIMessage(tool_calls=[{"id": "call_002", "name": "get_weather", ...}]),
        ToolMessage(content="深圳今天阵雨...", tool_call_id="call_002"),
        AIMessage(content="深圳今天有阵雨，气温27-31°C..."),
        
        # ===== 第5轮（广州天气+空气质量 - 多工具调用） =====
        HumanMessage(content="广州天气和空气质量怎么样？"),
        AIMessage(tool_calls=[{"id": "call_003", "name": "get_weather", ...}]),
        ToolMessage(content="广州今天多云转晴...", tool_call_id="call_003"),
        AIMessage(tool_calls=[{"id": "call_004", "name": "get_air_quality", ...}]),
        ToolMessage(content="广州空气质量指数AQI=85...", tool_call_id="call_004"),
        AIMessage(content="广州今天多云转晴，气温28-33°C，空气质量良..."),
    ]
    
    ///////////////////////////////////////////////////////////////////
    Step 2: 生成摘要（压缩旧轮次）
    ///////////////////////////////////////////////////////////////////
    
    因为 len(pairs) = 4，刚好等于阈值 MIN_RECENT_TURNS = 4，所以不需要摘要。
    但如果超过阈值，比如 pairs 有 6 轮，则会：
    
    # 假设 pairs 有 6 轮
    older_pairs = pairs[:-4]  # 前2轮 → 生成摘要
    recent_pairs = pairs[-4:]  # 最近4轮 → 保留原文
    
    # 前2轮生成摘要
    older_pairs = [
        ("你好", "你好！请问需要查询哪里的天气？"),
        ("那上海呢？", "上海今天多云，气温26-30°C，空气质量优。"),
    ]
    
    fresh_summary = "用户打招呼后咨询了北京、上海、深圳、广州等城市的天气情况，助手逐一回答。"
    
    # 合并已有摘要
    existing_summary = state.get("summary", "")  # 假设之前已有："用户之前询问过天气"
    merged_summary = "用户之前询问过天气；用户打招呼后咨询了北京、上海、深圳、广州等城市的天气情况，助手逐一回答。"

    ///////////////////////////////////////////////////////////////////    
    Step 3: 重建 rebuilt
    ///////////////////////////////////////////////////////////////////
    
    # 保留系统消息
    system_msgs = [SystemMessage(content="你是一个天气助手...")]
    rebuilt = [
        SystemMessage(content="你是一个天气助手，可以查询天气、温度、空气质量"),
    ]
    
    # 插入摘要
    rebuilt.append(SystemMessage(content="[之前的对话摘要] 用户之前询问过天气；用户打招呼后咨询了北京、上海、深圳、广州等城市的天气情况，助手逐一回答。"))
    
    # 添加最近4轮对话（保留原文）
    recent_pairs = pairs[-4:]  # 取最近4轮
    for u, a in recent_pairs:
        rebuilt.append(HumanMessage(content=u))
        rebuilt.append(AIMessage(content=a))
    
    # 添加所有 unpaired（工具调用相关，必须完整保留）
    rebuilt.extend(unpaired)
    
    ///////////////////////////////////////////////////////////////////
    Step 4: 最终的 rebuilt 结构
    ///////////////////////////////////////////////////////////////////
    
    rebuilt = [
        # ========== 1. 系统消息 ==========
        SystemMessage(content="你是一个天气助手，可以查询天气、温度、空气质量"),
        
        # ========== 2. 摘要（压缩的旧对话） ==========
        SystemMessage(content="[之前的对话摘要] 用户之前询问过天气；用户打招呼后咨询了北京、上海、深圳、广州等城市的天气情况，助手逐一回答。"),
        
        # ========== 3. 最近4轮对话（保留原文） ==========
        # 第3轮（纯对话）
        HumanMessage(content="那上海呢？"),
        AIMessage(content="上海今天多云，气温26-30°C，空气质量优。"),
        
        # 第6轮（纯对话）
        HumanMessage(content="那哪个城市最适合旅游？"),
        AIMessage(content="根据天气情况，北京和广州天气都不错，但北京更晴朗。"),
        
        # 第7轮（纯对话）
        HumanMessage(content="好的，谢谢"),
        AIMessage(content="不客气！祝您旅途愉快！"),
        
        # ========== 4. 所有工具调用（完整保留） ==========
        # 第2轮（北京天气）
        HumanMessage(content="北京今天天气怎么样？"),
        AIMessage(tool_calls=[{"id": "call_001", "name": "get_weather", "args": {"city": "北京", "date": "2026-08-08"}}]),
        ToolMessage(content="北京今天晴天，气温25-32°C，空气质量良", tool_call_id="call_001"),
        AIMessage(content="北京今天晴天，气温25-32°C，空气质量良，适合户外活动。"),
        
        # 第4轮（深圳天气）
        HumanMessage(content="深圳天气如何？"),
        AIMessage(tool_calls=[{"id": "call_002", "name": "get_weather", "args": {"city": "深圳", "date": "2026-08-08"}}]),
        ToolMessage(content="深圳今天阵雨，气温27-31°C，湿度80%", tool_call_id="call_002"),
        AIMessage(content="深圳今天有阵雨，气温27-31°C，湿度较大，建议带伞。"),
        
        # 第5轮（广州天气+空气质量）
        HumanMessage(content="广州天气和空气质量怎么样？"),
        AIMessage(tool_calls=[{"id": "call_003", "name": "get_weather", "args": {"city": "广州", "date": "2026-08-08"}}]),
        ToolMessage(content="广州今天多云转晴，气温28-33°C", tool_call_id="call_003"),
        AIMessage(tool_calls=[{"id": "call_004", "name": "get_air_quality", "args": {"city": "广州"}}]),
        ToolMessage(content="广州空气质量指数AQI=85，等级良", tool_call_id="call_004"),
        AIMessage(content="广州今天多云转晴，气温28-33°C，空气质量良（AQI 85），适合出行。"),
    ]
"""

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    trim_messages,
)
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state import AniPetState

# ---------------------------------------------------------------------------
# 配置常量
# ---------------------------------------------------------------------------
MAX_CONTEXT_TOKENS = 4000   # LLM 上下文 Token 预算
MIN_RECENT_TURNS = 4        # 始终保留原文的最近对话轮数
STORE_NAMESPACE = "profile"
STORE_KEY = "summary"

# ---------------------------------------------------------------------------
# Token 计数器（优先 tiktoken，回退到字符估算）
# ---------------------------------------------------------------------------

def _get_token_counter():
    """获取 Token 计数函数，按优先级尝试多种策略。"""
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")

        def _count(messages: list[BaseMessage]) -> int:
            total = 0
            for msg in messages:
                content = msg.content if hasattr(msg, "content") else str(msg)
                if isinstance(content, str):
                    total += len(enc.encode(content))
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and "text" in block:
                            total += len(enc.encode(block["text"]))
            return total
        return _count
    except ImportError:
        pass
    try:
        from langgraph.graph.message import count_tokens_approximately
        return count_tokens_approximately
    except ImportError:
        pass
    def _fallback(messages: list[BaseMessage]) -> int:
        total = 0
        for msg in messages:
            content = msg.content if hasattr(msg, "content") else str(msg)
            if isinstance(content, str):
                total += max(1, len(content) // 2)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and "text" in block:
                        total += max(1, len(block["text"]) // 2)
        return total
    return _fallback

_token_counter = _get_token_counter()

# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------

def _get_message_text(msg: BaseMessage) -> str:
    """安全提取消息文本内容。"""
    if hasattr(msg, "content"):
        content = msg.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return " ".join(
                block["text"] for block in content
                if isinstance(block, dict) and "text" in block
            )
    return str(msg)


def _messages_to_pairs(messages: list[BaseMessage]) -> tuple[list[tuple[str, str]], list[BaseMessage]]:
    """将扁平消息列表重组为 (用户消息, AI回复) 对话对。

    仅对纯聊天消息（无 tool_calls 的 AIMessage）做配对压缩。
    带有 tool_calls 的 AIMessage 及其后续 ToolMessage 保留为 unpaired，
    避免摘要重构时丢失 tool_calls，破坏 tool_call_id 与 ToolMessage 的绑定契约。
    """
    pairs: list[tuple[str, str]] = []
    unpaired: list[BaseMessage] = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        if isinstance(msg, SystemMessage):
            i += 1
            continue
        if isinstance(msg, HumanMessage):
            if i + 1 < len(messages) and isinstance(messages[i + 1], AIMessage):
                ai_msg = messages[i + 1]
                # 带 tool_calls 的 AIMessage 不能压缩 —— 其 tool_call_id 必须与后续
                # ToolMessage 保持绑定。如果破坏这个结构会导致 OpenAI API 400 错误。
                if hasattr(ai_msg, "tool_calls") and ai_msg.tool_calls:
                    unpaired.append(msg)
                    unpaired.append(ai_msg)
                    i += 2
                    continue
                pairs.append((_get_message_text(msg), _get_message_text(ai_msg)))
                i += 2
                continue
            else:
                unpaired.append(msg)
                i += 1
                continue
        else:
            unpaired.append(msg)
            i += 1
            continue
    return pairs, unpaired


async def _summarize_pairs(pairs: list[tuple[str, str]]) -> str:
    """将对话轮次压缩为摘要。"""
    if not pairs:
        return ""
    lines = [f"user: {u[:200]}" + (f"\nai: {a[:200]}" if a else "") for u, a in pairs]
    try:
        response = await model.ainvoke([
            SystemMessage(content="你是对话摘要专家，用1-2句中文总结核心内容。"),
            HumanMessage(content="\n".join(lines)),
        ])
        return (response.content or "").strip()
    except Exception:
        return ""


async def _merge_summaries(existing: str, new: str) -> str:
    """合并已有摘要和新摘要。"""
    if not existing:
        return new
    if not new:
        return existing
    try:
        response = await model.ainvoke([
            SystemMessage(content="你是对话摘要专家，用1-3句中文合并。"),
            HumanMessage(content=f"[已有]\n{existing}\n\n[新增]\n{new}"),
        ])
        return (response.content or "").strip()
    except Exception:
        return f"{existing}；{new}"


# ---------------------------------------------------------------------------
# SummaryMiddleware
# ---------------------------------------------------------------------------

class SummaryMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """对话摘要中间件 —— 自动管理长对话上下文。

    before_model: 检查并裁剪过长对话 → 旧轮次生成摘要 → 注入摘要到上下文
    after_agent:  将摘要保存到 Store（跨线程记忆）

    设计原则：
        - "取其神不取其形"：采纳官方 SummarizationNode 模式（summary 字段 +
          trim_messages），但不增加独立节点。摘要逻辑嵌入 before_model 钩子。
        - 保留最近 N 轮原文 + 更早的语义压缩 → 兼顾上下文连贯性与 Token 预算
        - Store 只存摘要 → 轻量、跨线程可恢复

    新版 API：state_schema = AniPetState 让 state 参数获得完整类型提示。
    这是后续细分职责 State 的标准做法【后续可以进行调整】
    """

    state_schema = AniPetState

    # ------------------------------------------------------------------
    # before_model: 每次 LLM 调用前检查并管理上下文
    # ------------------------------------------------------------------

    async def abefore_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 调用前：超长对话 → 摘要旧消息 + 裁剪 + 注入摘要。

        逻辑：
        1. 消息数量在阈值内 → 不做任何处理
        2. 超出阈值 → 最近 N 轮保留原文，更早的 → LLM 摘要
        3. 摘要合并到 state["summary"]
        4. 裁剪后的消息 + 摘要系统消息 → 替换 messages

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 包含裁剪后的 messages 和 summary 的状态更新
        """
        messages: list[BaseMessage] = list(state["messages"])
        if not messages:
            return None

        # 不能只过滤 HumanMessage + AIMessage，否则 ToolMessage 会全部丢失。
        # 当 AIMessage 带有 tool_calls 时，后续 ToolMessage 必须保留在消息流中
        # 以维持 tool_call_id ↔ ToolMessage 的绑定契约。
        # _messages_to_pairs 会自动将 ToolMessage 归入 unpaired 保留。
        non_system = [m for m in messages if not isinstance(m, SystemMessage)]
        pairs, unpaired = _messages_to_pairs(non_system)

        current_tokens = _token_counter(messages)

        # Emit context usage for frontend display
        try:
            from langgraph.config import get_stream_writer
            get_stream_writer()({
                "type": "step",
                "phase": "context",
                "current_tokens": current_tokens,
                "max_tokens": MAX_CONTEXT_TOKENS,
                "turns": len(pairs),
                "max_turns": MIN_RECENT_TURNS,
            })
        except Exception:
            pass

        if len(pairs) <= MIN_RECENT_TURNS:
            # 未超阈值，仅 Token 兜底检查
            if current_tokens <= MAX_CONTEXT_TOKENS:
                return None
            # Token 超了但轮次不够 → Token 裁剪
            trimmed = trim_messages(
                messages, max_tokens=MAX_CONTEXT_TOKENS, strategy="last",
                token_counter=_token_counter, start_on="human", include_system=True,
            )
            return {"messages": trimmed}

        # 超过阈值：旧轮次 → 摘要，最近 N 轮 → 保留
        older_pairs = pairs[:-MIN_RECENT_TURNS]
        recent_pairs = pairs[-MIN_RECENT_TURNS:]

        fresh_summary = await _summarize_pairs(older_pairs)
        existing_summary = state.get("summary", "")
        merged_summary = await _merge_summaries(existing_summary, fresh_summary)

        # 重建消息列表：SystemMessages + 摘要提示 + 最近对话 + 孤立消息
        system_msgs = [m for m in messages if isinstance(m, SystemMessage)]
        rebuilt: list[BaseMessage] = list(system_msgs)
        rebuilt.append(SystemMessage(content=f"[之前的对话摘要] {merged_summary}"))
        for u, a in recent_pairs:
            rebuilt.append(HumanMessage(content=u))
            rebuilt.append(AIMessage(content=a))
        rebuilt.extend(unpaired)

        # Token 兜底裁剪
        trimmed = trim_messages(
            rebuilt, max_tokens=MAX_CONTEXT_TOKENS, strategy="last",
            token_counter=_token_counter, start_on="human", include_system=True,
        )

        return {"messages": trimmed, "summary": merged_summary}

    # ------------------------------------------------------------------
    # after_agent: Agent 结束后保存摘要到 Store
    # ------------------------------------------------------------------

    async def aafter_agent(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """Agent 结束后：将对话摘要保存到 Store（跨线程记忆）。

        只保存摘要，不保存原始消息 —— 摘要是对话的语义压缩，
        是真正值得跨线程记住的东西。

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: LangGraph 运行时上下文

        Returns:
            None: Store 写入是副作用，不修改 state
        """
        summary = state.get("summary", "")
        if not summary:
            return None

        ctx = runtime.context if runtime else None
        user_id = ctx.get("user_id", "default") if ctx else "default"

        # 通过 runtime 获取 store
        try:
            store: BaseStore | None = getattr(runtime, "store", None)
            if store is None:
                return None
            store.put(
                (user_id, STORE_NAMESPACE),
                STORE_KEY,
                {"summary": summary},
            )
        except Exception:
            pass  # Store 不可用不影响对话

        return None
