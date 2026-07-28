"""RAG（检索增强生成）子图的状态定义模块。

本模块定义了知识库查询子图和文档摄入子图使用的状态类型。
RAG（Retrieval-Augmented Generation）流程分为两个阶段：
  1. 查询阶段（Query）：接收用户查询，经过查询改写、假设性回答、
     检索、重排序、上下文压缩后生成最终答案。
  2. 摄入阶段（Ingest）：将外部文档经过解析、预处理去噪、递归语义分块、
     语义重叠、元数据增强、后置校验、向量化后存入 Redis + PostgreSQL。

设计理念：
  查询流程采用 HyDE（Hypothetical Document Embeddings）策略 ——
  先让 LLM 生成假设性回答，再用该回答进行向量检索，以提高检索命中率。
  检索后使用重排序和上下文压缩减少噪音，提升答案质量。

  摄入流程（8 阶段）采用 LangChain Document 作为统一数据载体（方案 C 混合架构）：
  parse → preprocess → chunk → overlap → enrich → validate → embed → store
"""

from typing import TypedDict

from langchain_core.documents import Document
from langgraph.graph import MessagesState


class RAGState(MessagesState):
    """RAG 知识库查询子图的状态定义。

    管理从用户查询到最终答案生成的完整流水线状态。
    查询流程：query → query_type/sub_queries/keywords → rewritten_query
    → hypothesis_answer → retrieved_chunks → reranked_chunks
    → compressed_context → answer。

    Attributes:
        query: 用户输入的原始查询文本。
        query_type: 查询类型（simple_fact/comparison/summary/multi_hop），
            由查询分析节点分类，指导后续检索和生成策略。
        sub_queries: 拆解后的子查询列表，用于 multi_hop/comparison 的多路检索。
        keywords: 提取的关键词列表，用于增强稀疏检索。
        step_back_question: 更高层级的抽象问题，用于扩大稠密检索召回面。
        rewritten_query: 经 LLM 改写优化后的查询文本，消解指代、补全上下文。
        hypothesis_answer: LLM 根据查询生成的假设性回答（HyDE 策略）。
        retrieved_chunks: RRF 融合后的文档块列表。
        reranked_chunks: 经 Cross-Encoder 重排序后的文档块列表。
        compressed_context: 经语义去重 + 分数感知截断后的上下文文本。
        answer: 基于压缩上下文生成的结构化回答（含来源列表）。
        sources: 引用的知识来源列表。
        done: 查询流程完成标志。
        error: 查询过程中的错误信息，无错误时为空字符串。
    """
    query: str
    query_type: str
    sub_queries: list[str]
    keywords: list[str]
    step_back_question: str
    rewritten_query: str
    hypothesis_answer: str
    retrieved_chunks: list[dict]
    reranked_chunks: list[dict]
    compressed_context: str
    answer: str
    sources: list[dict]
    done: bool
    error: str


class RAGIngestState(TypedDict):
    """RAG 文档摄入子图的状态定义。

    管理从源文件读取到向量存储的完整文档摄入流水线状态。
    摄入流程：source_paths → parsed_content（List[Document]）
    → preprocessed_docs → chunks（List[Document]）→ embeddings → store。

    Attributes:
        source_paths: 待摄入的源文件路径列表。
            支持 PDF、TXT、Markdown 等格式。
        doc_type: 文档类型标识，如 "pdf", "txt", "md"。
            用于选择对应的解析策略。
        parsed_content: 解析后的 LangChain Document 列表。
            每个 Document 代表文档的一页：
            - page_content (str): 页面文本内容
            - metadata (dict): 页面元数据（page_num, source_file, title 等）
        preprocessed_docs: 预处理去噪后的 Document 列表。
            结构与 parsed_content 相同，但 page_content 已清洗。
        chunks: 语义分块后的 Document 列表。
            每个 Document 代表一个独立的语义块，metadata 继承源文档信息
            并追加 chunk_index/page/heading_path/chunk_type 等字段。
        embeddings: 预计算的稠密向量列表（list[list[float]]），
            与 chunks 一一对应，由 embed_chunk_node 生成，
            在 store_chunk_node 中用于 PG pgvector 持久化。
            为空列表时表示未嵌入或嵌入失败。
        embedding_count: 已向量化的文本块数量。
            用于进度追踪和验证。
        stats: 摄入统计信息字典，包含：
            "total_chunks": 总块数，
            "total_tokens": 估算的总 token 数，
            "preprocess_stats": 预处理清洗统计，
            以及其他上游节点写入的统计项。
        done: 摄入流程完成标志。
        error: 摄入过程中的错误信息，无错误时为空字符串。
        status: 文档摄入状态机。
            pending → parsing → chunking → embedding → storing → ready / failed。
        doc_version: 本次摄入生成的文档版本号（新文档为 1，更新递增）。
        job_id: ingest_jobs 表主键，用于前端进度轮询。
        active_stage: 当前正在执行的节点名称（如 "parse"、"embed"）。
        progress_pct: 整体进度百分比（0-100），供前端进度条渲染。
        stage_progress: 当前阶段的子进度 {"current": N, "total": M}。
        embed_error: 嵌入阶段的异常信息，供条件路由使用。
    """
    source_paths: list[str]
    doc_type: str
    parsed_content: list[Document]
    preprocessed_docs: list[Document]
    chunks: list[Document]
    embeddings: list[list[float]]
    embedding_count: int
    stats: dict
    done: bool
    error: str
    # ── v2 新增：状态机 + 版本 + 进度 ──
    status: str
    doc_version: int
    job_id: str
    active_stage: str
    progress_pct: int
    stage_progress: dict
    embed_error: str
