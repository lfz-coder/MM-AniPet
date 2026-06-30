"""
存储节点 —— RAG 文档摄入流水线第八阶段（终点）。

角色定位：
    作为 RAG 文档摄入流水线的终点节点，负责将语义块（chunks）及
    其元数据同时持久化到两个存储后端：
      1. Redis —— 向量数据库，存储嵌入向量，支持语义相似度检索。
         使用 Redis Stack 的 HNSW 索引，提供 < 1ms 的向量搜索延迟。
      2. PostgreSQL —— 关系数据库，通过 tsvector/tsquery 全文搜索支持关键词检索，
         同时存储文档元数据（标题、类型、哈希等）。

流水线阶段：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

输入：
    - state.chunks: 语义块列表（list[dict]）。
    - state.stats: 统计信息（含 file_path、title、file_hash 等元数据）。
    - state.doc_type: 文档类型标识（如 "pdf"、"markdown"）。
    - runtime: LangGraph Runtime，提供数据库连接等共享资源。

输出：
    - stats: 更新后的统计信息（附加 doc_id）。
    - done: True，标记流水线终点。
    - error（异常路径）：错误描述字符串，同时 done=True。
"""

import asyncio
import logging
from typing import Any

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.store import store_document

logger = logging.getLogger(__name__)


async def store_chunk_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    将语义块持久化到 Redis（向量）和 PostgreSQL（元数据 + tsquery 全文索引）。

    功能目的：
        调用 store_document 执行双写持久化：
        1. Redis 侧：每个 chunk 转换为 LangChain Document，
           通过 RedisVectorStore.add_documents() 批量写入 HNSW 索引，
           支持后续基于余弦相似度的语义检索。
        2. PostgreSQL 侧：chunk 文本及元数据写入 PostgreSQL 表，
           tsvector 列由数据库自动生成和维护（GENERATED ALWAYS AS ... STORED），
           通过 GIN 索引支持 tsquery 全文关键词检索。
        最终返回 doc_id 作为此次摄入文档的唯一标识。

    参数：
        state (RAGIngestState): 共享状态，必需字段：
            - chunks (list[dict]): 语义块列表。
            - stats (dict): 含 file_path / title / file_hash 等字段。
            - doc_type (str): 文档类型标识。
        runtime (Runtime[ContextSchema]): LangGraph 运行时，通过上下文
            提供 Redis 客户端、PostgreSQL 连接等持久化资源。

    返回值：
        dict[str, Any]:
            - 成功：{"stats": dict, "done": True} —— stats 中附加 doc_id。
            - 空输入或无 file_path：{"error": str, "done": True}。
            - 存储异常：{"error": str, "done": True}。

    设计理由：
        - 双写架构（Redis + PostgreSQL）：Redis 提供高质量语义检索（毫秒级），
          PostgreSQL tsvector/tsquery 提供关键词检索作为降级/补充方案。
        - PostgreSQL 的优势：MVCC 无锁并发、生产级可靠性、
          ts_rank 相关性评分、GIN 索引加速全文搜索。
        - 哈希去重：store_document 内部通过 file_hash 判断文档是否
          已存在，避免重复摄入同一文档。
        - done=True 标记流水线终点：本节点是流水线的最后一个节点，
          无论成功还是异常，均设置 done=True 告知 LangGraph 引擎停止调度。
    """
    # ---------- 提取必备数据 ----------
    chunks = state.get("chunks", [])
    stats = state.get("stats", {})

    # 从 stats 中提取元数据（由 parse_doc_node 写入）
    file_path = stats.get("file_path", "")
    title = stats.get("title", "Untitled")
    file_hash = stats.get("file_hash", "")

    # doc_type 直接从 state 顶层获取（由 parse_doc_node 写入）
    file_type = state.get("doc_type", "unknown")

    # ---------- 前置校验：必须同时具备 chunks 和 file_path ----------
    if not chunks or not file_path:
        # 缺少核心数据 → 无法执行存储，终止流水线
        return {"error": "No chunks or file path", "done": True}

    logger.info(f"[store] 开始双写存储 {len(chunks)} 个语义块到 Redis + PostgreSQL...")

    try:
        # ---------- 执行双写持久化（线程池卸载）----------
        # store_document 内部流程：
        #   1. 通过 file_hash 检查文档是否已摄入（去重）。
        #   2. 构建 LangChain Document 列表（文本 + 元数据）。
        #   3. 在 Redis 中批量写入向量嵌入（内部自动调用 BGE-M3 编码）。
        #   4. 在 PostgreSQL 中创建文档记录和 chunk 记录（tsvector 自动生成）。
        #   5. PostgreSQL GIN 索引自动加速全文搜索。
        # 返回 doc_id（文档唯一标识符）。
        #
        # store_document 使用同步 psycopg2 + redis 客户端，
        # 通过 asyncio.to_thread 卸载到线程池，避免阻塞 ASGI 事件循环。
        doc_id = await asyncio.to_thread(
            store_document,
            file_path=file_path,
            file_type=file_type,
            title=title,
            file_hash=file_hash,
            chunks=chunks,
        )

        # ---------- 将 doc_id 附加到统计信息 ----------
        # doc_id 可用于后续的文档管理操作（删除、更新、检索过滤）
        stats["doc_id"] = doc_id

        # ---------- 返回终点标记 ----------
        # done=True 告知 LangGraph 流水线已完成，无需继续调度
        logger.info(f"[store] 存储完成: doc_id={doc_id}, chunks={len(chunks)}")
        return {"stats": stats, "done": True}
    except Exception as e:
        # 存储异常降级：返回错误信息并终止流水线
        # 注意：即使存储失败也设置 done=True，因为本节点是终点
        return {"error": str(e), "done": True}
