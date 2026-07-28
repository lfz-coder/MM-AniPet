"""RAG 查询子图 —— v2 增强版检索增强生成流水线。

RAG (Retrieval-Augmented Generation) 查询流水线包含六个处理阶段：

流水线阶段：
1. rewrite_query（查询分析）：分类 + 拆解 + 关键词提取，指导检索策略
2. hyde（假设文档生成，动态按需触发）：仅短查询/关键词触发，长问句跳过
3. retrieve（混合检索，v2 增强）：稠密向量 + 稀疏关键词 -> RRF 融合
   v2: 仅检索 is_active=TRUE 的文档版本 + 支持权限过滤
4. rerank（重排序）：Cross-Encoder 动态阈值精排
5. compress（压缩去重，v2 增强）：语义去重 + anchor 去重 + 分数感知截断
6. generate（生成回答）：结构化输出 + 查询类型感知 + 来源追踪

v2 新特性：
- is_active 过滤：查询仅召回活跃版本，已废弃版本自动排除
- anchor 去重：相同知识点的多个版本只保留最新版
- StreamWriter：关键节点推送实时进度给前端
- 权限过滤：支持按 access_level 过滤检索结果

图结构（线性流水线）：
    START -> rewrite_query -> hyde -> retrieve -> rerank -> compress -> generate -> END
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
rag_builder.add_node("retrieve", retrieve_node)            # 混合检索 v2：is_active 过滤
rag_builder.add_node("rerank", rerank_node)                # 重排序：Cross-Encoder 精确打分
rag_builder.add_node("compress", compress_node)            # 压缩 v2：语义去重 + anchor 去重
rag_builder.add_node("generate", generate_rag_node)        # 生成：结构化输出 + 来源追踪

# 线性流水线
rag_builder.add_edge(START, "rewrite_query")
rag_builder.add_edge("rewrite_query", "hyde")
rag_builder.add_edge("hyde", "retrieve")
rag_builder.add_edge("retrieve", "rerank")
rag_builder.add_edge("rerank", "compress")
rag_builder.add_edge("compress", "generate")
rag_builder.add_edge("generate", END)

# 编译子图
rag_graph = rag_builder.compile()
