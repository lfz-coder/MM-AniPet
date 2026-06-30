"""智能体图定义子包 —— 所有 LangGraph 图的入口。

本包包含 AniPet 的三张核心图定义：

图分类：
    - agent_graph.py:      统一 Agent 图（create_agent 主入口，含四层中间件架构）
    - rag_graph.py:        RAG 查询子图（rewrite → hyde → retrieve → rerank → compress → generate）
    - rag_ingest_graph.py: RAG 文档摄入子图（parse → preprocess → chunk → overlap → enrich → validate → embed → store）

使用方式：
    from src.agent.graphs.agent_graph import agent_graph
    from src.agent.graphs.rag_graph import rag_graph
    from src.agent.graphs.rag_ingest_graph import rag_ingest_graph
"""

from src.agent.graphs.agent_graph import agent_graph
from src.agent.graphs.rag_graph import rag_graph
from src.agent.graphs.rag_ingest_graph import rag_ingest_graph

__all__ = ["agent_graph", "rag_graph", "rag_ingest_graph"]
