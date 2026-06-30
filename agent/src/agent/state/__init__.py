"""Agent 状态管理模块。

本模块（state）是 Agent 系统的状态定义层，为 LangGraph 图的各个子图
提供类型安全的状态定义。状态类型基于 TypedDict 定义，与 LangGraph 的
状态管理机制（reducer、annotated state）无缝集成。

模块结构：
    - agent.py: 主 Agent 状态定义（AniPetState），供 agent_graph + middleware 共用
    - task.py: 任务执行子图的状态定义（TaskState, TaskUpdate）
    - rag.py: 知识库 RAG 子图的状态定义（RAGState, RAGIngestState）

当前导出的公共接口：
    - AniPetState: 主 Agent 状态（供 agent_graph + middleware 共用）
    - RAGState: 知识库查询状态
    - RAGIngestState: 文档摄入状态
"""

from src.agent.state.agent import AniPetState
from src.agent.state.rag import RAGState, RAGIngestState

__all__ = ["AniPetState", "RAGState", "RAGIngestState"]
