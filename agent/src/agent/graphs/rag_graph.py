"""RAG 查询子图 —— 完整的检索增强生成流水线，含 HyDE 和重排序。

RAG (Retrieval-Augmented Generation) 查询流水线包含六个处理阶段：

流水线阶段：
1. rewrite_query（查询重写）：消解指代、扩展查询词，提升检索命中率
2. hyde（假设文档生成）：生成假设性答案用于增强稠密检索
3. retrieve（混合检索）：HyDE 稠密检索 + 原始查询稀疏检索的融合
4. rerank（重排序）：使用 Cross-Encoder BGE-Reranker-v2-m3 精确打分
5. compress（压缩去重）：去重、截断至 token 预算、添加来源标记
6. generate（生成回答）：基于检索结果以猫耳人设生成带引用的回答

图结构（线性流水线）：
    START → rewrite_query → hyde → retrieve → rerank → compress → generate → END

设计理念：
- 线性流水线：每个阶段的输出是下一阶段的输入，数据单向流动
- HyDE 策略：用 LLM 生成假设答案作为检索查询，提升语义匹配度
- 混合检索：结合稠密向量（语义）和稀疏检索（关键词）互补
- 重排序优化：检索结果经 Cross-Encoder 重新打分，提升 Top-K 精度
- 压缩截断：在送入 LLM 前压缩上下文，控制 token 消耗

知识库来源：
- 用户通过 /import 命令摄入的文档（PDF、Markdown、文本文件等）
- 文档向量存储在 Redis 中，元数据存储在 PostgreSQL 中，支持持久化查询
- 采用 Redis HNSW 索引实现毫秒级语义检索，PostgreSQL tsquery 实现关键词检索
"""

from langgraph.constants import START, END
from langgraph.graph import StateGraph

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGState
from src.agent.node.rag_query.rewrite_query import rewrite_query_node
from src.agent.node.rag_query.hyde import hyde_node
from src.agent.node.rag_query.retrieve import retrieve_node
from src.agent.node.rag_query.rerank import rerank_node
from src.agent.node.rag_query.compress import compress_node
from src.agent.node.rag_query.generate_rag import generate_rag_node

# 构建 RAG 查询子图
rag_builder = StateGraph(RAGState, context_schema=ContextSchema)

# 注册六个流水线节点
rag_builder.add_node("rewrite_query", rewrite_query_node)  # 查询重写：消解指代、扩展查询
rag_builder.add_node("hyde", hyde_node)                    # HyDE：生成假设文档增强检索
rag_builder.add_node("retrieve", retrieve_node)            # 混合检索：稠密+稀疏融合
rag_builder.add_node("rerank", rerank_node)                # 重排序：Cross-Encoder 精确打分
rag_builder.add_node("compress", compress_node)            # 压缩：去重截断、添加来源标记
rag_builder.add_node("generate", generate_rag_node)        # 生成：基于检索结果的宠物回答

# 线性流水线：每个阶段依次连接，数据单向流动
rag_builder.add_edge(START, "rewrite_query")
rag_builder.add_edge("rewrite_query", "hyde")
rag_builder.add_edge("hyde", "retrieve")
rag_builder.add_edge("retrieve", "rerank")
rag_builder.add_edge("rerank", "compress")
rag_builder.add_edge("compress", "generate")
rag_builder.add_edge("generate", END)

# 编译子图
rag_graph = rag_builder.compile()
