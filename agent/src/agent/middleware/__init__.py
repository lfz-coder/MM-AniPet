"""Agent 中间件包 —— 基于 LangChain AgentMiddleware 的四层工具可靠性架构。

本包提供 create_agent 可用的中间件，在 Agent 循环的各个阶段
插入自定义逻辑：

四层架构映射到中间件：

    第一层 - 结构化定义层：
        tools/definitions.py → 工具元数据的单一事实来源（驱动 RAG 检索索引）

    第二层 - 推理策略层：
        ToolRetrievalMiddleware → RAG 驱动的工具检索，按用户意图筛选 top-K 工具
        （与 tools/retriever.py 配合）

    第三层 - 执行护栏层：
        HumanInLoopMiddleware → after_model 安全分类 + interrupt() 人机确认
        ToolGuardMiddleware → wrap_tool_call Pydantic 参数二次校验

    第四层 - 自愈修复层：
        ErrorRecoveryMiddleware → wrap_tool_call 错误回传闭环 + after_model 状态反思

    死循环治理层（三道防线）：
        LoopDefenseMiddleware → before_model 步数预算 + after_model 哈希去重/语义检测
                                + wrap_tool_call 错误模式匹配 + 分级干预注入

    基础中间件：
        SummaryMiddleware → before_model 对话摘要 + after_agent Store 持久化

执行流程（按图循环顺序）：

    ┌─ before_model ──────────────────────────────────────────┐
    │  1. ToolRetrievalMiddleware  筛选相关工具（RAG 检索）    │
    │  2. SummaryMiddleware        管理上下文（超长→摘要）     │
    └──────────────────────────────────────────────────────────┘
                           ↓
                     [LLM 推理]
                           ↓
    ┌─ after_model ───────────────────────────────────────────┐
    │  3. HumanInLoopMiddleware   安全分类 + interrupt 确认   │
    │     ├── auto    → 直接放行到 ToolNode                   │
    │     ├── confirm → interrupt() 暂停 → 用户确认/拒绝      │
    │     └── blocked → 移除 tool_call + 错误消息              │
    └──────────────────────────────────────────────────────────┘
                           ↓
    ┌─ wrap_tool_call（ToolNode 执行每个工具时）───────────────┐
    │  4. ToolGuardMiddleware     Pydantic 参数二次校验        │
    │  5. ErrorRecoveryMiddleware 错误捕获 + 重试引导          │
    └──────────────────────────────────────────────────────────┘
                           ↓
    ┌─ after_model ───────────────────────────────────────────┐
    │  6. ErrorRecoveryMiddleware 状态反思注入                 │
    │     （检查工具执行结果 → 注入反思提示给 LLM）            │
    └──────────────────────────────────────────────────────────┘
                           ↓
                     [继续循环]
                           ↓
    ┌─ after_agent ───────────────────────────────────────────┐
    │  7. SummaryMiddleware       保存摘要到 Store            │
    └──────────────────────────────────────────────────────────┘

钩子说明：
    before_model  → 在 LLM 调用前执行
    after_model   → 在 LLM 调用后执行
    wrap_tool_call → 拦截每个工具调用
    after_agent   → Agent 结束后执行

使用方式：
    from src.agent.middleware import (
        ToolRetrievalMiddleware,
        SummaryMiddleware,
        HumanInLoopMiddleware,
        ToolGuardMiddleware,
        ErrorRecoveryMiddleware,
    )
    agent = create_agent(
        ...,
        middleware=[
            ToolRetrievalMiddleware(),    # 第 2 层：before_model RAG 工具筛选
            SummaryMiddleware(),          # 基础：before_model + after_agent
            HumanInLoopMiddleware(),      # 第 3 层：after_model HITL 安全审批
            ToolGuardMiddleware(),        # 第 3 层：wrap_tool_call Pydantic 校验
            ErrorRecoveryMiddleware(),    # 第 4 层：wrap_tool_call + after_model
        ],
    )
"""

from src.agent.middleware.emotion import EmotionMiddleware
from src.agent.middleware.error_recovery import ErrorRecoveryMiddleware
from src.agent.middleware.hitl import HumanInLoopMiddleware
from src.agent.middleware.loop_defense import LoopDefenseMiddleware
from src.agent.middleware.summary import SummaryMiddleware
from src.agent.middleware.tool_guard import ToolGuardMiddleware
from src.agent.middleware.tool_retrieval import ToolRetrievalMiddleware
from src.agent.middleware.trace import AgentTraceMiddleware

__all__ = [
    "AgentTraceMiddleware",
    "EmotionMiddleware",
    "ErrorRecoveryMiddleware",
    "HumanInLoopMiddleware",
    "LoopDefenseMiddleware",
    "SummaryMiddleware",
    "ToolGuardMiddleware",
    "ToolRetrievalMiddleware",
]
