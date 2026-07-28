"""
语义分块节点 —— RAG 文档摄入流水线第二阶段。

角色定位：
    接收上游 parse_doc_node 输出的已解析页面列表，调用语义分块器
    （chunker）将每个页面进一步切分为带重叠窗口的语义块（chunk），
    以便后续向量嵌入和检索时保持上下文连贯性。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

输入：
    - state.parsed_content: 解析节点输出的页面列表（list[dict]）。
    - state.stats: 上游传递的统计容器，本节点将更新 total_chunks/total_tokens。

输出：
    - chunks: list[dict]，每个字典包含 content/page_number/chunk_index/
      token_count 等字段。
    - stats: 更新后的统计信息（total_chunks, total_tokens）。
    - error（空输入）：错误描述，同时设置 done=True。
"""

import asyncio
import logging
import time
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.chunker import chunk_document_pages

logger = logging.getLogger(__name__)


async def chunk_doc_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    将预处理后的 LangChain Document 列表切分为带重叠的语义块（chunk）。

    功能目的：
        对 preprocess_doc_node 输出的干净 Document 列表执行语义分块，
        确保每个 chunk 在语义上完整的同时保持相邻 chunk 之间的上下文重叠。
        分块粒度直接影响检索精度：过大则召回相关性低，过小则丢失上下文。

    参数：
        state (RAGIngestState): 共享状态，必需字段：
            - preprocessed_docs (list[Document]): 预处理后的 Document 列表。
              若不存在则回退到 parsed_content。
            - stats (dict): 上游统计容器（可选，本节点会增量更新）。
        runtime (Runtime[ContextSchema]): LangGraph 运行时，提供 LLM 配置等。

    返回值：
        dict[str, Any]:
            - 成功：{"chunks": list[Document], "stats": dict}。
            - 空输入：{"error": str, "done": True}。

    设计理由：
        - 重叠窗口（overlapping chunks）在 chunker 中实现，避免语义在
          chunk 边界处断裂，提升检索召回质量。
        - token_count 统计由 chunker 内部完成（通常使用 tiktoken 计数），
          用于后续 Token 预算管理和分块质量评估。
        - stats 采用增量更新模式：从 state 取出已有容器后覆写字段，
          保留上游节点写入的其他统计项（如 file_count、title、preprocess_stats）。
        - 使用 asyncio.to_thread 卸载 CPU 密集型分块到线程池，
          避免在大文档场景下阻塞 ASGI 事件循环。
    """
    # ---------- 获取上游输出：预处理后的 Document 列表 ----------
    # 优先使用 preprocessed_docs（经过预处理管道），若不存在则回退到
    # parsed_content（兼容跳过预处理节点的旧流水线）
    docs = state.get("preprocessed_docs") or state.get("parsed_content", [])

    writer = get_stream_writer()

    if not docs:
        writer({
            "type": "ingest:error",
            "stage": "chunk",
            "message": "No documents to chunk",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No documents to chunk", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "chunk",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 25,
        "timestamp": time.time(),
    })

    logger.info(f"[chunk] 开始分块，共 {len(docs)} 个 Document...")

    # ---------- 核心操作：调用分块器（线程池卸载）----------
    # chunk_document_pages 内部实现：
    #   1. 遍历 Document，从 page_content 提取文本。
    #   2. 按语义边界（段落/句子/固定 token 数）切分。
    #   3. 为相邻 chunk 添加重叠 tokens，保持上下文连续性。
    #   4. 为每个 chunk 计算 token_count 并注入元数据（页码/索引等）。
    #   5. 输出 List[Document]，每个 Document 的 metadata 继承源文档信息。
    #
    # 将同步分块操作卸载到线程池，避免在处理大文档（1000+ 页）时
    # 阻塞 ASGI 事件循环，保持 Web 服务对其他请求的响应能力。
    chunks = await asyncio.to_thread(chunk_document_pages, docs)

    # ---------- 增量更新统计信息 ----------
    stats = state.get("stats", {})
    stats["total_chunks"] = len(chunks)  # 分块后总数 → 存储 + 展示
    # 统计所有 chunk 的 token 总量（由 chunker 预计算并存储在 metadata 中）
    stats["total_tokens"] = sum(c.metadata.get("token_count", 0) for c in chunks)

    logger.info(f"[chunk] 分块完成: {len(chunks)} 个语义块, {stats['total_tokens']} tokens")
    writer({
        "type": "ingest:stage",
        "stage": "chunk",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 38,
        "chunk_count": len(chunks),
        "strategy_name": chunks[0].metadata.get("chunk_strategy", "unknown") if chunks else "unknown",
        "timestamp": time.time(),
    })
    return {"chunks": chunks, "stats": stats}
