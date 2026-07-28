"""Reflection 模式子图 —— 执行→反思→审查→修正循环（最多 2 次迭代）。

Reflection（反思）模式的设计理念：
- 在初始执行完成后，由 LLM 对结果进行自我审查
- 从正确性、安全性、完整性、风格一致性四个维度评估
- 如有问题，根据审查反馈重新生成修正结果
- 最多迭代 2 次，防止无限修正循环

适用场景：
- 代码生成任务（需要审查代码质量）
- 文档撰写任务（需要检查内容完整性）
- 配置生成任务（需要验证安全性）
- 任何对输出质量有较高要求的任务

图结构：
    START → reflect（自我审查）→ 条件路由 →
        refine（修正结果）→ finalize → END
        finalize（审查通过）→ END

与 ReAct 模式的关系：
- ReAct 负责工具调用执行循环
- Reflection 在 ReAct 产生初步结果后进行质量把关
- 两者通过 task_graph 的模式路由串联
"""

from typing import Any, Literal

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from langgraph.config import get_stream_writer

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state.task import TaskState
from src.agent.node.task.finalize import finalize_node

# 最大反思迭代次数：限制修正循环，避免 LLM 反复修改无法收敛
MAX_REFLECTION_ITERATIONS = 2


async def reflect_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """自我审查节点：从五个维度审查初步执行结果的质量。

    审查维度：
    1. 正确性：逻辑是否有误、边界条件是否处理
    2. 安全性：是否有注入风险、路径遍历、权限问题
    3. 完整性：是否遗漏需求、错误处理是否覆盖
    4. 风格一致性：是否符合项目代码风格
    5. 用户满足度：结果是否真正解决了用户的原始问题（四层架构 Layer 4 状态反思）

    Args:
        state: 任务状态，关键字段：
            - final_answer: str，初步的执行结果
            - steps: list[dict]，执行步骤历史
            - task: str，原始任务描述
            - reflection_iteration: int，当前反思迭代次数
        runtime: LangGraph 运行时，包含上下文配置

    Returns:
        dict，包含：
            - reflection_notes: str，审查意见（或 "PASS" 表示通过）
            - reflection_iteration: int，递增后的迭代次数
            - done: bool，审查是否通过（含 "PASS" 即为通过）
    """
    final_answer = state.get("final_answer", "")
    steps = state.get("steps", [])
    task = state.get("task", "")
    iteration = state.get("reflection_iteration", 0)

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "reflect_node", "stage": "reviewing", "iteration": iteration})
    except Exception:
        pass

    # 构造审查提示词，包含任务、执行步骤和结果
    # 第五维度（用户满足度）对应四层架构 Layer 4 的状态反思机制
    reflection_prompt = f"""你是一个代码审查专家。审查以下任务执行结果：

任务：{task}

执行步骤：
{steps}

结果：
{final_answer}

从以下维度审查（含四层架构 Layer 4 状态反思）：
1. 正确性：逻辑是否有误、边界条件是否处理
2. 安全性：是否有注入风险、路径遍历、权限问题
3. 完整性：是否遗漏需求、错误处理是否覆盖
4. 风格一致性：是否符合项目代码风格
5. 用户满足度：结果是否真正解决了用户的原始问题？如果只是部分解决，还需要做什么？

请简洁指出发现的问题。如果没有问题，回复"PASS"。"""

    try:
        # 调用 LLM 进行审查
        response = await model.ainvoke([
            SystemMessage(content="你是严格的代码审查专家，中文回复。"),
            HumanMessage(content=reflection_prompt),
        ])
        notes = (response.content or "PASS").strip()
    except Exception as e:
        notes = f"Reflection error: {e}"

    # 判断审查是否通过（包含 "PASS" 即为通过，不区分大小写）
    passed = "PASS" in notes.upper()

    return {
        "reflection_notes": notes,
        "reflection_iteration": iteration + 1,
        "done": passed,  # 审查通过则标记任务完成
    }


async def refine_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """修正节点：根据反思审查的反馈重新生成结果。

    将原始任务、当前结果和审查反馈一并提交给 LLM，
    要求其根据反馈修正结果并输出修正后的完整内容。

    Args:
        state: 任务状态，关键字段：
            - reflection_notes: str，审查反馈意见
            - task: str，原始任务描述
            - final_answer: str，当前（需修正的）结果
        runtime: LangGraph 运行时

    Returns:
        dict，包含修正后的 final_answer 和 done=True
    """
    reflection_notes = state.get("reflection_notes", "")
    task = state.get("task", "")
    final_answer = state.get("final_answer", "")

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "refine_node", "stage": "refining"})
    except Exception:
        pass

    # 构造修正提示词：原始任务 + 当前结果 + 审查反馈
    refine_prompt = f"""请修正以下任务结果：

原始任务：{task}

当前结果：
{final_answer}

审查反馈：
{reflection_notes}

请根据反馈修正结果。直接返回修正后的完整结果。"""

    try:
        response = await model.ainvoke([
            SystemMessage(content="你是代码修复专家，中文回复，直接输出修正后的结果。"),
            HumanMessage(content=refine_prompt),
        ])
        refined = (response.content or final_answer).strip()
    except Exception:
        # LLM 调用失败时保留原结果
        refined = final_answer

    return {"final_answer": refined, "done": True}


def reflect_router(state: TaskState) -> Literal["refine", "finalize"]:
    """反思节点后的条件路由：决定是否需要修正。

    路由逻辑：
    - 审查已通过（done=True）→ 直接终止（finalize）
    - 达到最大迭代次数 → 强制终止（finalize）
    - 审查未通过且未达上限 → 进入修正节点（refine）

    Args:
        state: 包含 done 和 reflection_iteration 的任务状态

    Returns:
        "refine" 或 "finalize" 的路由目标
    """
    if state.get("done") or state.get("reflection_iteration", 0) >= MAX_REFLECTION_ITERATIONS:
        return "finalize"
    return "refine"


# 构建 Reflection 模式子图
reflect_builder = StateGraph(TaskState, context_schema=ContextSchema)

# 注册三个节点
reflect_builder.add_node("reflect", reflect_node)    # 自我审查节点
reflect_builder.add_node("refine", refine_node)      # 结果修正节点
reflect_builder.add_node("finalize", finalize_node)  # 终止输出节点

# 图结构：START → reflect → 条件路由 → refine → finalize → END
#                       └→ finalize（审查通过时跳过 refine）
reflect_builder.add_edge(START, "reflect")
reflect_builder.add_conditional_edges(
    "reflect", reflect_router,
    {"refine": "refine", "finalize": "finalize"},
)
reflect_builder.add_edge("refine", "finalize")
reflect_builder.add_edge("finalize", END)

# 编译子图
reflect_graph = reflect_builder.compile()
