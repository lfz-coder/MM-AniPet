"""Agent 追踪中间件（AgentTraceMiddleware）—— Token 预算 + 工具调用记录。

本中间件是 Agent 的账本层，在 Agent 循环的各个阶段
采集并记录每轮的 token 消耗和工具调用详情。

═══════════════════════════════════════════════════════════════════════════
三大职责
═══════════════════════════════════════════════════════════════════════════

1. Token 预算控制（before_model）：
   - 每轮 LLM 推理前检查剩余 token 预算
   - 低于 20% → 轻量提醒（仅一次，不阻止执行）
   - 低于 0 → 自动重置为满额（不阻止，通知前端）

2. Token 消耗记录（after_model）：
   - 从 AIMessage 的 usage_metadata / response_metadata 提取 token 数据
   - 适配多 provider：先读 LangChain 标准 usage_metadata，再读 OpenAI/DeepSeek 格式
   - 从预算中扣除当轮消耗

3. 工具调用记录（wrap_tool_call）：
   - 记录每个工具的名称、参数、结果、耗时、错误类型
   - 纯观察者模式，不修改工具执行行为

═══════════════════════════════════════════════════════════════════════════
Trace 记录结构（每轮一条，写入 state._trace_records）
═══════════════════════════════════════════════════════════════════════════

    {
        "turn": 3,
        "timestamp": 1719600000.0,
        "model": {
            "input_tokens": 1520, "output_tokens": 85, "total_tokens": 1605,
            "latency_ms": 1234.5
        },
        "tool_calls": [
            {
                "name": "read_file", "args": {...}, "id": "call_abc",
                "result_preview": "File contents...",
                "status": "success", "latency_ms": 45.2, "error_type": None
            }
        ],
        "budget_remaining": 98395
    }

═══════════════════════════════════════════════════════════════════════════
钩子位置与执行流程
═══════════════════════════════════════════════════════════════════════════

    ┌─ before_model（预算检查 + 轮次开始）───────────────────────────┐
    │  1. 递增 _trace_turn_number                                    │
    │  2. 检查 _trace_token_budget_remaining                         │
    │     ≤0 → 自动重置为 1,000,000（通知前端，不阻止）              │
    │     <20% → 轻量提醒（仅一次）                                  │
    │  3. 记录 turn_start_time                                       │
    └─────────────────────────────────────────────────────────────────┘
                               ↓
                         [LLM 推理]
                               ↓
    ┌─ after_model（记录 token + 组装 trace）────────────────────────┐
    │  4. 从最新 AIMessage 提取 token_usage                          │
    │  5. 计算 LLM 延迟                                              │
    │  6. 扣除 token 预算                                            │
    │  7. 组装 complete trace 记录 → 追加到 _trace_records           │
    └─────────────────────────────────────────────────────────────────┘
                               ↓
    ┌─ wrap_tool_call（记录每个工具调用）────────────────────────────┐
    │  8. 记录开始时间                                               │
    │  9. handler(request) 执行工具                                  │
    │  10. 提取结果/状态/错误类型 → 追加到当前轮 tool_calls 列表     │
    └─────────────────────────────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════
与现有中间件的协作
═══════════════════════════════════════════════════════════════════════════

    - LoopDefenseMiddleware: 互补 —— 一个管 token 预算，一个管步数 + 行为模式；
      谁先触发谁生效
    - ErrorRecoveryMiddleware: AgentTrace 在 wrap_tool_call 外层，
      测量的延迟包含 ErrorRecovery 的重试时间
    - HumanInLoopMiddleware: AgentTrace 在 after_model 中晚于 HITL 执行，
      trace 记录捕获最终状态（含 HITL 的 blocked/rejected 标记）

使用方式：
    from src.agent.middleware import AgentTraceMiddleware
    agent = create_agent(..., middleware=[..., AgentTraceMiddleware(), ...])
"""

from __future__ import annotations

import time
from typing import Any, Callable, Awaitable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

from src.agent.common.context import ContextSchema
from src.agent.common.session import make_session_key
from src.agent.state import AniPetState
from src.agent.middleware.loop_defense import _classify_error


# ==========================================================================
# 配置常量
# ==========================================================================

MAX_TOKEN_BUDGET = 1_000_000        # 会话级 Token 预算上限
BUDGET_WARNING_RATIO = 0.8          # 消耗至 80% 时发出提醒
BUDGET_RESET_COOLDOWN = 3           # 预算重置后至少过 N 轮才能再次提醒
RESULT_PREVIEW_MAX_CHARS = 200      # 工具结果在 trace 中的最大截断长度
TRACE_RECORD_MAX_COUNT = 50         # state 中 _trace_records 的最大条数


# ==========================================================================
# Token 提取工具函数
# ==========================================================================

def _extract_token_usage(ai_msg: AIMessage) -> dict[str, int | None]:
    """从 AIMessage 中提取 token 使用量（多 provider 兼容）。

    优先级：
    1. ai_msg.usage_metadata（LangChain v0.3+ 标准）
    2. ai_msg.response_metadata["token_usage"]（OpenAI/DeepSeek 格式）
    3. 都不可用 → 返回 None 值

    Args:
        ai_msg: LLM 返回的 AIMessage 实例

    Returns:
        dict: {"input_tokens": int|None, "output_tokens": int|None, "total_tokens": int|None}
    """
    # 方式 1：LangChain 标准 usage_metadata（UsageMetadata 对象或 dict）
    if hasattr(ai_msg, "usage_metadata") and ai_msg.usage_metadata:
        um = ai_msg.usage_metadata
        if isinstance(um, dict):
            return {
                "input_tokens": um.get("input_tokens"),
                "output_tokens": um.get("output_tokens"),
                "total_tokens": um.get("total_tokens"),
            }
        # UsageMetadata Pydantic 对象
        return {
            "input_tokens": getattr(um, "input_tokens", None),
            "output_tokens": getattr(um, "output_tokens", None),
            "total_tokens": getattr(um, "total_tokens", None),
        }

    # 方式 2：OpenAI / DeepSeek 格式 response_metadata["token_usage"]
    rm = getattr(ai_msg, "response_metadata", {}) or {}
    token_usage = rm.get("token_usage")
    if token_usage and isinstance(token_usage, dict):
        return {
            "input_tokens": token_usage.get("prompt_tokens") or token_usage.get("input_tokens"),
            "output_tokens": token_usage.get("completion_tokens") or token_usage.get("output_tokens"),
            "total_tokens": token_usage.get("total_tokens"),
        }

    # 方式 3：response_metadata 顶层可能有 usage 字段（Anthropic 格式）
    usage = rm.get("usage")
    if usage and isinstance(usage, dict):
        return {
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "total_tokens": None,  # Anthropic 一般不在顶层放 total
        }

    # 不可用
    return {"input_tokens": None, "output_tokens": None, "total_tokens": None}


def _detect_error_markers(content: str) -> str | None:
    """从工具结果文本中检测错误信号并返回错误类型。

    复用 loop_defense 的 _classify_error 做稳定分类。

    Args:
        content: 工具执行结果的文本内容

    Returns:
        str | None: 错误分类标签，无错误时返回 None
    """
    error_markers = [
        "❌", "⛔", "参数校验失败", "工具执行出错",
        "工具执行异常", "操作被安全策略禁止", "用户取消了操作", "用户拒绝",
    ]
    for marker in error_markers:
        if marker in content:
            return _classify_error(content)
    # shell 错误检测
    content_lower = content.lower()
    if "exit code:" in content_lower or "命令执行超时" in content:
        return _classify_error(content)
    return None


# ==========================================================================
# AgentTraceMiddleware
# ==========================================================================

class AgentTraceMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """Agent 追踪中间件 —— Token 预算控制 + 工具调用记录。

    before_model: 检查 token 预算，超限注入熔断提示
    after_model:  从 AIMessage 提取 token 消耗，组装 trace 记录
    wrap_tool_call: 记录每个工具的调用详情（名称/参数/结果/耗时/错误）

    新版 API：state_schema = AniPetState 让 state 参数获得完整类型提示。
    纯观察者模式：wrap_tool_call 不修改工具行为，不修改返回值。
    """

    state_schema = AniPetState

    def __init__(self) -> None:
        super().__init__()
        # 会话级内存状态（不写入 state，仅中间件内部使用）
        self._turn_start_times: dict[str, float] = {}     # session_key → turn 开始时间
        self._pending_tool_calls: dict[str, list[dict]] = {}  # session_key → 当前轮工具调用列表

    # ==================================================================
    # 会话隔离
    # ==================================================================

    @staticmethod
    def _make_session_key(runtime: Runtime[ContextSchema] | None) -> str:
        """从 runtime 和当前 LangGraph 配置中提取会话标识符（委托给公共工具函数）。"""
        return make_session_key(runtime)

    # ==================================================================
    # before_model: 预算检查 + 轮次开始
    # ==================================================================

    async def abefore_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 推理前：检查 token 预算，超限自动重置（不硬停）。

        执行流程：
        1. 递增 _trace_turn_number
        2. 检查 _trace_token_budget_remaining
           ≤0 → 自动重置预算 + 通知前端（不阻止执行）
           <20% → 轻量提醒（不阻止执行）
        3. 记录 turn_start_time 用于延迟计算
        4. 清空当前轮 pending_tool_calls

        设计理念：token 预算是提醒机制而非枷锁。用户付费使用 API，
        不应被代码强制中断工作流。预算重置时通知前端即可。

        Args:
            state: 当前 Agent 状态
            runtime: 运行时上下文

        Returns:
            dict | None: 包含轮次、预算、可选告警消息的状态更新
        """
        session_key = self._make_session_key(runtime)

        # ── 轮次递增 ──────────────────────────────────────────────
        turn = state.get("_trace_turn_number", 0) + 1

        # ── 预算检查 ──────────────────────────────────────────────
        budget_remaining = state.get("_trace_token_budget_remaining", MAX_TOKEN_BUDGET)
        budget_warning_threshold = int(MAX_TOKEN_BUDGET * (1 - BUDGET_WARNING_RATIO))
        last_budget_reset_turn = state.get("_last_budget_reset_turn", 0)
        updates: dict[str, Any] = {
            "_trace_turn_number": turn,
            "_trace_token_budget_remaining": budget_remaining,
        }

        if budget_remaining <= 0:
            # ── 预算耗尽 → 自动重置（不阻止，不弹窗）──────────────
            budget_remaining = MAX_TOKEN_BUDGET
            updates["_trace_token_budget_remaining"] = budget_remaining
            updates["_last_budget_reset_turn"] = turn
            updates["_budget_warning_issued"] = False  # 新一轮预算周期，重置警告标记
            logger.info(
                "Token 预算自动重置（第 %d 轮），追加 %s。已累计至少一轮预算周期。",
                turn, f"{MAX_TOKEN_BUDGET:,}",
            )
            # 通知前端：预算已重置
            try:
                from langgraph.config import get_stream_writer
                get_stream_writer()({
                    "type": "token_budget",
                    "action": "reset",
                    "budget_total": MAX_TOKEN_BUDGET,
                    "turn": turn,
                    "message": f"会话 token 预算已自动重置为 {MAX_TOKEN_BUDGET:,}，Agent 继续执行。",
                })
            except Exception:
                pass

        elif (
            budget_remaining <= budget_warning_threshold
            and not state.get("_budget_warning_issued")
            and (turn - last_budget_reset_turn) >= BUDGET_RESET_COOLDOWN
        ):
            # ── 预算偏低 → 轻量提醒（仅一次，有冷却期）────────────
            percent_used = int((1 - budget_remaining / MAX_TOKEN_BUDGET) * 100)
            updates["messages"] = [
                HumanMessage(
                    content=(
                        f"【Token 预算提醒】已消耗约 {percent_used}%，"
                        f"剩余 {budget_remaining:,} / {MAX_TOKEN_BUDGET:,}。"
                        f"请合理安排后续步骤，优先完成核心任务。"
                        f"预算耗尽时会自动补充，无需担心工作中断。"
                    )
                )
            ]
            updates["_budget_warning_issued"] = True
            # 通知前端：预算偏低
            try:
                from langgraph.config import get_stream_writer
                get_stream_writer()({
                    "type": "token_budget",
                    "action": "warning",
                    "percent_used": percent_used,
                    "budget_remaining": budget_remaining,
                    "budget_total": MAX_TOKEN_BUDGET,
                })
            except Exception:
                pass

        # ── 记录 turn 开始时间（用于 after_model 计算 LLM 延迟）──
        self._turn_start_times[session_key] = time.time()

        # ── 清空当前轮工具调用列表 ────────────────────────────────
        self._pending_tool_calls[session_key] = []

        # Emit step start event for frontend trace
        try:
            from langgraph.config import get_stream_writer
            get_stream_writer()({
                "type": "step",
                "phase": "model_start",
                "turn": turn,
                "budget_remaining": budget_remaining,
            })
        except Exception:
            pass

        return updates

    # ==================================================================
    # after_model: 记录 token 消耗 + 组装 trace 记录
    # ==================================================================

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 推理后：提取 token 消耗，组装并追加 trace 记录。

        执行流程：
        1. 从最新 AIMessage 提取 token_usage
        2. 计算 LLM 推理延迟
        3. 从预算中扣除当轮消耗
        4. 组装 trace 记录 → 追加到 _trace_records → 裁剪

        Args:
            state: 当前 Agent 状态
            runtime: 运行时上下文

        Returns:
            dict | None: 包含 _trace_records, _trace_token_budget_remaining 的状态更新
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

        # ── 提取 token 消耗 ──────────────────────────────────────
        token_usage = _extract_token_usage(last_ai_msg)
        total_tokens = token_usage.get("total_tokens")
        if total_tokens is None:
            # 如果 provider 没给 total，从 input + output 估算
            inp = token_usage.get("input_tokens")
            out = token_usage.get("output_tokens")
            if inp is not None and out is not None:
                total_tokens = inp + out

        # ── 计算 LLM 延迟 ────────────────────────────────────────
        turn_start = self._turn_start_times.pop(session_key, None)
        latency_ms = None
        if turn_start is not None:
            latency_ms = round((time.time() - turn_start) * 1000, 1)

        # ── 扣除 token 预算 ──────────────────────────────────────
        budget_before = state.get("_trace_token_budget_remaining", MAX_TOKEN_BUDGET)
        if total_tokens is not None:
            budget_after = max(0, budget_before - total_tokens)
        else:
            budget_after = budget_before  # 无法提取时不扣减（安全策略）

        # ── 收集当前轮工具调用 ──────────────────────────────────
        tool_calls = self._pending_tool_calls.pop(session_key, [])

        # ── 组装 trace 记录 ──────────────────────────────────────
        turn = state.get("_trace_turn_number", 0)
        record: dict[str, Any] = {
            "turn": turn,
            "timestamp": time.time(),
            "model": {
                "input_tokens": token_usage.get("input_tokens"),
                "output_tokens": token_usage.get("output_tokens"),
                "total_tokens": total_tokens,
                "latency_ms": latency_ms,
            },
            "tool_calls": tool_calls,
            "budget_remaining": budget_after,
        }

        # ── 追加到 _trace_records，裁剪到上限 ──────────────────
        records = list(state.get("_trace_records", []))
        records.append(record)
        if len(records) > TRACE_RECORD_MAX_COUNT:
            records = records[-TRACE_RECORD_MAX_COUNT:]

        # Emit rich custom event for frontend trace panel
        try:
            from langgraph.config import get_stream_writer
            get_stream_writer()({
                "type": "step",
                "phase": "model_end",
                "turn": turn,
                "tokens": {
                    "input": token_usage.get("input_tokens"),
                    "output": token_usage.get("output_tokens"),
                    "total": total_tokens,
                },
                "latency_ms": latency_ms,
                "budget_remaining": budget_after,
                "tool_calls_count": len(tool_calls),
            })
        except Exception:
            pass

        return {
            "_trace_records": records,
            "_trace_token_budget_remaining": budget_after,
        }

    # ==================================================================
    # wrap_tool_call: 记录工具调用详情
    # ==================================================================

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        """包裹工具调用：记录名称/参数/结果/耗时/错误类型（纯观察者模式）。

        不修改工具执行行为，不修改返回值。
        仅在执行前后采集数据，追加到当前轮的 pending_tool_calls 列表。

        Args:
            request: 工具调用请求对象（含 tool_call dict / tool 对象 / state / runtime）
            handler: 实际执行函数（经过内层中间件包装）

        Returns:
            ToolMessage | Command: 工具执行结果（原样透传）
        """
        tool_name = request.tool_call.get("name", "unknown") if isinstance(request.tool_call, dict) else "unknown"
        args = request.tool_call.get("args", {}) if isinstance(request.tool_call, dict) else {}
        tool_call_id = request.tool_call.get("id", "") if isinstance(request.tool_call, dict) else ""
        runtime = request.runtime
        session_key = self._make_session_key(runtime)

        # ── 安全截断参数（避免过长的 base64/二进制内容撑大 state）──
        safe_args: dict[str, Any] = {}
        for k, v in args.items():
            if isinstance(v, str) and len(v) > RESULT_PREVIEW_MAX_CHARS:
                safe_args[k] = v[:RESULT_PREVIEW_MAX_CHARS] + "..."
            else:
                safe_args[k] = v

        # ── 记录开始时间 ──────────────────────────────────────────
        start_time = time.time()

        try:
            result = await handler(request)
        except Exception as e:
            # 异常透传，但记录到 trace
            latency_ms = round((time.time() - start_time) * 1000, 1)
            error_type = _classify_error(str(e))
            tool_record = {
                "name": tool_name,
                "args": safe_args,
                "id": tool_call_id,
                "result_preview": f"[Exception] {str(e)[:RESULT_PREVIEW_MAX_CHARS]}",
                "status": "error",
                "latency_ms": latency_ms,
                "error_type": error_type,
            }
            pending = self._pending_tool_calls.setdefault(session_key, [])
            pending.append(tool_record)
            raise

        # ── 提取结果内容 ──────────────────────────────────────────
        latency_ms = round((time.time() - start_time) * 1000, 1)

        if isinstance(result, ToolMessage):
            content = result.content if hasattr(result, "content") else str(result)
            if not isinstance(content, str):
                content = str(content)
        elif isinstance(result, Command):
            # Command 对象：不解析内部结构，记录 update 类型
            tool_record = {
                "name": tool_name,
                "args": safe_args,
                "id": tool_call_id,
                "result_preview": "[Command update]",
                "status": "success",
                "latency_ms": latency_ms,
                "error_type": None,
            }
            pending = self._pending_tool_calls.setdefault(session_key, [])
            pending.append(tool_record)
            return result
        else:
            content = str(result)

        # ── 判断状态和错误类型 ────────────────────────────────────
        error_type = _detect_error_markers(content)
        status = "error" if error_type else "success"

        # 截断结果内容
        result_preview = content[:RESULT_PREVIEW_MAX_CHARS] if len(content) > RESULT_PREVIEW_MAX_CHARS else content

        tool_record = {
            "name": tool_name,
            "args": safe_args,
            "id": tool_call_id,
            "result_preview": result_preview,
            "status": status,
            "latency_ms": latency_ms,
            "error_type": error_type,
        }

        pending = self._pending_tool_calls.setdefault(session_key, [])
        pending.append(tool_record)

        # Emit tool execution event for frontend trace
        try:
            from langgraph.config import get_stream_writer
            get_stream_writer()({
                "type": "step",
                "phase": "tool",
                "name": tool_name,
                "status": status,
                "latency_ms": latency_ms,
                "preview": result_preview[:100] if result_preview else "",
                "error_type": error_type,
            })
        except Exception:
            pass

        return result
