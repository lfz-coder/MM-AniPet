"""统一安全沙箱中间件（SandboxMiddleware）—— 替代 SafetyPreFilterMiddleware。

本中间件是重构后的安全策略统一执行点。将原先分散在 6 个文件中的
安全逻辑收敛到一个中间件中，基于工具能力声明（ToolCapability）
自动执行对应的沙箱策略。

设计理念：
  一个中间件、一份能力表、一套沙箱规则 —— 全部安全决策在此收敛。

架构位置（after_model）：
  在 SafetyPreFilterMiddleware 原有的位置运行，但做了三件额外的事：
  1. 使用能力声明（ToolCapability）替代风险等级（TOOL_RISK）
  2. 自动提取所有 path_params/shell_params/url_params 并逐个检查
  3. 审计记录所有安全决策

与现有中间件的协作：
  - 注册在 HITL 之后 → after_model 反向执行 → 本中间件先运行
  - blocked 工具 → 注入 error ToolMessage（硬阻断，不弹确认框）
  - confirm 工具 → 原样放行，由 HITL 接管
  - ToolGuardMiddleware → 仍负责 Pydantic 参数校验
  - ErrorRecoveryMiddleware → 仍负责错误回传闭环

流程：
  LLM 推理 → after_model:
    1. 提取 tool_calls
    2. 查能力表 → 未知工具 → blocked
    3. 检查 fs 能力 → 提取 path_params → 快速黑名单检查
    4. 检查 shell 能力 → 提取 shell_params → 危险命令正则匹配
    5. 检查 net 能力 → 提取 url_params → URL 安全校验
    6. blocked → 注入 error ToolMessage + 审计
    7. 非 blocked → 放行

使用方式：
    from src.agent.middleware.sandbox_middleware import SandboxMiddleware
    agent = create_agent(..., middleware=[SandboxMiddleware(), ...])
"""

from __future__ import annotations

import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.common.session import make_session_key
from src.agent.sandbox.audit import auditor
from src.agent.sandbox.capabilities import (
    FsAccess,
    NetAccess,
    ShellAccess,
    get_capability,
    get_path_params,
    get_shell_params,
    get_url_params,
)
from src.agent.sandbox.fs_sandbox import fs_sandbox
from src.agent.sandbox.net_sandbox import net_sandbox
from src.agent.state import AniPetState

logger = logging.getLogger(__name__)


# =============================================================================
# SandboxMiddleware
# =============================================================================


class SandboxMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """统一安全沙箱中间件 —— 能力校验 + 路径检查 + 命令检测 + URL 防护 + 审计。

    after_model 钩子：
      在 LLM 生成 tool_calls 后、ToolNode 执行前，对每个工具调用
      执行安全校验。blocked 的工具注入 error ToolMessage 强制跳过。

    职责边界：
      - 本中间件：安全策略执行（能力校验 / 黑名单 / 危险模式 / SSRF）
      - 官方 HITL：用户审批（confirm 级工具）
      - ToolGuardMiddleware：Pydantic 参数校验
      - ErrorRecoveryMiddleware：错误回传闭环
    """

    state_schema = AniPetState

    # ------------------------------------------------------------------
    # after_model: 拦截 tool_calls → 安全校验 → blocked 工具注入错误
    # ------------------------------------------------------------------

    def after_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 生成回复后：对每个 tool_call 执行安全沙箱校验。

        blocked 判定条件（满足任一即 blocked）：
          - 工具不在能力映射表中（未知工具）
          - 路径参数命中系统黑名单
          - Shell 命令匹配危险模式
          - URL 命中 SSRF 防护规则

        blocked 工具通过注入 error ToolMessage 强制跳过 ——
        tool_call 保留在 AIMessage 中，ToolNode 检测到已有 ToolMessage → 跳过执行。

        Args:
            state: 当前 Agent 状态
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 包含 error ToolMessages 的状态更新，或 None
        """
        messages = state.get("messages", [])
        if not messages:
            return None

        # 定位最新的 AIMessage
        last_ai_msg = next(
            (msg for msg in reversed(messages) if isinstance(msg, AIMessage)),
            None,
        )
        if last_ai_msg is None or not last_ai_msg.tool_calls:
            return None

        session_id = make_session_key(runtime)
        error_messages: list[ToolMessage] = []

        for tc in last_ai_msg.tool_calls:
            tool_name = tc.get("name", "unknown")
            args = tc.get("args", {})
            tool_call_id = tc.get("id", "")

            block_reason = self._check_tool(tool_name, args, session_id)

            if block_reason:
                error_messages.append(
                    ToolMessage(
                        content=(
                            f"⛔ 操作被安全沙箱阻止 [{tool_name}]\n"
                            f"原因: {block_reason}\n\n"
                            f"请尝试其他方案完成任务。"
                        ),
                        name=tool_name,
                        tool_call_id=tool_call_id,
                        status="error",
                    )
                )

        if error_messages:
            return {"messages": error_messages}
        return None

    # ------------------------------------------------------------------
    # 异步代理
    # ------------------------------------------------------------------

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """异步版 after_model —— 直接代理到同步版本。"""
        return self.after_model(state, runtime)

    # ------------------------------------------------------------------
    # 安全校验核心
    # ------------------------------------------------------------------

    def _check_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        session_id: str,
    ) -> str:
        """对单个工具调用执行完整安全校验。

        校验顺序（短路：首次不通过即返回原因）：
        1. 能力声明查询（未知工具 → blocked）
        2. 文件系统路径快速预检
        3. Shell 危险命令检测
        4. URL SSRF 防护

        Args:
            tool_name: 工具名称
            args: 工具参数字典
            session_id: 会话标识符

        Returns:
            str: 空字符串表示通过，非空字符串为阻止原因
        """
        # ── 1. 能力声明 ──────────────────────────────────────────
        cap = get_capability(tool_name)
        if cap is None:
            reason = f"未知工具 '{tool_name}'，不在安全能力映射表中"
            auditor.record(
                session_id=session_id,
                tool_name=tool_name,
                decision="blocked",
                reason=reason,
                args=args,
            )
            try:
                from langgraph.config import get_stream_writer
                writer = get_stream_writer()
                writer({
                    "type": "sandbox",
                    "action": "blocked",
                    "tool": tool_name,
                    "reason": reason,
                })
            except Exception:
                pass
            return reason

        # ── 2. 文件系统路径检查 ──────────────────────────────────
        if cap.fs >= FsAccess.READ:
            for param_name in get_path_params(tool_name):
                # 处理单值和列表值（如 ingest_documents 的 paths）
                raw_value = args.get(param_name, "")
                paths_to_check = raw_value if isinstance(raw_value, list) else [raw_value]
                for p in paths_to_check:
                    p_str = str(p) if p else ""
                    if not p_str:
                        continue
                    result = fs_sandbox.quick_check(p_str)
                    if not result.ok:
                        auditor.record(
                            session_id=session_id,
                            tool_name=tool_name,
                            decision="blocked",
                            reason=result.message,
                            path=p_str,
                            args=args,
                        )
                        try:
                            from langgraph.config import get_stream_writer
                            writer = get_stream_writer()
                            writer({
                                "type": "sandbox",
                                "action": "blocked",
                                "tool": tool_name,
                                "reason": result.message,
                            })
                        except Exception:
                            pass
                        return result.message

        # ── 3. Shell 危险命令检测 ────────────────────────────────
        if cap.shell >= ShellAccess.RESTRICTED:
            for param_name in get_shell_params(tool_name):
                command = args.get(param_name, "")
                if not command:
                    continue
                result = fs_sandbox.check_command(str(command))
                if not result.ok:
                    auditor.record(
                        session_id=session_id,
                        tool_name=tool_name,
                        decision="blocked",
                        reason=result.message,
                        args=args,
                    )
                    try:
                        from langgraph.config import get_stream_writer
                        writer = get_stream_writer()
                        writer({
                            "type": "sandbox",
                            "action": "blocked",
                            "tool": tool_name,
                            "reason": result.message,
                        })
                    except Exception:
                        pass
                    return result.message

        # ── 4. URL SSRF 防护 ─────────────────────────────────────
        if cap.net >= NetAccess.FETCH:
            for param_name in get_url_params(tool_name):
                url = args.get(param_name, "")
                if not url:
                    continue
                result = net_sandbox.validate_url(str(url))
                if not result.ok:
                    auditor.record(
                        session_id=session_id,
                        tool_name=tool_name,
                        decision="blocked",
                        reason=result.message,
                        url=str(url),
                        args=args,
                    )
                    try:
                        from langgraph.config import get_stream_writer
                        writer = get_stream_writer()
                        writer({
                            "type": "sandbox",
                            "action": "blocked",
                            "tool": tool_name,
                            "reason": result.message,
                        })
                    except Exception:
                        pass
                    return result.message

        # 全部通过 → 审计记录放行
        auditor.record(
            session_id=session_id,
            tool_name=tool_name,
            decision="allowed",
            reason="通过安全沙箱校验",
            args=args,
        )
        try:
            from langgraph.config import get_stream_writer
            writer = get_stream_writer()
            writer({
                "type": "sandbox",
                "action": "allowed",
                "tool": tool_name,
                "reason": "通过安全沙箱校验",
            })
        except Exception:
            pass
        return ""
