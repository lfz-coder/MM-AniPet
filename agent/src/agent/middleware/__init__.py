"""Agent 中间件包 —— 基于 LangChain AgentMiddleware 的四层工具可靠性架构。

本包提供 create_agent 可用的中间件，在 Agent 循环的各个阶段
插入自定义逻辑：

四层架构映射到中间件：

    第一层 - 结构化定义层：
        tools/definitions.py → 工具元数据的单一事实来源（驱动 RAG 检索索引）

    第二层 - 推理策略层：
        ToolRetrievalMiddleware → RAG 驱动的工具检索，按用户意图筛选 top-K 工具

    第三层 - 执行护栏层（混合 HITL + 安全沙箱）：
        SandboxMiddleware → ★ 统一安全沙箱（能力校验 + 路径检查 + 命令检测 + URL防护 + 审计）
        SafetyPreFilterMiddleware → ⚠️ 旧架构（已弃用，保留供参考）
        官方 HumanInTheLoopMiddleware → after_model interrupt() 人机交互（approve/edit/reject）
        ToolGuardMiddleware → wrap_tool_call Pydantic 参数二次校验

    第四层 - 自愈修复层：
        ErrorRecoveryMiddleware → wrap_tool_call 错误回传闭环 + after_model 状态反思

    死循环治理层（三道防线）：
        LoopDefenseMiddleware → before_model 步数预算 + after_model 哈希去重/语义检测

    基础中间件：
        SummaryMiddleware → before_model 对话摘要 + after_agent Store 持久化

混合 HITL + 安全沙箱执行流程：

    ┌─ after_model（反向执行）──────────────────────────────────┐
    │  1. SandboxMiddleware        ★ 统一安全沙箱               │
    │     ├── 能力表查询 → 未知工具 → blocked                   │
    │     ├── 路径快速预检 → 黑名单命中 → blocked               │
    │     ├── 命令危险检测 → 匹配危险模式 → blocked             │
    │     ├── URL 安全校验 → SSRF 风险 → blocked                │
    │     └── 全部通过 → 放行                                    │
    │  2. SafetyPreFilterMiddleware  ⚠️ 旧（保留但冗余）        │
    │  3. 官方 HumanInTheLoopMiddleware  人机交互                │
    │     ├── interrupt_on[tool]=True → interrupt() → approve   │
    │     └── interrupt_on[tool]=False → 直接放行                │
    └────────────────────────────────────────────────────────────┘

钩子说明：
    before_model  → 在 LLM 调用前执行
    after_model   → 在 LLM 调用后执行（注册顺序反向）
    wrap_tool_call → 拦截每个工具调用（注册顺序嵌套）
    after_agent   → Agent 结束后执行

使用方式：
    from langchain.agents.middleware import HumanInTheLoopMiddleware
    from src.agent.middleware import SandboxMiddleware
"""

from src.agent.middleware.emotion import EmotionMiddleware
from src.agent.middleware.error_recovery import ErrorRecoveryMiddleware
from src.agent.middleware.loop_defense import LoopDefenseMiddleware
from src.agent.middleware.safety_filter import SafetyPreFilterMiddleware  # ⚠️ 旧架构，已弃用
from src.agent.middleware.sandbox_middleware import SandboxMiddleware     # ★ 新架构：统一安全沙箱
from src.agent.middleware.summary import SummaryMiddleware
from src.agent.middleware.tool_guard import ToolGuardMiddleware
from src.agent.middleware.tool_retrieval import ToolRetrievalMiddleware
from src.agent.middleware.trace import AgentTraceMiddleware

__all__ = [
    "AgentTraceMiddleware",
    "EmotionMiddleware",
    "ErrorRecoveryMiddleware",
    "LoopDefenseMiddleware",
    "SafetyPreFilterMiddleware",   # ⚠️ 旧架构
    "SandboxMiddleware",           # ★ 新架构
    "SummaryMiddleware",
    "ToolGuardMiddleware",
    "ToolRetrievalMiddleware",
]
