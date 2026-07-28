"""Chain 模式子图 —— 线性步骤执行，用于固定工作流任务。

Chain 模式的设计理念：
- 任务由预定义的 Skill（技能）提供完整的工具调用序列
- 不需要 LLM 反复思考决策，所有步骤在执行前已经确定
- 按照步骤顺序依次执行所有工具调用
- 所有工具执行完成后一次性标记任务为完成

适用场景：
- 重复性的批处理任务（如文件清理、批量重命名）
- 流程固定的运维操作（如环境检查、日志采集）
- 不需要中间决策的线性任务

图结构（线性流水线）：
    START → chain_execute（顺序执行所有工具） → finalize → END

与 ReAct 模式的区别：
- ReAct 每轮只执行一个工具调用后回到 think 重新决策
- Chain 在一个节点中顺序执行所有工具调用后直接结束
"""

from typing import Any

from langgraph.constants import START, END
from langgraph.graph import StateGraph
from langgraph.config import get_stream_writer

from src.agent.common.context import ContextSchema
from src.agent.state.task import TaskState
from src.agent.node.task.finalize import finalize_node
from src.agent.tools.registry import execute_tool


async def chain_execute_all(state: TaskState) -> dict[str, Any]:
    """顺序执行 think 步骤生成的所有工具调用。

    在 Chain 模式下，Skill（技能）定义了完整的工具调用序列。
    此节点按顺序执行所有工具，收集结果，并标记任务完成。

    设计要点：
    - 顺序执行而非并行：保证步骤间的依赖关系（后一步可能依赖前一步的输出）
    - 单步失败不中断：每个工具调用独立 try/except，确保一个工具的失败不影响后续执行
    - 结果截断：每个工具结果最多保留 1000 字符，防止超长输出撑爆上下文

    Args:
        state: 任务状态，关键字段：
            - tool_uses: list[dict]，待执行的工具调用列表，每个包含 name/id/input
            - steps: list[dict]，已执行步骤的历史记录
            - messages: list[dict]，对话消息历史
            - turn: int，当前轮次

    Returns:
        dict，包含更新后的 steps、tool_uses（清空）、messages（追加工具结果）、turn、done
    """
    new_steps: list[dict] = []        # 本轮新增的执行步骤记录
    result_messages: list[dict] = []  # 本轮生成的工具结果消息

    tool_uses = state.get("tool_uses", [])
    total = len(tool_uses)

    for idx, tc in enumerate(tool_uses):
        tool_name = tc["name"]
        tool_input = tc.get("input", {})

        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "chain_execute", "stage": "executing", "tool_name": tool_name, "step": idx + 1, "total": total})
        except Exception:
            pass

        try:
            # 通过工具注册中心的 execute_tool 统一执行
            result = await execute_tool(tool_name, tool_input)
        except Exception as e:
            result = f"工具执行出错: {e}"

        # 记录执行步骤（截断结果至 1000 字符防止上下文溢出）
        new_steps.append({
            "tool": tool_name,
            "params": tool_input,
            "result": str(result)[:1000],
        })

        # 构造工具结果消息，符合 LLM 对话格式
        result_messages.append({
            "role": "user",
            "content": [{
                "type": "tool_result",
                "tool_use_id": tc["id"],
                "content": str(result),
            }],
        })

    # 返回状态更新：追加步骤、清空工具列表、追加消息、递增轮次、标记完成
    return {
        "steps": state.get("steps", []) + new_steps,
        "tool_uses": [],
        "messages": result_messages,
        "turn": state.get("turn", 0) + 1,
        "done": True,  # Chain 模式：执行完所有工具即完成任务
    }


# 构建 Chain 模式子图
chain_builder = StateGraph(TaskState, context_schema=ContextSchema)

# 注册节点：chain_execute（批量执行工具）、finalize（整理输出）
chain_builder.add_node("chain_execute", chain_execute_all)
chain_builder.add_node("finalize", finalize_node)

# 线性图结构：START → chain_execute → finalize → END
chain_builder.add_edge(START, "chain_execute")
chain_builder.add_edge("chain_execute", "finalize")
chain_builder.add_edge("finalize", END)

# 编译子图
chain_graph = chain_builder.compile()
