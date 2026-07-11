"""文档摄入子图 —— 解析→预处理→分块→丰富→嵌入→存储 流水线。

RAG 知识库的文档摄入流水线，将用户通过 /import 命令提交的文档
处理为可检索的向量化知识片段。

流水线阶段：
1. parse（文档解析）：将原始文件解析为 LangChain Document 列表
2. preprocess（预处理去噪）：九步清洗管道去除噪声内容
3. chunk（语义分块）：递归切分 + 策略自适应 → 无重叠语义块
4. overlap（语义重叠）：语义边界处注入 10-20% 重叠窗口，防止跨块断裂
5. enrich（元数据增强）：五维元数据注入（结构/位置/相邻/关键词/文档上下文）
6. validate（后置校验）：六维质量过滤（空/短/噪声/断裂/重复/超长）→ 质量评分
7. embed（向量嵌入）：使用嵌入模型将片段转换为稠密向量
8. store（向量存储）：PG pgvector 持久化 + Redis HNSW 热缓存双写

冷热分层存储设计：
- PostgreSQL pgvector：持久化稠密向量副本，作为数据安全层
  Redis 宕机/重启/淘汰后向量不丢失，无需全量重建
- Redis HNSW：热缓存热点 chunk 向量，提供毫秒级语义检索
  失效后后台异步从 PG 重建，不阻塞用户检索

图结构（线性流水线）：
    START → parse → preprocess → chunk → overlap → enrich → validate → embed → store → END

设计理念：
- 方案 C 混合架构：自定义解析器（双引擎 PDF + OCR + 表格）产出 LangChain Document
- 管道式架构：每阶段职责单一，可独立开关和替换
- 语义分块：不是固定长度切分，而是在段落/章节边界处分割
- 元数据丰富：为每个片段保留来源信息，支持引用和溯源
- 冷热分层存储：PG 持久化向量副本 + Redis 热缓存，兼顾数据安全与检索速度

触发方式：
- 用户输入以 /import <文件路径> 开头时，主图的 intent_router 将请求
  路由到此子图
- 支持的文件格式取决于 parse_doc_node 的实现
"""

from langgraph.constants import START, END
from langgraph.graph import StateGraph

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.node.rag_ingest.parse_doc import parse_doc_node
from src.agent.node.rag_ingest.preprocess_doc import preprocess_doc_node
from src.agent.node.rag_ingest.chunk_doc import chunk_doc_node
from src.agent.node.rag_ingest.overlap_chunk import overlap_chunk_node
from src.agent.node.rag_ingest.enrich_chunk import enrich_chunk_node
from src.agent.node.rag_ingest.validate_chunk import validate_chunk_node
from src.agent.node.rag_ingest.embed_chunk import embed_chunk_node
from src.agent.node.rag_ingest.store_chunk import store_chunk_node

# 构建文档摄入子图
ingest_builder = StateGraph(RAGIngestState, context_schema=ContextSchema)

# 注册八个流水线节点
ingest_builder.add_node("parse", parse_doc_node)            # 文档解析
ingest_builder.add_node("preprocess", preprocess_doc_node)  # 预处理去噪
ingest_builder.add_node("chunk", chunk_doc_node)            # 语义分块
ingest_builder.add_node("overlap", overlap_chunk_node)      # 语义重叠（10-20%）
ingest_builder.add_node("enrich", enrich_chunk_node)        # 元数据增强
ingest_builder.add_node("validate", validate_chunk_node)    # 后置校验（6 维过滤）
ingest_builder.add_node("embed", embed_chunk_node)          # 向量嵌入
ingest_builder.add_node("store", store_chunk_node)          # 双写存储

# 线性流水线
ingest_builder.add_edge(START, "parse")
ingest_builder.add_edge("parse", "preprocess")
ingest_builder.add_edge("preprocess", "chunk")
ingest_builder.add_edge("chunk", "overlap")
ingest_builder.add_edge("overlap", "enrich")
ingest_builder.add_edge("enrich", "validate")
ingest_builder.add_edge("validate", "embed")
ingest_builder.add_edge("embed", "store")
ingest_builder.add_edge("store", END)

# 编译子图
rag_ingest_graph = ingest_builder.compile()
