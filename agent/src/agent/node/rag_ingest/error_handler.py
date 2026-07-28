"""
错误处理节点 —— RAG 文档摄入流水线异常分支终点。

角色定位：
    当流水线中任意节点发生不可恢复的错误时（validate 全部无效、
    embed 不可恢复失败等），条件路由将状态导向此节点。
    此节点负责：
      1. 写入 dead_letter_queue（持久化失败记录）
      2. 更新 documents.status = 'failed'
      3. 通过 StreamWriter 推送错误事件给前端
      4. 标记 done=True 终止流水线

设计原则：
    - 失败不静默：所有异常必须可追溯、可告警
    - 不阻塞主流程：此节点是流水线的合法终点之一
    - 可重试：写入 DLQ 后，运营方可通过 retry_failed_ingest 手动重试
"""

import logging
import time
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.store import _write_to_dlq

logger = logging.getLogger(__name__)


async def error_handler_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    处理流水线异常：写入 DLQ、标记文档失败、推送错误事件。

    参数：
        state: 流水线状态，含 error、active_stage、job_id、stats 等字段。
        runtime: LangGraph 运行时。

    返回值：
        dict: {"status": "failed", "done": True, "error": str}
    """
    error_message = state.get("error", "Unknown error")
    active_stage = state.get("active_stage", "unknown")
    job_id = state.get("job_id", "")
    doc_id = state.get("stats", {}).get("doc_id", "")
    doc_path = state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0])

    logger.error(
        f"[error_handler] 流水线失败: stage={active_stage}, "
        f"doc={doc_path}, error={error_message}"
    )

    # ── 1. 写入死信队列 ──
    if job_id and doc_id:
        try:
            _write_to_dlq(
                job_id=job_id,
                doc_id=doc_id,
                stage=active_stage,
                error_message=error_message,
                payload={
                    "doc_path": doc_path,
                    "doc_type": state.get("doc_type", ""),
                    "stats": state.get("stats", {}),
                },
            )
        except Exception as e:
            logger.warning(f"[error_handler] 写入 DLQ 失败: {e}")

    # ── 2. 标记文档状态为 failed ──
    if doc_id:
        try:
            from src.agent.rag.store import _get_db, _rollback_transaction
            conn = _get_db()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE documents SET status = 'failed', "
                        "error_message = %s, updated_at = CURRENT_TIMESTAMP "
                        "WHERE doc_id = %s",
                        (error_message[:500], doc_id),  # 截断过长错误信息
                    )
                    cur.execute(
                        "UPDATE ingest_jobs SET status = 'failed', "
                        "error_message = %s, completed_at = CURRENT_TIMESTAMP "
                        "WHERE job_id = %s",
                        (error_message[:500], job_id),
                    )
                conn.commit()
            except Exception:
                _rollback_transaction(conn)
        except Exception as e:
            logger.warning(f"[error_handler] 更新文档状态失败: {e}")

    # ── 3. 推送错误事件给前端 ──
    try:
        writer = get_stream_writer()
        writer({
            "type": "ingest:error",
            "stage": active_stage,
            "message": error_message,
            "doc_path": doc_path,
            "timestamp": time.time(),
        })
    except Exception:
        pass  # StreamWriter 不可用不影响核心逻辑

    return {
        "status": "failed",
        "done": True,
        "error": error_message,
    }
