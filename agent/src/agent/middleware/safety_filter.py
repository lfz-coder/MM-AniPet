"""安全前置过滤中间件（SafetyPreFilterMiddleware）—— blocked 级工具硬阻断。

本模块在 after_model 阶段运行于官方 HumanInTheLoopMiddleware 之前，
仅负责 blocked 级工具的硬阻断（路径黑名单、危险命令等）。
confirm/auto 级工具原样放行，由下游官方 HITL 中间件接管。

职责边界：
    - 本模块：blocked 检测 → 注入 error ToolMessage（硬阻断，不弹窗）
    - 官方 HITL：confirm 检测 → interrupt()（人机交互：approve/edit/reject）
    - ToolGuardMiddleware：Pydantic 参数校验

钩子位置：
    after_model: LLM 生成 tool_calls 后 → 分类处理 blocked 工具
    （注册在官方 HITL 之后 → after_model 反向执行 → 本模块先运行）

设计理由：
    官方 HumanInTheLoopMiddleware 不支持 "blocked" 概念（仅 approve/edit/reject），
    路径黑名单和危险命令检测必须在前置步骤完成，避免对已确定要阻断的工具
    弹出无意义的确认弹窗。

使用方式：
    from src.agent.middleware.safety_filter import SafetyPreFilterMiddleware
    agent = create_agent(..., middleware=[
        ...,
        HumanInTheLoopMiddleware(interrupt_on=...),  # 官方 HITL
        SafetyPreFilterMiddleware(),                  # 前置阻断（注册在后 → 先执行）
        ...
    ])
"""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.safety import SafetyGuard
from src.agent.state import AniPetState


class SafetyPreFilterMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """安全前置过滤中间件 —— blocked 级工具硬阻断。

    工作流程（after_model 钩子，在官方 HITL 之前运行）：
        1. 检查最新 AIMessage 是否有 tool_calls
        2. 对每个 tool_call 调用 SafetyGuard.classify() 分类
        3. blocked → 注入 error ToolMessage，ToolNode 跳过执行
        4. confirm/auto → 原样放行（由下游官方 HITL 继续处理）

    blocked 判定条件（满足任一即 blocked）：
        - 工具名不在 TOOL_RISK 表中（未知工具）
        - 路径参数命中黑名单前缀（C:/Windows 等）
        - 路径参数包含黑名单片段（.ssh 等）
        - Shell 命令匹配危险模式（rm -rf / 等）

    关键设计：不修改 AIMessage.tool_calls。
    blocked 的 tool_call 保留在 AIMessage 中，提前注入 error ToolMessage，
    ToolNode 检测到已有 ToolMessage → 跳过执行。满足 OpenAI API 要求。
    """

    state_schema = AniPetState

    def __init__(self) -> None:
        """初始化安全前置过滤器。"""
        super().__init__()
        self._safety = SafetyGuard()

    # ------------------------------------------------------------------
    # after_model: 拦截 tool_calls → blocked 检测 → 注入 error ToolMessage
    # ------------------------------------------------------------------

    def after_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 生成回复后：检测 blocked 工具，注入 error ToolMessage。

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 包含 error ToolMessages 的状态更新，或 None
        """
        messages = state["messages"]
        if not messages:
            return None

        # 找到最新的 AIMessage
        last_ai_msg = next(
            (msg for msg in reversed(messages) if isinstance(msg, AIMessage)),
            None,
        )
        if last_ai_msg is None or not last_ai_msg.tool_calls:
            return None

        # 对每个 tool_call 做 blocked 检测
        error_messages: list[ToolMessage] = []

        for tc in last_ai_msg.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            tool_call_id = tc["id"]

            risk = self._safety.classify(tool_name, tool_args)

            if risk == "blocked":
                # 硬阻断：注入 error ToolMessage
                # tool_call 保留在 AIMessage 中，ToolNode 检测到已有 ToolMessage → 跳过执行
                error_messages.append(
                    ToolMessage(
                        content=(
                            f"⛔ 操作被安全策略禁止 [{tool_name}]。"
                            f"该操作已超出安全边界，请尝试其他方案完成任务。"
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
