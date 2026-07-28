"""
存储节点 —— RAG 文档摄入流水线第八阶段（终点）。

角色定位：
    作为 RAG 文档摄入流水线的终点节点，负责将语义块（chunks）、
    预计算嵌入向量（embeddings）及其元数据同时持久化到两个存储后端：
      1. PostgreSQL —— 关系数据库，通过 pgvector 扩展持久化稠密向量副本
         （数据安全层），同时通过 tsvector/tsquery 全文搜索支持关键词检索。
      2. Redis —— 向量数据库，存储嵌入向量热缓存，使用 HNSW 索引提供
         毫秒级语义检索。失效后可从 PG 后台异步重建。

冷热分层设计：
    PG（持久化，数据源）→ Redis（热缓存，加速层）
    - PG embedding 列存储稠密向量（自适应维度）作为权威副本
    - Redis 缓存热点 chunk 向量，宕机/重启/淘汰后可从 PG 重建
    - 后台异步回填不阻塞用户检索

流水线阶段：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

输入：
    - state.chunks: 语义块列表（list[Document]）。
    - state.embeddings: 预计算嵌入向量（list[list[float]]），与 chunks 一一对应。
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
import time
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.store import store_document, activate_document_version

logger = logging.getLogger(__name__)

# ── 重试配置 ──
MAX_RETRIES = 3            # 最大重试次数
RETRY_BASE_DELAY = 1.0     # 基础等待秒数（指数退避: 1s → 2s → 4s）


def _is_retryable(error: Exception) -> bool:
    """判断 store_document 抛出的异常是否可通过重试恢复。

    瞬时错误（可重试）：
      - "数据库瞬时错误（可重试）" — 连接中断、死锁、序列化失败等
      - OSError / ConnectionError — 网络层错误

    永久错误（不可重试）：
      - "数据库写入失败（不可重试...）" — 约束冲突、类型错误等
      - ValueError / TypeError — 参数错误
    """
    msg = str(error).lower()
    # 可重试标记（store_document 内部已分类）
    if "可重试" in str(error):
        return True
    # 网络层瞬时错误
    if "connection" in msg or "timeout" in msg:
        return True
    if isinstance(error, (OSError, ConnectionError)):
        return True
    # 不可重试标记
    if "不可重试" in str(error):
        return False
    # 参数/类型错误
    if isinstance(error, (ValueError, TypeError)):
        return False
    # 默认保守：不重试未知错误
    return False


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
    embeddings = state.get("embeddings", [])
    writer = get_stream_writer()

    # 从 stats 中提取元数据（由 parse_doc_node 写入）
    file_path = stats.get("file_path", "")
    title = stats.get("title", "Untitled")
    file_hash = stats.get("file_hash", "")

    # doc_type 直接从 state 顶层获取（由 parse_doc_node 写入）
    file_type = state.get("doc_type", "unknown")

    # ---------- 前置校验：必须同时具备 chunks 和 file_path ----------
    if not chunks or not file_path:
        return {"error": "No chunks or file path", "done": True}

    logger.info(
        f"[store] 开始双写存储 {len(chunks)} 个语义块到 Redis + PostgreSQL "
        f"(含 {len(embeddings)} 个预计算向量)..."
    )

    # ── StreamWriter: 阶段开始 ──
    writer({
        "type": "ingest:stage",
        "stage": "store",
        "status": "running",
        "doc_path": file_path,
        "progress_pct": 88,
        "chunk_count": len(chunks),
        "timestamp": time.time(),
    })

    # ── 带指数退避的重试循环 ──
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            doc_id = await asyncio.to_thread(
                store_document,
                file_path=file_path,
                file_type=file_type,
                title=title,
                file_hash=file_hash,
                chunks=chunks,
                embeddings=embeddings if embeddings else None,
            )

            # ── v2 新增：原子激活文档版本 ──
            await asyncio.to_thread(activate_document_version, doc_id)

            # 成功 → 跳出重试循环
            stats["doc_id"] = doc_id
            doc_version = state.get("doc_version", 1)

            logger.info(
                f"[store] 存储完成并激活: doc_id={doc_id}, "
                f"version={doc_version}, chunks={len(chunks)}"
            )

            # ── StreamWriter: 阶段完成 ──
            writer({
                "type": "ingest:stage",
                "stage": "store",
                "status": "completed",
                "doc_id": doc_id,
                "version": doc_version,
                "total_chunks": len(chunks),
                "progress_pct": 100,
                "timestamp": time.time(),
            })

            return {"stats": stats, "done": True, "status": "ready"}

        except Exception as e:
            last_error = e

            if not _is_retryable(e) or attempt >= MAX_RETRIES:
                break

            delay = RETRY_BASE_DELAY * (2 ** (attempt - 1))
            logger.warning(
                f"[store] 瞬时错误，{delay:.1f}s 后重试 "
                f"(第 {attempt}/{MAX_RETRIES} 次): {e}"
            )
            await asyncio.sleep(delay)

    # ── 所有重试均失败 ──
    logger.error(f"[store] 存储失败（已重试 {MAX_RETRIES} 次）: {last_error}")

    writer({
        "type": "ingest:error",
        "stage": "store",
        "message": str(last_error),
        "doc_path": file_path,
        "timestamp": time.time(),
    })

    return {"error": str(last_error), "done": True, "status": "failed"}
