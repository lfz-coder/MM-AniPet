"""AniPet 自定义 Agent 状态定义。

本模块定义 AniPetState —— 继承 LangChain 官方 AgentState 并扩展
宠物专属字段，供 agent_graph 和 middleware 共同使用。

为什么要独立文件？
    避免 agent_graph.py ↔ middleware 之间的循环导入。
    AniPetState 是 agent_graph 和 middleware 的共享类型，
    放在 state 包中让双方都能安全导入。
"""

from typing import Annotated, Any, Literal, NotRequired

from langchain.agents import AgentState

# Emotion 类型 —— Agent 回复情感 → 前端贴纸
# 由 EmotionMiddleware 在 after_model 中设置
# 仅仅是个性化设置，在执行对应的中间件之后进行主状态的填充，不调用 LLM【核心】，避免上下文以及 token 的开销
EmotionType = Literal[
    "joy",       # 开心 / 大笑
    "love",      # 爱心 / 喜欢
    "praise",    # 点赞 / 夸奖
    "surprise",  # 惊讶
    "thinking",  # 思考 / 疑惑
    "sad",       # 伤心 / 道歉
    "angry",     # 生气 / 警告
    "sleepy",    # 困 / 懒
    "greet",     # 打招呼 / welcome
]


class AniPetState(AgentState):
    """AniPet 自定义 Agent 状态，继承 LangChain 官方 AgentState。

    AgentState 自带的核心字段（来自 langchain.agents）：
        messages: Annotated[list[AnyMessage], add_messages]
            - 对话消息列表，由 add_messages reducer 自动管理
        jump_to: NotRequired[JumpTo | None]
            - 中间件跳转目标（PrivateStateAttr，不暴露给输入/输出）
        structured_response: NotRequired[ResponseT]
            - 结构化输出响应（OmitFromInput，仅最终输出可见）

    本类扩展的宠物专属字段：
        pet_name: 宠物名称（如"小麦"、"小咪"）
        pet_mood: 宠物当前情绪（如 "happy"、"sleepy"）
        summary:  对话历史摘要（长对话的语义压缩）
        emotion:  情感标签（EmotionMiddleware 解析 AI 回复后设置），前端据此选贴纸

    四层架构新增字段：
        pending_approval: 是否正在等待用户审批（ToolGuardMiddleware 设置）
        approval_id: 当前审批请求的关联 ID
        approval_tool: 等待审批的工具调用详情
        _active_tools: 当前轮次 RAG 筛选后的活跃工具对象列表
            （ToolRetrievalMiddleware.abefore_model 设置，
             awrap_model_call 读取并替换 request.tools —— 实际生效点）
        _approval_response: 用户审批响应（"approved" / "rejected"，前端写入）

    死循环治理三道防线字段（LoopDefenseMiddleware 使用）：
        _step_count: 当前 Agent 步数计数（每次 LLM 推理 +1）
        _stuck_level: 卡死等级 0=正常 1=哈希重复 2=语义循环 3=错误螺旋 4=熔断
        _defense_intervention: 当前干预类型（用于前端展示）

    工具调用追踪字段（AgentTraceMiddleware 使用）：
        _trace_records: 每轮 trace 记录列表，每项为 dict（turn / timestamp / model / tool_calls / budget_remaining）
            用于日志和前端面板展示，最多保留 50 条
        _trace_token_budget_remaining: 会话级剩余 token 预算（默认 100k），
            before_model 中检查，after_model 中扣除
        _trace_turn_number: 当前轮次编号（从 1 开始，每次 before_model 递增）
    """
    pet_name: NotRequired[str]
    pet_mood: NotRequired[str]
    summary: NotRequired[str]
    # Agent 情感 → 前端贴纸
    emotion: NotRequired[EmotionType]
    # 人机交互审批
    pending_approval: NotRequired[bool]
    approval_id: NotRequired[str]
    approval_tool: NotRequired[dict[str, Any]]
    _approval_response: NotRequired[str | None]
    _active_tools: NotRequired[list[Any]]
    # 死循环治理
    _step_count: NotRequired[int]
    _stuck_level: NotRequired[int]
    _defense_intervention: NotRequired[str]
    # 工具调用追踪
    _trace_records: NotRequired[list[Any]]
    _trace_token_budget_remaining: NotRequired[int]
    _trace_turn_number: NotRequired[int]
