"""Orchestrator 模式子图 —— 规划→执行→综合 流水线。

Orchestrator（编排者）模式的设计理念：
- 面对复杂任务时，先由 LLM 将任务拆解为有序的子任务列表
- 每个子任务是可独立执行的最小工作单元
- 所有子任务按顺序执行后，由 LLM 汇总综合生成最终答案

适用场景：
- 多步骤的复杂操作（如"搭建开发环境"需安装多个工具）
- 需要顺序依赖的任务链（后一步依赖前一步的输出）
- 结构化的项目类任务

图结构（线性流水线）：
    START → plan（拆解子任务） → synthesize（综合结果） → finalize → END

注意：
- 当前版本 plan 生成子任务列表后，子任务的实际执行在 task_graph 的
  ReAct 循环中完成，Orchestrator 主要负责规划与综合两个阶段。
- plan 节点最多拆解 5 个子任务，防止过度细分。
- synthesize 节点汇总所有步骤结果，生成结构化的完成总结。
"""

import json
import re
from typing import Any

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from langgraph.config import get_stream_writer

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state.task import TaskState
from src.agent.node.task.finalize import finalize_node


async def plan_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """规划节点：将复杂任务拆解为有序的子任务列表。

    使用 LLM 分析任务，输出结构化的 JSON 子任务列表。
    每个子任务包含：唯一 ID、描述、所需工具、预期产出。

    设计要点：
    - 使用 JSON 结构化输出，便于程序解析
    - 用正则提取 JSON 数组（容错 LLM 输出中的额外文本）
    - JSON 解析失败时回退为单一子任务（兜底策略）

    Args:
        state: 任务状态，关键字段 task: str（原始任务描述）
        runtime: LangGraph 运行时

    Returns:
        dict，包含 sub_tasks: list[dict]，每个子任务包含：
            - id: str，子任务唯一标识
            - description: str，子任务描述
            - tools: list[str]，所需工具名称列表
            - expected_output: str，预期产出描述
    """
    task = state.get("task", "")

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "plan_node", "stage": "planning", "task": task[:100]})
    except Exception:
        pass

    # 构造规划提示词：要求 LLM 输出结构化的 JSON 子任务列表
    plan_prompt = f"""你是一个项目规划专家。将以下任务拆解为有序的子任务列表。

任务：{task}

输出JSON格式：
[
  {{"id": "1", "description": "子任务描述", "tools": ["tool_name"], "expected_output": "预期产出"}}
]

规则：
- 每个子任务应该是可独立执行的最小工作单元
- 按执行顺序排列
- 每个子任务列出需要用的工具名称
- 最多拆解5个子任务"""

    try:
        response = await model.ainvoke([
            SystemMessage(content="你是项目规划专家，输出JSON。"),
            HumanMessage(content=plan_prompt),
        ])
        content = response.content or "[]"
        # 用正则从 LLM 输出中提取 JSON 数组（容忍 markdown 代码块等额外文本）
        match = re.search(r"\[.*\]", content, re.DOTALL)
        sub_tasks = json.loads(match.group(0)) if match else []
    except Exception:
        # JSON 解析失败时的兜底：将整个任务作为一个子任务
        sub_tasks = [{"id": "1", "description": task, "tools": [], "expected_output": ""}]

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "plan_node", "stage": "plan_done", "subtask_count": len(sub_tasks)})
    except Exception:
        pass
    return {"sub_tasks": sub_tasks}


async def synthesize_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """综合节点：汇总所有子任务执行结果，生成最终任务完成总结。

    将规划阶段生成的子任务列表与执行阶段的步骤记录一并提交给 LLM，
    由 LLM 用简洁的语言总结任务完成情况。

    Args:
        state: 任务状态，关键字段：
            - sub_tasks: list[dict]，规划阶段生成的子任务列表
            - steps: list[dict]，执行阶段产生的步骤记录
            - task: str，原始任务描述
        runtime: LangGraph 运行时

    Returns:
        dict，包含 final_answer: str（综合总结）和 done: True
    """
    sub_tasks = state.get("sub_tasks", [])
    steps = state.get("steps", [])
    task = state.get("task", "")

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "synthesize_node", "stage": "synthesizing"})
    except Exception:
        pass

    # 构造综合提示词
    synthesize_prompt = f"""汇总以下子任务执行结果，生成任务完成总结。

原始任务：{task}

子任务及结果：
{json.dumps({"sub_tasks": sub_tasks, "steps": steps}, ensure_ascii=False, indent=2)}

请用简洁的语言总结完成情况。中文回复。"""

    try:
        response = await model.ainvoke([
            SystemMessage(content="你是项目管理专家，中文回复。"),
            HumanMessage(content=synthesize_prompt),
        ])
        answer = (response.content or "").strip()
    except Exception as e:
        # LLM 调用失败时的兜底总结
        answer = f"任务执行完成。共 {len(steps)} 个步骤。错误: {e}"

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "synthesize_node", "stage": "done"})
    except Exception:
        pass
    return {"final_answer": answer, "done": True}


# 构建 Orchestrator 模式子图
orchestrator_builder = StateGraph(TaskState, context_schema=ContextSchema)

# 注册三个节点
orchestrator_builder.add_node("plan", plan_node)              # 规划节点：任务拆解
orchestrator_builder.add_node("synthesize", synthesize_node)  # 综合节点：结果汇总
orchestrator_builder.add_node("finalize", finalize_node)      # 终止节点：格式化输出

# 线性图结构：START → plan → synthesize → finalize → END
orchestrator_builder.add_edge(START, "plan")
orchestrator_builder.add_edge("plan", "synthesize")
orchestrator_builder.add_edge("synthesize", "finalize")
orchestrator_builder.add_edge("finalize", END)

# 编译子图
orchestrator_graph = orchestrator_builder.compile()
