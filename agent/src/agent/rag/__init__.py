"""
RAG（检索增强生成）知识库核心模块包。

本包实现了完整的 RAG 流水线，涵盖文档摄入、文本分块、向量化存储、
混合检索、重排序和上下文压缩等关键环节。各模块职责如下：

- parser  : 多格式文档解析器（PDF / Word / Markdown / TXT / 图片 / URL），
            输出 LangChain Document 列表
- preprocessor: 九步文档预处理去噪管道（Unicode 标准化 / 乱码检测 /
            页眉页脚移除 / 页码移除 / 空白规范化 / 模板移除 / 段落去重）
- chunker : 基于语义边界的智能文本分块器，支持重叠窗口，
            输入输出 LangChain Document
- store   : 双引擎存储层（Redis 向量库 + PostgreSQL tsquery 关键词索引）
- retriever: 混合检索引擎（稠密向量 + 稀疏 BM25），支持 HyDE 假设文档检索
            提供 @chain 装饰的 LangChain 原生检索器
- reranker: Cross-Encoder 重排序器（BGE-Reranker-v2-m3），提升检索精度
- compressor: 上下文压缩器（去重、截断、来源标注）
- ocr     : 多后端 OCR 模块（PaddleOCR / Tesseract），用于图片文字提取

设计理念：
    整个流水线采用"宽召回 + 精排序"策略：先用混合检索从知识库中召回
    20-40 个候选片段，再通过 Cross-Encoder 重排序精选 Top-K 个最相关
    片段，最后压缩去重后注入 LLM 上下文窗口。这种架构在召回率和精度
    之间取得了良好平衡，尤其适合中文知识库场景。

向量数据库：
    默认使用 Redis Stack 作为向量数据库（通过 langchain-redis 集成）。
    Redis 提供生产级可靠性、高性能内存检索和水平扩展能力。
    配置通过环境变量 REDIS_URL 和 REDIS_INDEX_NAME 管理。

LangChain 集成：
    本包提供多种 LangChain 原生检索器，可无缝嵌入 LCEL 管道：
    - 函数式：hybrid_retrieve() / hyde_hybrid_retrieve()
    - @chain 装饰器：dense_retriever / sparse_retriever / hybrid_retriever_chain
    - 面向对象：HybridRetriever / HyDERetriever

依赖说明：
    所有外部依赖（Redis、PyMuPDF、PaddleOCR 等）均采用懒加载策略，
    在函数调用时才导入，确保 RAG 依赖未安装时不影响其他模块正常运行。
"""

# 从子模块导入核心接口，方便外部调用
from src.agent.rag.parser import parse_file, parse_url                       # 文档解析
from src.agent.rag.preprocessor import preprocess_pages, preprocess_text,\
    estimate_preprocess_savings                                               # 文档预处理
from src.agent.rag.chunker import (                                           # 文本分块
    chunk_text, chunk_document_pages,
    ChunkingStrategy, PRESET_STRATEGIES,
    resolve_chunking_strategy, classify_document_with_llm,
)
from src.agent.rag.store import (                                            # 知识库存储（Redis + PostgreSQL）
    store_document, retrieve_dense, retrieve_sparse,
    delete_document, list_documents, get_kb_stats,
    activate_document_version, _write_to_dlq, purge_old_versions,
)
from src.agent.rag.retriever import (                                         # 混合检索
    # 传统函数式接口
    hybrid_retrieve, hyde_hybrid_retrieve,
    # @chain 装饰的 LangChain 原生检索器
    dense_retriever, sparse_retriever, hybrid_retriever_chain, hyde_retriever_chain,
    # 面向对象 LangChain BaseRetriever 实现
    HybridRetriever, HyDERetriever,
)
from src.agent.rag.reranker import rerank                                    # 重排序
from src.agent.rag.compressor import compress_context                        # 上下文压缩
from src.agent.rag.ocr import extract_text_from_image                        # OCR文字提取

__all__ = [
    # 文档解析
    "parse_file",
    "parse_url",
    # 文档预处理
    "preprocess_pages",
    "preprocess_text",
    "estimate_preprocess_savings",
    # 文本分块
    "chunk_text",
    "chunk_document_pages",
    "ChunkingStrategy",
    "PRESET_STRATEGIES",
    "resolve_chunking_strategy",
    "classify_document_with_llm",
    # 知识库存储
    "store_document",
    "retrieve_dense",
    "retrieve_sparse",
    "delete_document",
    "list_documents",
    "get_kb_stats",
    # 混合检索（函数式）
    "hybrid_retrieve",
    "hyde_hybrid_retrieve",
    # 混合检索（@chain LangChain 原生检索器）
    "dense_retriever",
    "sparse_retriever",
    "hybrid_retriever_chain",
    "hyde_retriever_chain",
    # 混合检索（面向对象 BaseRetriever）
    "HybridRetriever",
    "HyDERetriever",
    # 重排序
    "rerank",
    # 上下文压缩
    "compress_context",
    # OCR
    "extract_text_from_image",
]
