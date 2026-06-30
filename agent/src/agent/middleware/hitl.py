"""人机交互中间件（HumanInLoopMiddleware）—— 正确的 interrupt + Command 模式。

本模块替代旧 ToolGuardMiddleware 中错误的 HITL 实现，采用
LangGraph 官方的 interrupt() 机制实现真正的图暂停和恢复。

问题背景：
    旧方案在 wrap_tool_call 中返回 ToolMessage("⚠️ 需要确认...") 来"暂停"——
    但 wrap_tool_call 无法真正暂停图，ToolMessage 是伪造的工具结果，
    LLM 可能误解，工具从未被执行，整个流程不可靠。

正确方案（本模块）：
    在 after_model 钩子中（LLM 生成 tool_calls 之后、ToolNode 执行之前）：
    1. 对每个 tool_call 用 SafetyGuard 做风险分类
    2. blocked → 保留 tool_call，添加错误 ToolMessage（不修改 AIMessage）
    3. confirm → 调用 interrupt() 暂停图 → 前端展示确认框
    4. 用户通过 Command(resume=True/False) 恢复图执行
    5. auto → 原样放行，直接进入 ToolNode 执行

    关键设计决策 —— 不修改 AIMessage.tool_calls：
    - 保留所有 tool_calls（包括 blocked/rejected）→ ToolNode 根据
      是否已有 ToolMessage 来决定是否执行
    - blocked/rejected 的 tool_call 提前注入 ToolMessage → ToolNode 跳过
    - auto/approved 的 tool_call 没有 ToolMessage → ToolNode 正常执行
    - 好处：AIMessage 中的 tool_call_id 与 ToolMessage 始终一一对应，
      满足 OpenAI API 要求，不会出现孤儿 tool_call_id

钩子位置：
    after_model: LLM 生成回复后 → 拦截 tool_calls → 分类处理

与后端 backend/agent/graph.py 的关系：
    后端使用独立的图节点 safety_check_node + await_approval_node，
    模式一致（interrupt + Command），但不适用于 create_agent 自动生成的图。
    本中间件在 create_agent 中间件层实现相同模式。

使用方式：
    from src.agent.middleware import HumanInLoopMiddleware
    agent = create_agent(..., middleware=[HumanInLoopMiddleware()])
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from src.agent.common.context import ContextSchema
from src.agent.safety import SafetyGuard
from src.agent.state import AniPetState

# 审批缓存有效期（秒）：同一工具在此时间内不重复弹确认框
APPROVAL_CACHE_TTL = 60


class HumanInLoopMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """人机交互中间件 —— after_model 拦截 + interrupt() 暂停 + Command 恢复。

    工作流程（after_model 钩子）：
        1. 检查最新 AIMessage 是否有 tool_calls
        2. 对每个 tool_call 调用 SafetyGuard.classify() 分类
        3. auto → 保留 tool_call，ToolNode 正常执行
        4. confirm → interrupt() 暂停图 → 等待用户确认
           - 用户确认 → 保留 tool_call，ToolNode 正常执行
           - 用户拒绝 → 保留 tool_call，注入拒绝 ToolMessage → ToolNode 跳过
        5. blocked → 保留 tool_call，注入错误 ToolMessage → ToolNode 跳过

    关键设计：不修改 AIMessage.tool_calls。
    所有 tool_call_id 都保留在 AIMessage 中，每个都有对应的 ToolMessage。
    OpenAI API 要求每个 tool_call_id 都必须有 ToolMessage 跟随，此设计天然满足。

    与 ToolGuardMiddleware 的分工：
        - HumanInLoopMiddleware（本模块）：after_model 阶段做安全分类 + HITL
        - ToolGuardMiddleware：wrap_tool_call 阶段做 Pydantic 参数校验
        - ErrorRecoveryMiddleware：wrap_tool_call 阶段做错误回传

    新版 API：state_schema = AniPetState 让 after_model 钩子获得完整类型提示。
    """

    state_schema = AniPetState

    def __init__(self) -> None:
        """初始化 HITL 中间件。

        创建 SafetyGuard 实例用于工具风险分类。
        SafetyGuard.TOOL_RISK 表定义了每个工具的默认风险等级。

        审批缓存：同一工具在 APPROVAL_CACHE_TTL 秒内批准后，
        不再重复弹出确认框（防止死循环时反复弹窗）。
        """
        super().__init__()
        self._safety = SafetyGuard()
        # 审批缓存：{tool_name: expiry_timestamp}
        self._approval_cache: dict[str, float] = {}

    # ------------------------------------------------------------------
    # after_model: 拦截 tool_calls → 分类 → interrupt / 放行 / 阻止
    # ------------------------------------------------------------------

    def after_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 生成回复后：检查 tool_calls，分类处理。

        执行流程：
        1. 获取最新 AIMessage
        2. 如果没有 tool_calls → 不处理
        3. 遍历 tool_calls，用 SafetyGuard 分类
        4. auto → 保留（ToolNode 正常执行）
        5. confirm → interrupt() 暂停 → 用户确认/拒绝
           - 确认：保留 tool_call，ToolNode 正常执行
           - 拒绝：注入 error ToolMessage，ToolNode 跳过
        6. blocked → 注入 error ToolMessage，ToolNode 跳过

        重要：不修改 AIMessage.tool_calls。所有 tool_call 都保留，
        blocked/rejected 的通过提前注入 ToolMessage 让 ToolNode 跳过执行。

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 包含人工 ToolMessages 的状态更新，或 None
        """
        messages = state["messages"]
        if not messages:
            return None

        # 找到最新的 AIMessage（LLM 刚生成的回复）
        last_ai_msg = next(
            (msg for msg in reversed(messages) if isinstance(msg, AIMessage)),
            None,
        )
        if last_ai_msg is None or not last_ai_msg.tool_calls:
            return None  # 没有工具调用，不处理

        # 分类处理每个 tool_call
        artificial_messages: list[ToolMessage] = []  # 人工生成的 ToolMessage（blocked/rejected）
        has_confirm = False

        for tc in last_ai_msg.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            tool_call_id = tc["id"]

            risk = self._safety.classify(tool_name, tool_args)

            if risk == "blocked":
                # 高危操作 → 提前注入 error ToolMessage
                # tool_call 保留在 AIMessage 中，ToolNode 检测到已有 ToolMessage → 跳过执行
                artificial_messages.append(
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
                continue

            if risk == "confirm":
                # 中等风险 → 检查审批缓存
                has_confirm = True

                # 如果缓存中有该工具的有效审批 → 跳过 interrupt，直接放行
                cache_expiry = self._approval_cache.get(tool_name, 0)
                if time.time() < cache_expiry:
                    # 审批仍在缓存有效期内，直接放行
                    continue

                approval_id = str(uuid.uuid4())[:8]

                # 构建中断信息（前端展示用）
                params_display = {
                    k: str(v)[:200] for k, v in tool_args.items()
                }
                interrupt_payload: dict[str, Any] = {
                    "type": "approval_required",
                    "approval_id": approval_id,
                    "tool": tool_name,
                    "params": params_display,
                }

                # === LangGraph interrupt() — 图在此检查点暂停 ===
                # 前端通过 stream 监听 interrupt 事件 → 展示确认框
                # 用户点击确认 → 前端调用 Command(resume=True)
                # 用户点击拒绝 → 前端调用 Command(resume=False)
                # 图从检查点恢复，interrupt() 返回用户的选择
                approved = interrupt(interrupt_payload)

                if not approved:
                    # 用户拒绝 → 保留 tool_call，提前注入 error ToolMessage
                    # ToolNode 检测到已有 ToolMessage → 跳过执行
                    artificial_messages.append(
                        ToolMessage(
                            content=(
                                f"⛔ 用户拒绝了操作 [{tool_name}]。"
                                f"请尝试其他方案，或向用户解释为什么需要此操作。"
                            ),
                            name=tool_name,
                            tool_call_id=tool_call_id,
                            status="error",
                        )
                    )
                else:
                    # 用户确认 → 缓存审批（APPROVAL_CACHE_TTL 秒内不重复确认）
                    self._approval_cache[tool_name] = time.time() + APPROVAL_CACHE_TTL
                # 用户确认 → tool_call 保留在 AIMessage 中，无 ToolMessage → ToolNode 正常执行
                continue

            # risk == "auto": 安全操作 → 保留 tool_call，无 ToolMessage → ToolNode 正常执行

        # 如果没有变更，不返回更新
        if not has_confirm and len(artificial_messages) == 0:
            return None

        # 返回人工生成的 ToolMessage。
        # AIMessage 的 tool_calls 不修改 —— 所有 tool_call 都保留。
        # blocked/rejected 的 tool_call 已有 error ToolMessage → ToolNode 跳过。
        # auto/approved 的 tool_call 没有 ToolMessage → ToolNode 正常执行。
        # 每个 tool_call_id 都有对应的 ToolMessage，满足 OpenAI API 要求。
        if artificial_messages:
            return {"messages": artificial_messages}
        return None

    # ------------------------------------------------------------------
    # 异步代理（LangGraph 优先调用 async 版本）
    # ------------------------------------------------------------------

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """异步版 after_model —— 直接代理到同步版本。

        interrupt() 和 SafetyGuard 分类都是同步操作，
        LangGraph 框架会自动管理事件循环调度。

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: 运行时上下文

        Returns:
            dict | None: 同 after_model
        """
        return self.after_model(state, runtime)
