"""任务执行子图的状态定义模块。

本模块定义了 Agent 任务执行子图（task subgraph）中使用的状态类型。
任务子图负责编排 LLM 的工具调用流程，包括安全审查、用户审批、
技能脚本执行和多种执行模式（React、Chain、Reflect 等）。

设计理念：
  采用 TypedDict 定义状态，与 LangGraph 的类型系统兼容。
  TaskState 追踪从任务发起到完成的完整生命周期，TaskUpdate
  用于节点间的部分状态更新，避免全量传递。
"""

from typing import Annotated, TypedDict, Any

from langgraph.graph import MessagesState
from langgraph.graph.message import add_messages


class TaskState(MessagesState):
    """Agent 任务执行子图的完整状态。

    继承 MessagesState 以利用其内置的消息列表管理（含 add_messages reducer）。
    本类追踪工具使用、执行步骤、审批流程、技能脚本进度等全生命周期数据。

    Attributes:
        task: 用户输入的原始任务描述文本，未经任何改写。
        task_id: 任务的唯一标识符，用于日志追踪和审批关联。
        tool_uses: 本轮 LLM 输出的工具调用列表，每项为字典格式：
            {"id": 调用ID, "name": 工具名, "input": 参数, "_risk": 可选安全等级}。
        current_thought: LLM 在工具调用前输出的思考文本（thought），
            用于向用户展示 Agent 的推理过程。
        steps: 已完成的执行步骤历史，按时间顺序排列，每项为：
            {"tool": 工具名, "params": 参数, "result": 执行结果}。
        turn: 当前执行轮次计数器，从 0 开始递增，用于防止无限循环。
        final_answer: 任务完成时生成的最终回答摘要文本。
        pending_approval: 是否正在等待用户审批的标记位。
            当安全审查判定需要用户确认时为 True。
        approval_id: 当前审批请求的关联 ID，用于前后端匹配审批响应。
        approval_tool: 等待审批的工具调用详情字典，与 tool_uses 中的单项格式一致。
        error: 执行过程中的错误信息，无错误时为空字符串。
        done: 任务完成标志，True 表示任务执行正常结束或被终止。
        skill_name: 匹配到的技能脚本名称（如 "send_email"），
            未匹配到技能时为空字符串。
        skill_step_idx: 当前技能脚本中的步骤索引，从 0 开始。
            每个步骤可能包含多轮 AI 交互。
        skill_max_turns: 当前技能步骤允许的最大 AI 执行轮数，
            防止单步骤陷入无限请求。
        mode: 执行模式标识，支持以下值：
            "react" - ReAct 模式，交替进行思考与工具调用；
            "chain" - 链式执行，按顺序依次调用工具；
            "reflect" - 反思模式，每轮执行后进行自我审查；
            "orchestrator" - 编排器模式，分解任务为子任务并调度；
            "supervisor" - 监督模式，分解任务并由 LLM 监督执行。
        sub_tasks: 在 orchestrator/supervisor 模式下分解出的子任务列表。
            每项为包含任务描述和状态的字典。
        reflection_notes: 在 reflect 模式下，LLM 对上一轮执行结果的
            自我审查笔记，用于指导下一轮改进。
        reflection_iteration: 反思模式的迭代计数器（最大为 2），
            超过后强制结束当前步骤。
    """
    task: str
    task_id: str
    tool_uses: list[dict]           # [{"id", "name", "input", "_risk"?}, ...]
    current_thought: str            # 最新 LLM 思考文本
    steps: list[dict]               # [{"tool", "params", "result"}, ...]
    turn: int                       # 执行轮次计数器
    final_answer: str               # 任务完成摘要
    pending_approval: bool          # 是否等待用户审批
    approval_id: str                # 审批请求关联 ID
    approval_tool: dict             # 等待审批的工具调用详情
    error: str                      # 错误信息
    done: bool                      # 任务完成标志
    # 技能脚本支持
    skill_name: str                 # 匹配到的技能名称
    skill_step_idx: int             # 当前步骤索引
    skill_max_turns: int            # 当前步骤最大 AI 轮数
    # 执行模式支持
    mode: str                       # "react" | "chain" | "reflect" | "orchestrator" | "supervisor"
    sub_tasks: list[dict]           # orchestrator/supervisor 子任务列表
    reflection_notes: str           # reflect 模式自我审查笔记
    reflection_iteration: int       # reflect 模式迭代计数（最大 2）


class TaskUpdate(TypedDict, total=False):
    """任务子图节点的部分状态更新。

    TaskUpdate 用于 LangGraph 节点返回部分字段的增量更新。
    total=False 表示所有字段均为可选，节点只返回需要变更的字段，
    未返回的字段由 LangGraph 的状态管理保留原值。

    Attributes:
        messages: 要追加到 message 列表的新消息。
            继承自 MessagesState，由 add_messages reducer 自动合并。
        其余字段：与 TaskState 中对应字段含义一致。
    """
    task: str
    task_id: str
    tool_uses: list[dict]
    current_thought: str
    steps: list[dict]
    turn: int
    final_answer: str
    pending_approval: bool
    approval_id: str
    approval_tool: dict
    error: str
    done: bool
    skill_name: str
    skill_step_idx: int
    skill_max_turns: int
    # 执行模式支持
    mode: str
    sub_tasks: list[dict]
    reflection_notes: str
    reflection_iteration: int
    messages: list
