"""共享任务节点 —— 被多个执行模式共用的节点。

节点列表：
    finalize: 收尾节点 —— 产出最终答案，持久化任务记录到 LangGraph Store
              （被 modes/chain、orchestrator、supervisor、reflect 四个执行模式共用）
"""

from src.agent.node.task.finalize import finalize_node

__all__ = ["finalize_node"]
