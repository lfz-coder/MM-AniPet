"""RAG 文档摄入流水线节点 —— 文档处理为向量化知识片段的七个阶段。

流水线阶段（由 graphs/rag_ingest_graph.py 编排）：
    parse_doc:      文档解析 —— 原始文件 → LangChain Document 列表
    preprocess_doc: 预处理去噪 —— 九步清洗管道去除噪声内容
    chunk_doc:      语义分块 —— 递归切分 + 策略自适应
    overlap_chunk:  语义重叠 —— 语义边界处注入 10-20% 重叠窗口
    enrich_chunk:   元数据增强 —— 五维元数据注入
    validate_chunk: 后置校验 —— 六维质量过滤 + 质量评分
    embed_chunk:    向量嵌入 —— 调用嵌入模型将文本转换为稠密向量
    store_chunk:    双写存储 —— Redis + PostgreSQL 持久化
"""

from src.agent.node.rag_ingest.parse_doc import parse_doc_node
from src.agent.node.rag_ingest.preprocess_doc import preprocess_doc_node
from src.agent.node.rag_ingest.chunk_doc import chunk_doc_node
from src.agent.node.rag_ingest.overlap_chunk import overlap_chunk_node
from src.agent.node.rag_ingest.enrich_chunk import enrich_chunk_node
from src.agent.node.rag_ingest.validate_chunk import validate_chunk_node
from src.agent.node.rag_ingest.embed_chunk import embed_chunk_node
from src.agent.node.rag_ingest.store_chunk import store_chunk_node

__all__ = [
    "parse_doc_node",
    "preprocess_doc_node",
    "chunk_doc_node",
    "overlap_chunk_node",
    "enrich_chunk_node",
    "validate_chunk_node",
    "embed_chunk_node",
    "store_chunk_node",
]
