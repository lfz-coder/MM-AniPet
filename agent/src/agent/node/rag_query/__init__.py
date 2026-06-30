"""RAG 查询流水线节点 —— 检索增强生成的六个处理阶段。

流水线阶段（由 graphs/rag_graph.py 编排）：
    rewrite_query:  查询重写 —— 消解指代、扩展查询词
    hyde:           HyDE 假设文档生成 —— LLM 生成假设答案用于增强检索
    retrieve:       混合检索 —— HyDE 稠密 + 原始查询稀疏双路召回
    rerank:         重排序 —— Cross-Encoder 精确打分，top-15 → top-8
    compress:       压缩去重 —— 截断至 token 预算、添加来源标记
    generate_rag:   生成回答 —— 基于检索结果以猫耳人设生成带引用回答
"""

from src.agent.node.rag_query.rewrite_query import rewrite_query_node
from src.agent.node.rag_query.hyde import hyde_node
from src.agent.node.rag_query.retrieve import retrieve_node
from src.agent.node.rag_query.rerank import rerank_node
from src.agent.node.rag_query.compress import compress_node
from src.agent.node.rag_query.generate_rag import generate_rag_node

__all__ = [
    "rewrite_query_node",
    "hyde_node",
    "retrieve_node",
    "rerank_node",
    "compress_node",
    "generate_rag_node",
]
