"""RAG 查询子图 —— 完整的检索增强生成流水线，含动态 HyDE 和重排序。

RAG (Retrieval-Augmented Generation) 查询流水线包含六个处理阶段：

流水线阶段：
1. rewrite_query（查询分析）：分类 + 拆解 + 关键词提取，指导检索策略
2. hyde（假设文档生成，动态按需触发）：仅短查询/关键词触发，长问句跳过
3. retrieve（混合检索）：稠密向量（Redis HNSW / PG pgvector）+ 稀疏关键词
   （PG tsquery）两路粗召回 → RRF 融合取 Top-K
4. rerank（重排序）：使用 Cross-Encoder BGE-Reranker-v2-m3 精确打分
5. compress（压缩去重）：语义去重、分数感知截断、添加来源标记
6. generate（生成回答）：基于检索结果以清雅人设生成带引用的回答

图结构（线性流水线）：
    START → rewrite_query → hyde → retrieve → rerank → compress → generate → END

设计理念：
- 线性流水线：每个阶段的输出是下一阶段的输入，数据单向流动
- 动态 HyDE：仅短查询/关键词触发 LLM 生成假设文档，长完整问句和纯编码跳过，
  大幅减少 LLM 调用，平衡效果与成本
- 混合检索：稠密支路（HyDE 文本向量 → Redis HNSW / PG pgvector）
  + 稀疏支路（原始 query → PG tsquery）→ RRF 融合 → Top-K
- 重排序优化：检索结果经 Cross-Encoder 重新打分，提升 Top-K 精度
- 压缩截断：在送入 LLM 前压缩上下文，控制 token 消耗

知识库来源：
- 用户通过 /import 命令摄入的文档（PDF、Markdown、文本文件等）
- PG pgvector 持久化稠密向量副本（数据安全层），Redis HNSW 热缓存（加速层）
- PG tsquery 实现关键词倒排检索，RRF 融合两路结果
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
