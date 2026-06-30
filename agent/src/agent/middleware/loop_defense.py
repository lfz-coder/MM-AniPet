"""Agent 死循环治理中间件（LoopDefenseMiddleware）—— 三道防线体系。

本模块是 Agent 可靠性的最后一道保障，在 Agent 循环的各个阶段
检测并打断死循环行为。

═══════════════════════════════════════════════════════════════════════════
三道防线体系
═══════════════════════════════════════════════════════════════════════════

第一道防线 - 硬性资源熔断（before_model + after_model）：
    1. 最大步数预算控制：超过 MAX_STEPS 步强制终止
    2. 工具调用哈希去重：连续 3 次相同 (工具名+参数) 哈希 → 拦截
    3. 审批缓存：同一工具 60 秒内不重复弹确认框

第二道防线 - 语义与错误模式检测（after_model）：
    4. 语义向量相似度：最近 5 步思考内容的 embedding 余弦相似度 > 0.99
       → 判定"思维反刍" → 触发干预
    5. 错误模式匹配：同一类错误连续 3 次 → 打断循环

第三道防线 - 认知干预与强制反思（before_model）：
    6. 动态温度调整：检测到卡死 → temperature 从 0 临时升至 0.7
    7. 分级干预注入：
       L1 哈希重复 → 温和提醒（"请更换策略"）
       L2 语义循环 → 强制反思（"你已陷入思维循环，请重新分析"）
       L3 错误螺旋 → 强干预（"连续失败，禁止重试，必须换方案"）
       L4 熔断    → 终止（"已达到最大步数，请总结当前结果"）

═══════════════════════════════════════════════════════════════════════════
干预分级策略（渐进式升级）
═══════════════════════════════════════════════════════════════════════════

    L0 正常 → L1 温和提醒 → L2 强制反思 → L3 强干预 → L4 熔断终止
     ↑__________|__________|__________|__________|

    - 每次干预后若问题解决 → 降级回 L0
    - 每次干预后若问题持续 → 升级到下一级
    - L4 熔断后不可恢复，必须终止当前任务

═══════════════════════════════════════════════════════════════════════════
钩子位置与执行流程
═══════════════════════════════════════════════════════════════════════════

    ┌─ before_model（干预阶段）────────────────────────────────────┐
    │  1. 递增步数计数                                             │
    │  2. 检查步数预算 → 超限则 L4 熔断                            │
    │  3. 检查 stuck_level → 按等级注入干预提示                    │
    │  4. 动态温度调整                                             │
    └──────────────────────────────────────────────────────────────┘
                               ↓
                         [LLM 推理]
                               ↓
    ┌─ after_model（分析阶段）─────────────────────────────────────┐
    │  5. 提取 LLM 思考内容                                        │
    │  6. 工具调用哈希去重检查                                     │
    │  7. 语义向量相似度计算                                       │
    │  8. 综合判定 stuck_level                                     │
    └──────────────────────────────────────────────────────────────┘
                               ↓
    ┌─ wrap_tool_call（追踪阶段）──────────────────────────────────┐
    │  9. 追踪工具执行结果                                         │
    │  10. 错误模式匹配（同类型错误连续 N 次）                     │
    └──────────────────────────────────────────────────────────────┘
                               ↓
                          [继续循环]

═══════════════════════════════════════════════════════════════════════════
与现有中间件的协作
═══════════════════════════════════════════════════════════════════════════

    - HumanInLoopMiddleware: 本中间件在 after_model 中先于 HITL 分析，
      如果检测到哈希重复，会设置 _skip_confirm 标记让 HITL 跳过确认
    - ErrorRecoveryMiddleware: 本中间件在更高层面检测循环模式，
      ErrorRecovery 负责单工具级别的重试控制
    - SummaryMiddleware: 本中间件在 before_model 中最先执行，
      确保步数预算在任何其他逻辑之前被检查

使用方式：
    from src.agent.middleware import LoopDefenseMiddleware
    agent = create_agent(..., middleware=[..., LoopDefenseMiddleware(), ...])
"""

from __future__ import annotations

import hashlib
import time
import math
from typing import Any, Callable, Awaitable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command
from langgraph.config import get_config

from src.agent.common.context import ContextSchema
from src.agent.state import AniPetState


# ==========================================================================
# 配置常量 —— 三道防线的所有阈值
# ==========================================================================

# ── 第一道防线：硬性资源熔断 ─────────────────────────────────────────
MAX_STEPS = 20                    # 最大步数（每次 LLM 推理计 1 步），超限强制终止
BUDGET_WARNING = 15               # 预算预警阈值（提前 5 步提醒）
HASH_DEDUP_THRESHOLD = 3          # 连续相同哈希次数触发 L1 干预
APPROVAL_CACHE_TTL = 60           # 审批缓存有效期（秒）

# ── 第二道防线：语义与错误模式检测 ───────────────────────────────────
SEMANTIC_SIMILARITY_THRESHOLD = 0.99   # 余弦相似度阈值（超过此值判定为思维反刍）
SEMANTIC_WINDOW = 5                    # 分析最近 N 步的思考内容
MAX_CONSECUTIVE_ERRORS = 3             # 同一错误类型连续 N 次触发 L3 干预
ERROR_TYPE_WINDOW = 5                  # 错误类型追踪窗口

# ── 第三道防线：认知干预 ─────────────────────────────────────────────
TEMPERATURE_HIGH = 0.7            # 卡死时的动态温度
TEMPERATURE_NORMAL = 0.0          # 正常温度


# ==========================================================================
# 工具函数
# ==========================================================================

def _make_tool_hash(tool_name: str, args: dict[str, Any]) -> str:
    """对工具调用计算稳定哈希值（用于去重检测）。

    将工具名 + 排序后的参数序列化为字符串，计算 MD5 哈希。
    相同的 (工具名, 参数) 总是产生相同的哈希值，
    即使参数顺序不同（sorted）。

    Args:
        tool_name: 工具名称
        args: 工具参数字典

    Returns:
        str: 16 位 MD5 十六进制哈希字符串
    """
    args_str = str(sorted((k, str(v)) for k, v in args.items()))
    content = f"{tool_name}:{args_str}"
    return hashlib.md5(content.encode("utf-8")).hexdigest()[:16]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """计算两个向量的余弦相似度。

    手动实现避免不必要的 numpy 依赖（虽然 numpy 通过
    sentence_transformers 间接可用，但纯 Python 实现更轻量）。

    Args:
        a: 向量 A（已归一化）
        b: 向量 B（已归一化）

    Returns:
        float: 余弦相似度 [-1, 1]，已归一化向量通常为 [0, 1]
    """
    if not a or not b or len(a) != len(b):
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    return dot / (norm_a * norm_b)


def _extract_thought(content: str, max_chars: int = 500) -> str:
    """从 LLM 输出中提取「思考」部分。

    LLM 被要求先输出思考再调用工具（CoT 规则），
    思考内容位于 AIMessage.content 中，tool_calls 之前。
    本函数截取前 max_chars 个字符用于语义分析。

    Args:
        content: AIMessage.content 的字符串内容
        max_chars: 最大提取字符数（太长会影响 embedding 质量）

    Returns:
        str: 提取的思考文本（可能为空）
    """
    if not content or not isinstance(content, str):
        return ""
    # 截断到合理长度
    text = content.strip()
    if len(text) > max_chars:
        text = text[:max_chars]
    return text


def _classify_error(error_message: str) -> str:
    """从错误信息中提取错误分类标签。

    将具体的错误信息归类为稳定的错误类型，
    用于错误模式匹配（同类型错误积累计数）。

    归类策略：按关键词匹配，返回稳定的类别标签。

    Args:
        error_message: 错误信息文本（可能来自 ToolMessage 或异常）

    Returns:
        str: 错误分类标签，如 "file_not_found", "timeout", "permission" 等；
             无法归类时返回 "unknown_error"
    """
    msg_lower = error_message.lower() if error_message else ""

    # 按优先级匹配（先匹配更具体的模式）
    patterns = [
        ("file_not_found", ["file not found", "file not found", "文件不存在",
                             "no such file", "找不到文件", "enoent"]),
        ("timeout", ["timeout", "超时", "timed out", "timedout"]),
        ("permission", ["permission", "权限", "access denied", "拒绝访问",
                        "操作被安全策略禁止", "用户取消了操作", "用户拒绝"]),
        ("invalid_params", ["参数校验失败", "参数", "invalid", "validation",
                            "value is not a valid", "field required"]),
        ("shell_error", ["exit code", "command not found", "不是内部或外部命令",
                         "stderr", "syntax error"]),
        ("network_error", ["network", "connection", "dns", "resolve",
                           "网络", "连接", "fetch failed"]),
        ("encoding_error", ["encoding", "decode", "编码", "解码", "unicode"]),
    ]

    for category, keywords in patterns:
        for kw in keywords:
            if kw in msg_lower:
                return category

    return "unknown_error"


# ==========================================================================
# 干预提示词模板 —— 按卡死等级分级
# ==========================================================================

INTERVENTION_PROMPTS = {
    1: (
        "【系统提示】检测到你连续 {count} 次使用相同的参数调用同一个工具，"
        "但结果没有进展。请立即更换策略：尝试不同的工具、不同的参数、"
        "或者将任务拆解为更小的步骤。禁止再次调用 {tool_name} 工具。"
    ),
    2: (
        "【强制反思】你的最近 {window} 步思考内容高度重复（相似度超过 99%），"
        "你已经陷入了思维循环。请立即停止当前方向，回答以下问题：\n"
        "1. 我真正需要完成的任务核心是什么？\n"
        "2. 目前为止哪些方法已经证明无效？\n"
        "3. 还有哪些完全不同的方法可以尝试？\n"
        "4. 如果确实无法完成，我应该如何向用户诚实说明？\n\n"
        "请基于以上反思，给出一个全新的执行计划。"
    ),
    3: (
        "【严重警告】你已经连续 {count} 次遇到相同类型的错误（{error_type}），"
        "继续重试只会浪费资源。系统要求你：\n"
        "1. 立即停止所有针对此问题的工具调用\n"
        "2. 分析为什么反复出现同样的错误\n"
        "3. 如果问题无法解决，诚实告知用户并建议替代方案\n"
        "4. 如果问题可以绕过，请使用完全不同的路径\n\n"
        "禁止再次返回相同的错误。如果你不确定如何解决，"
        "请直接向用户说明情况并请求指导。"
    ),
    4: (
        "【系统熔断】你已达到最大步数限制（{max_steps} 步）。"
        "任务已被强制终止。请立即总结：\n"
        "1. 目前已完成了什么\n"
        "2. 还有哪些未完成\n"
        "3. 给用户的后续建议\n\n"
        "不要再调用任何工具，直接输出总结。"
    ),
}


# ==========================================================================
# LoopDefenseMiddleware
# ==========================================================================

class LoopDefenseMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """Agent 死循环治理中间件 —— 三道防线体系。

    在 Agent 循环的多个钩子点检测并打断死循环行为：
    - before_model: 步数预算检查 + 分级干预注入 + 动态温度调整
    - after_model:  哈希去重 + 语义相似度 + 综合卡死判定
    - wrap_tool_call: 错误追踪 + 错误模式匹配

    会话隔离：
        所有追踪数据按 session_key（{user_id}:{thread_id}）隔离。
        不同用户/对话的步数计数、哈希记录、错误计数互不干扰。

    干预升级机制：
        L0 → L1 → L2 → L3 → L4
        每级干预后若问题解决 → 降级回 L0
        每级干预后若问题持续 → 升级到下一级

    Attributes:
        _step_counts: 会话步数计数
        _tool_hashes: 会话工具调用哈希历史
        _recent_thoughts: 会话最近思考内容
        _error_tracker: 会话错误追踪
        _stuck_level: 会话当前卡死等级
        _intervention_history: 会话干预历史
        _approval_cache: 审批缓存（工具名 → 过期时间）
        _high_temp_sessions: 高温度模式会话集合
    """

    state_schema = AniPetState

    def __init__(self) -> None:
        """初始化中间件实例。

        创建会话隔离的追踪数据结构。
        所有字典外层 key 为 session_key。
        """
        super().__init__()
        # 第一道防线：资源追踪
        self._step_counts: dict[str, int] = {}              # session_key → 步数
        self._tool_hashes: dict[str, list[str]] = {}        # session_key → 最近 N 个哈希
        self._approval_cache: dict[str, dict[str, float]] = {}  # session_key → {tool_key: expiry_timestamp}

        # 第二道防线：模式追踪
        self._recent_thoughts: dict[str, list[str]] = {}    # session_key → 最近 N 个思考文本
        self._error_tracker: dict[str, dict[str, int]] = {} # session_key → {error_type: consecutive_count}
        self._last_error_type: dict[str, str] = {}           # session_key → 上一次错误类型

        # 第三道防线：干预状态
        self._stuck_level: dict[str, int] = {}              # session_key → 当前卡死等级 (0-4)
        self._intervention_history: dict[str, list[dict[str, Any]]] = {}  # session_key → 干预历史
        self._high_temp_sessions: set[str] = set()          # 高温度模式会话集合
        self._last_intervention_step: dict[str, int] = {}   # session_key → 上次干预时的步数

    # ==================================================================
    # 会话隔离
    # ==================================================================

    @staticmethod
    def _make_session_key(runtime: Runtime[ContextSchema] | None) -> str:
        """从 runtime 和当前 LangGraph 配置中提取会话标识符。

        Args:
            runtime: LangGraph 运行时上下文

        Returns:
            str: 格式为 "{user_id}:{thread_id}" 的会话键
        """
        user_id = "default"
        if runtime is not None and runtime.context is not None:
            ctx = runtime.context
            if isinstance(ctx, dict):
                user_id = ctx.get("user_id", "default")
            elif hasattr(ctx, "user_id"):
                user_id = getattr(ctx, "user_id", "default")

        thread_id = "default"
        try:
            config = get_config()
            thread_id = config.get("configurable", {}).get("thread_id", "default")
        except Exception:
            pass

        return f"{user_id}:{thread_id}"

    # ==================================================================
    # 审批缓存（供 HumanInLoopMiddleware 查询）
    # ==================================================================

    def is_approval_cached(self, session_key: str, tool_name: str) -> bool:
        """检查工具审批是否在缓存有效期内。

        如果同一工具在 APPROVAL_CACHE_TTL 秒内已被批准，
        返回 True，HumanInLoopMiddleware 可跳过 interrupt()。

        Args:
            session_key: 会话标识符
            tool_name: 工具名称

        Returns:
            bool: True 表示审批仍在缓存有效期内
        """
        cache = self._approval_cache.get(session_key, {})
        expiry = cache.get(tool_name, 0)
        return time.time() < expiry

    def cache_approval(self, session_key: str, tool_name: str) -> None:
        """缓存工具审批结果。

        Args:
            session_key: 会话标识符
            tool_name: 工具名称
        """
        if session_key not in self._approval_cache:
            self._approval_cache[session_key] = {}
        self._approval_cache[session_key][tool_name] = time.time() + APPROVAL_CACHE_TTL

    # ==================================================================
    # 动态温度管理
    # ==================================================================

    def _enable_high_temperature(self, session_key: str) -> None:
        """启用高温度模式（打破思维定式）。

        将全局 LLM 实例的 temperature 从 0.0 临时提升到 0.7，
        增加 LLM 输出的随机性，帮助跳出局部逻辑陷阱。

        Args:
            session_key: 会话标识符（用于追踪恢复）
        """
        if session_key not in self._high_temp_sessions:
            self._high_temp_sessions.add(session_key)
            try:
                from src.agent.common.llm import model
                model.temperature = TEMPERATURE_HIGH
            except Exception:
                pass  # 温度调整失败不影响主流程

    def _restore_normal_temperature(self, session_key: str) -> None:
        """恢复正常温度模式。

        Args:
            session_key: 会话标识符
        """
        if session_key in self._high_temp_sessions:
            self._high_temp_sessions.discard(session_key)
            try:
                from src.agent.common.llm import model
                model.temperature = TEMPERATURE_NORMAL
            except Exception:
                pass

    # ==================================================================
    # before_model: 干预阶段
    # ==================================================================

    async def abefore_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 推理前：检查步数预算、注入分级干预、调整温度。

        执行流程：
        1. 递增步数计数
        2. 检查步数预算 → L4 熔断
        3. 检查 stuck_level → 按等级注入干预提示
        4. 动态温度调整

        Args:
            state: 当前 Agent 状态
            runtime: 运行时上下文

        Returns:
            dict | None: 包含干预消息和状态更新的字典，或 None
        """
        session_key = self._make_session_key(runtime)

        # ── 步数计数 ──────────────────────────────────────────────
        step = self._step_counts.get(session_key, 0) + 1
        self._step_counts[session_key] = step

        # ── 步数预算检查 ──────────────────────────────────────────
        if step >= MAX_STEPS:
            # L4 熔断：强制终止
            self._stuck_level[session_key] = 4
            self._restore_normal_temperature(session_key)
            prompt = INTERVENTION_PROMPTS[4].format(max_steps=MAX_STEPS)
            return {
                "messages": [HumanMessage(content=prompt)],
                "_step_count": step,
                "_stuck_level": 4,
                "_defense_intervention": "circuit_breaker",
            }

        if step >= BUDGET_WARNING:
            # 预算预警：温和提醒（不升级卡死等级）
            warning = (
                f"【预算提醒】已使用 {step}/{MAX_STEPS} 步，"
                f"还剩 {MAX_STEPS - step} 步。请优先完成核心任务。"
            )
            # 只提醒，不升级等级
            result: dict[str, Any] = {
                "_step_count": step,
                "_defense_intervention": "budget_warning",
            }
            # 如果当前没有其他卡死状态，注入提醒
            current_level = self._stuck_level.get(session_key, 0)
            if current_level == 0:
                result["messages"] = [HumanMessage(content=warning)]
            return result

        # ── 卡死等级干预 ──────────────────────────────────────────
        stuck_level = self._stuck_level.get(session_key, 0)

        if stuck_level == 0:
            # 正常状态，仅更新步数
            return {"_step_count": step}

        # 获取最近工具名（用于 L1 干预提示）
        recent_hashes = self._tool_hashes.get(session_key, [])
        last_tool_name = "未知工具"

        # ── 按等级注入干预 ────────────────────────────────────────
        intervention_prompt = ""

        if stuck_level == 1:
            # L1: 哈希重复 → 温和提醒
            intervention_prompt = INTERVENTION_PROMPTS[1].format(
                count=HASH_DEDUP_THRESHOLD,
                tool_name=last_tool_name,
            )
            # L1 不调高温度（还不需要）
            self._record_intervention(session_key, step, stuck_level, "hash_dedup")

        elif stuck_level == 2:
            # L2: 语义循环 → 强制反思 + 调高温度
            intervention_prompt = INTERVENTION_PROMPTS[2].format(
                window=SEMANTIC_WINDOW,
            )
            self._enable_high_temperature(session_key)
            self._record_intervention(session_key, step, stuck_level, "semantic_loop")

        elif stuck_level == 3:
            # L3: 错误螺旋 → 强干预 + 调高温度
            error_type = self._last_error_type.get(session_key, "未知错误")
            error_count = MAX_CONSECUTIVE_ERRORS
            tracker = self._error_tracker.get(session_key, {})
            for etype, count in tracker.items():
                if count >= MAX_CONSECUTIVE_ERRORS:
                    error_type = etype
                    error_count = count
                    break
            intervention_prompt = INTERVENTION_PROMPTS[3].format(
                count=error_count,
                error_type=error_type,
            )
            self._enable_high_temperature(session_key)
            self._record_intervention(session_key, step, stuck_level, "error_spiral")

        if intervention_prompt:
            # Emit rich custom event for frontend trace panel
            try:
                from langgraph.config import get_stream_writer
                get_stream_writer()({
                    "type": "step",
                    "phase": "defense",
                    "level": stuck_level,
                    "step": step,
                })
            except Exception:
                pass
            return {
                "messages": [HumanMessage(content=intervention_prompt)],
                "_step_count": step,
                "_stuck_level": stuck_level,
                "_defense_intervention": f"L{stuck_level}_intervention",
            }

        return {"_step_count": step}

    # ==================================================================
    # after_model: 分析阶段
    # ==================================================================

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 推理后：哈希去重、语义分析、综合卡死判定。

        执行流程：
        1. 提取最新 AIMessage 的思考和 tool_calls
        2. 对 tool_calls 做哈希去重检查
        3. 对思考内容做语义相似度分析
        4. 综合判定 stuck_level（不清除已有高级别）

        Args:
            state: 当前 Agent 状态
            runtime: 运行时上下文

        Returns:
            dict | None: 包含状态更新的字典，或 None
        """
        session_key = self._make_session_key(runtime)
        messages = state.get("messages", [])
        if not messages:
            return None

        # 查找最新的 AIMessage
        last_ai_msg = next(
            (msg for msg in reversed(messages) if isinstance(msg, AIMessage)),
            None,
        )
        if last_ai_msg is None:
            return None

        content = last_ai_msg.content if hasattr(last_ai_msg, "content") else ""
        content_str = content if isinstance(content, str) else str(content)
        tool_calls = last_ai_msg.tool_calls if hasattr(last_ai_msg, "tool_calls") else []

        state_updates: dict[str, Any] = {}
        new_level = self._stuck_level.get(session_key, 0)

        # ── 哈希去重检查（第一道防线） ────────────────────────────
        if tool_calls:
            session_hashes = self._tool_hashes.get(session_key, [])
            has_dedup_trigger = False

            for tc in tool_calls:
                tool_name = tc.get("name", "unknown")
                args = tc.get("args", {})
                tool_hash = _make_tool_hash(tool_name, args)
                session_hashes.append(tool_hash)

            # 只保留最近 HASH_DEDUP_THRESHOLD + 2 个哈希
            if len(session_hashes) > HASH_DEDUP_THRESHOLD + 5:
                session_hashes = session_hashes[-(HASH_DEDUP_THRESHOLD + 5):]
            self._tool_hashes[session_key] = session_hashes

            # 检查最近 HASH_DEDUP_THRESHOLD 个哈希是否相同
            if len(session_hashes) >= HASH_DEDUP_THRESHOLD:
                recent = session_hashes[-HASH_DEDUP_THRESHOLD:]
                if len(set(recent)) == 1:
                    # 连续 HASH_DEDUP_THRESHOLD 次哈希完全相同！
                    has_dedup_trigger = True
                    if new_level < 1:
                        new_level = 1
                    state_updates["_defense_intervention"] = "hash_dedup_detected"

        # ── 语义相似度分析（第二道防线） ──────────────────────────
        thought = _extract_thought(content_str)
        if thought:
            session_thoughts = self._recent_thoughts.get(session_key, [])
            session_thoughts.append(thought)

            # 只保留最近 SEMANTIC_WINDOW 个思考
            if len(session_thoughts) > SEMANTIC_WINDOW:
                session_thoughts = session_thoughts[-SEMANTIC_WINDOW:]
            self._recent_thoughts[session_key] = session_thoughts

            # 当积累够 SEMANTIC_WINDOW 个思考后，做语义相似度分析
            if len(session_thoughts) >= SEMANTIC_WINDOW:
                semantic_loop_detected = False
                try:
                    from src.agent.common.llm import embed_texts
                    embeddings = embed_texts(session_thoughts)

                    # 计算最近两步的余弦相似度
                    if len(embeddings) >= 2:
                        last_two_sim = _cosine_similarity(embeddings[-1], embeddings[-2])

                        # 也检查是否存在任意两步相似度超过阈值
                        max_sim = last_two_sim
                        for i in range(len(embeddings)):
                            for j in range(i + 1, len(embeddings)):
                                sim = _cosine_similarity(embeddings[i], embeddings[j])
                                if sim > max_sim:
                                    max_sim = sim

                        if max_sim > SEMANTIC_SIMILARITY_THRESHOLD:
                            semantic_loop_detected = True
                            if new_level < 2:
                                new_level = 2
                            state_updates["_defense_intervention"] = "semantic_loop_detected"
                except Exception:
                    # embedding 模型不可用不影响其他防线
                    pass

        # ── 综合更新卡死等级（只升级不降级） ──────────────────────
        if new_level > self._stuck_level.get(session_key, 0):
            self._stuck_level[session_key] = new_level
        state_updates["_stuck_level"] = self._stuck_level.get(session_key, 0)

        return state_updates if state_updates else None

    # ==================================================================
    # wrap_tool_call: 错误追踪阶段
    # ==================================================================

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        """包裹工具调用：追踪执行结果用于错误模式匹配。

        不修改工具执行行为，仅在执行后分析结果中的错误模式。
        如果检测到同一错误类型连续出现 MAX_CONSECUTIVE_ERRORS 次，
        升级卡死等级到 L3（错误螺旋）。

        Args:
            request: 工具调用请求对象
            handler: 实际执行函数

        Returns:
            ToolMessage | Command: 工具执行结果（原样透传）
        """
        tool_name = request.tool_call.get("name", "unknown")
        runtime = request.runtime
        session_key = self._make_session_key(runtime)

        try:
            result = await handler(request)

            # 分析结果中的错误信号
            error_signal = None
            if isinstance(result, ToolMessage):
                content = result.content if hasattr(result, "content") else ""
                if isinstance(content, str):
                    # 检测错误标记
                    if any(marker in content for marker in [
                        "❌", "⛔", "参数校验失败", "工具执行出错",
                        "工具执行异常", "操作被安全策略禁止",
                    ]):
                        error_signal = content
            elif isinstance(result, str):
                # 纯字符串结果：检测非零退出码等
                if "exit code:" in result.lower() or "命令执行超时" in result:
                    error_signal = result

            if error_signal:
                error_type = _classify_error(error_signal)
                self._track_error(session_key, error_type)

                # 检查是否达到错误螺旋阈值
                tracker = self._error_tracker.get(session_key, {})
                consecutive = tracker.get(error_type, 0)
                if consecutive >= MAX_CONSECUTIVE_ERRORS:
                    current_level = self._stuck_level.get(session_key, 0)
                    if current_level < 3:
                        self._stuck_level[session_key] = 3
            else:
                # 执行成功 → 重置错误追踪
                self._reset_error_tracker(session_key)
                # 成功执行 → 可能问题已解决，降低卡死等级
                self._maybe_recover(session_key)

            return result

        except Exception as e:
            # 异常也归类为错误
            error_type = _classify_error(str(e))
            self._track_error(session_key, error_type)

            tracker = self._error_tracker.get(session_key, {})
            consecutive = tracker.get(error_type, 0)
            if consecutive >= MAX_CONSECUTIVE_ERRORS:
                current_level = self._stuck_level.get(session_key, 0)
                if current_level < 3:
                    self._stuck_level[session_key] = 3

            raise  # 重新抛出，让 ErrorRecoveryMiddleware 处理

    # ==================================================================
    # 内部辅助方法
    # ==================================================================

    def _track_error(self, session_key: str, error_type: str) -> None:
        """追踪错误类型（连续计数）。

        如果错误类型与上次相同 → 递增计数。
        如果错误类型变化 → 重置为新类型的计数。

        Args:
            session_key: 会话标识符
            error_type: 错误分类标签
        """
        if session_key not in self._error_tracker:
            self._error_tracker[session_key] = {}

        last_type = self._last_error_type.get(session_key)
        if error_type == last_type:
            # 同一错误类型 → 递增
            self._error_tracker[session_key][error_type] = (
                self._error_tracker[session_key].get(error_type, 0) + 1
            )
        else:
            # 不同错误类型 → 重置
            self._error_tracker[session_key] = {error_type: 1}

        self._last_error_type[session_key] = error_type

    def _reset_error_tracker(self, session_key: str) -> None:
        """重置错误追踪（工具执行成功时调用）。

        Args:
            session_key: 会话标识符
        """
        self._error_tracker.pop(session_key, None)
        self._last_error_type.pop(session_key, None)

    def _maybe_recover(self, session_key: str) -> None:
        """尝试恢复：工具执行成功后检查是否应降级卡死等级。

        恢复策略：
        - 如果 LLM 能成功执行工具 → 说明可能已跳出循环
        - 降级但不清零：从 L2 → L1, L3 → L2，需要连续成功才能回到 L0
        - L4 熔断不可恢复

        Args:
            session_key: 会话标识符
        """
        current = self._stuck_level.get(session_key, 0)
        if current == 0:
            return

        # 获取当前步数
        current_step = self._step_counts.get(session_key, 0)
        last_intervention_step = self._last_intervention_step.get(session_key, 0)

        # 只在干预后至少过了一步才考虑恢复
        if current_step <= last_intervention_step + 1:
            return

        # L4 熔断不可恢复
        if current >= 4:
            return

        # 降一级
        self._stuck_level[session_key] = max(0, current - 1)

        # 如果降到了 L0，恢复正常温度
        if self._stuck_level[session_key] == 0:
            self._restore_normal_temperature(session_key)

    def _record_intervention(
        self,
        session_key: str,
        step: int,
        level: int,
        trigger: str,
    ) -> None:
        """记录干预事件（用于审计和调试）。

        Args:
            session_key: 会话标识符
            step: 触发干预时的步数
            level: 卡死等级
            trigger: 触发原因（如 "hash_dedup", "semantic_loop", "error_spiral"）
        """
        if session_key not in self._intervention_history:
            self._intervention_history[session_key] = []
        self._intervention_history[session_key].append({
            "step": step,
            "level": level,
            "trigger": trigger,
            "timestamp": time.time(),
        })
        self._last_intervention_step[session_key] = step
