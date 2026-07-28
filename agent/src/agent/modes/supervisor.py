"""Supervisor 模式子图 —— 主管分配专家→并行执行→综合结果。

Supervisor（主管）模式的设计理念：
- 模拟技术团队中主管分配任务给专家的工作方式
- LLM 作为"主管"分析任务，选择合适的专家角色
- 每个专家有明确的角色定义（system prompt）和可用工具集
- 专家结果由主管汇总综合为最终答案

预定义专家角色：
- coder:   编程专家 —— 代码编写、修改、Shell 执行
- analyst: 数据分析专家 —— 日志分析、信息检索、文件搜索
- tester:  测试专家 —— 测试执行、质量验证
- ops:     运维专家 —— 系统操作、环境管理、应用启动

适用场景：
- 需要跨领域协作的复杂任务
- 需要不同视角分析的决策任务
- 涉及多种技术栈的综合项目

图结构（线性流水线）：
    START → supervisor_plan（分析任务分配专家）→ supervisor_synthesize（综合结果）→ finalize → END

注意：
- 当前版本主管分配专家后，专家的实际工作在 task_graph 的 ReAct 循环中完成
- 最多分配 1-2 个专家，遵循"按需分配"原则
- 与 Orchestrator 的区别：Supervisor 侧重角色分配，Orchestrator 侧重任务拆解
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

# 专家定义：每个专家的系统提示词和可用工具集
EXPERT_DEFINITIONS = {
    "coder": {
        "prompt": "你是编程专家，负责代码编写和修改。",
        "tools": ["write_file", "run_shell", "read_file"],
    },
    "analyst": {
        "prompt": "你是数据分析专家，负责日志分析、信息检索。",
        "tools": ["read_file", "search_files", "web_search"],
    },
    "tester": {
        "prompt": "你是测试专家，负责测试执行和质量验证。",
        "tools": ["run_shell", "read_file"],
    },
    "ops": {
        "prompt": "你是运维专家，负责系统操作和环境管理。",
        "tools": ["open_application", "run_shell", "get_system_info"],
    },
}


async def supervisor_plan_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """主管规划节点：分析任务并分配最合适的专家。

    使用 LLM 作为"技术主管"，阅读任务描述和可用专家列表，
    决定应该派遣哪些专家来完成任务。

    设计要点：
    - 输出 JSON 格式，包含 assigned_experts 列表和分配说明
    - 用正则提取 JSON（容忍 LLM 输出中的额外文本）
    - JSON 解析失败时默认分配 coder（兜底策略）

    Args:
        state: 任务状态，关键字段 task: str（原始任务描述）
        runtime: LangGraph 运行时

    Returns:
        dict，包含 sub_tasks: list[str]（分配的专家名称列表）
    """
    task = state.get("task", "")

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "supervisor_plan", "stage": "analyzing", "task": task[:100]})
    except Exception:
        pass

    # 构建可用专家列表描述
    expert_list = "\n".join(
        f"- {name}: {info['prompt']}" for name, info in EXPERT_DEFINITIONS.items()
    )

    # 构造主管分配提示词
    plan_prompt = f"""你是一个技术主管。分析以下任务并分配给合适的专家。

任务：{task}

可用的专家：
{expert_list}

请输出JSON：
{{"assigned_experts": ["coder", "tester"], "plan": "分配说明"}}

规则：只分配真正需要的专家，通常1-2个就够了。"""

    try:
        response = await model.ainvoke([
            SystemMessage(content="你是技术主管，输出JSON。"),
            HumanMessage(content=plan_prompt),
        ])
        content = response.content or "{}"
        # 用正则从 LLM 输出中提取 JSON 对象
        match = re.search(r"\{.*\}", content, re.DOTALL)
        plan = json.loads(match.group(0)) if match else {}
    except Exception:
        # JSON 解析失败时的兜底分配
        plan = {"assigned_experts": ["coder"], "plan": "默认分配"}

    # 将分配的专家列表存入 sub_tasks 字段（复用状态结构）
    experts = plan.get("assigned_experts", ["coder"])
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "supervisor_plan", "stage": "assigning", "experts": experts})
    except Exception:
        pass
    return {"sub_tasks": experts}


async def supervisor_synthesize_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """主管综合节点：汇总所有专家的执行结果，生成最终答案。

    将执行步骤记录中的每个工具调用结果提取摘要，
    按列表格式组织为结构化的完成报告。

    设计要点：
    - 使用步骤列表而非 LLM 生成总结（直接、可靠、无额外 API 调用）
    - 每个工具结果截断至 200 字符（摘要而非完整输出）
    - 以任务名开头，增强可读性

    Args:
        state: 任务状态，关键字段：
            - steps: list[dict]，执行步骤记录
            - task: str，原始任务描述
        runtime: LangGraph 运行时

    Returns:
        dict，包含 final_answer: str（汇总报告）和 done: True
    """
    steps = state.get("steps", [])
    task = state.get("task", "")

    # 构建结构化汇总报告
    summary_parts: list[str] = [f"任务「{task}」执行完成。"]
    for step in steps:
        tool = step.get("tool", "unknown")
        result_preview = str(step.get("result", ""))[:200]
        summary_parts.append(f"- [{tool}]: {result_preview}")

    answer = "\n".join(summary_parts)
    return {"final_answer": answer, "done": True}


# 构建 Supervisor 模式子图
supervisor_builder = StateGraph(TaskState, context_schema=ContextSchema)

# 注册三个节点
supervisor_builder.add_node("supervisor_plan", supervisor_plan_node)                  # 主管规划：专家分配
supervisor_builder.add_node("supervisor_synthesize", supervisor_synthesize_node)      # 结果综合：汇总报告
supervisor_builder.add_node("finalize", finalize_node)                                # 终止节点：格式化输出

# 线性图结构：START → supervisor_plan → supervisor_synthesize → finalize → END
supervisor_builder.add_edge(START, "supervisor_plan")
supervisor_builder.add_edge("supervisor_plan", "supervisor_synthesize")
supervisor_builder.add_edge("supervisor_synthesize", "finalize")
supervisor_builder.add_edge("finalize", END)

# 编译子图
supervisor_graph = supervisor_builder.compile()
