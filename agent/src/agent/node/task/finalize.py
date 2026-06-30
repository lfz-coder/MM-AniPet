"""收尾节点（Finalize Node）。

位于 Agent 任务流水线的终点阶段 —— 当任务完成（LLM 产出 final_answer）或
达到最大执行轮次限制时路由至此。本节点负责：
  1. 整合最终答案文本（包括正常产出和错误/轮次耗尽信息）。
  2. 将完整任务记录（任务描述、执行步骤、最终结果）持久化到 LangGraph Store。
  3. 标记任务流水线结束（done = True），供条件边判断退出。

持久化的任务记录可用于：
  - 用户查看历史任务执行详情
  - reflect 模式的自检参考
  - 后续会话的上下文回溯
"""

from typing import Any

from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore

from src.agent.common.context import ContextSchema
from src.agent.state.task import TaskState


async def finalize_node(
    state: TaskState,
    runtime: Runtime[ContextSchema],
    *,
    store: BaseStore,
) -> dict[str, Any]:
    """产出最终答案，持久化任务记录，结束任务流水线。

    处理以下三种完成场景：
    1. 正常完成：LLM 产出 final_answer，直接作为最终答案返回。
    2. 异常完成：state 中存在 error 字段，返回错误信息。
    3. 轮次耗尽：达到最大执行轮次但无最终答案，返回兜底提示。

    参数：
        state: 当前任务状态（TaskState），包含任务描述、执行步骤、
              最终答案（或错误信息）和执行轮次。
        runtime: LangGraph 运行时上下文，包含用户 ID 等用户配置。
        store: LangGraph 持久化存储（BaseStore），用于写入任务历史记录。

    返回值：
        dict[str, Any]，包含以下键：
        - done (bool)：始终为 True，标记任务流水线结束。
        - final_answer (str)：最终的答案文本。
    """
    ctx = runtime.context
    user_id = ctx.get("user_id", "default") if ctx else "default"
    task_id = state.get("task_id", "unknown")

    # 构建最终结果文本
    # 优先级：错误信息 > LLM 生成的 final_answer > 轮次耗尽兜底提示
    if state.get("error"):
        result_text = state["error"]
    else:
        # 若无 final_answer，使用兜底提示 —— 告知用户任务可能未完全完成
        result_text = state.get("final_answer") or "达到最大轮次限制，任务可能未完全完成喵~"

    # 将完整任务记录持久化到 LangGraph Store
    # 命名空间：(user_id, "tasks")，键为 task_id，支持按用户隔离和按任务 ID 查询
    namespace = (user_id, "tasks")
    record = {
        "task": state.get("task", ""),       # 原始任务描述
        "task_id": task_id,                   # 任务唯一标识符
        "result": result_text,                # 最终执行结果
        "steps": state.get("steps", []),      # 完整执行步骤历史
        "turn": state.get("turn", 0),         # 总执行轮次
    }
    store.put(namespace, key=task_id, value=record)

    # 标记流水线结束，条件边检测到 done=True 后退出循环
    return {"done": True, "final_answer": result_text}
