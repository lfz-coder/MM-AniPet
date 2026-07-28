"""上下文压缩节点 —— 语义去重 + 分数感知截断 + 来源标注。

参照 Anthropic Contextual RAG / LLMLingua 的压缩策略：
  - 语义去重：用文本相似度检测近似重复（替代简单 hash）
  - 分数感知截断：高相关性 chunk 优先保留，而非按顺序截断
  - 结构化标注：统一的来源格式，便于生成阶段引用

流水线位置：
  RAG 查询流水线 → [analyze] → [hyde] → [retrieve] → [rerank] → [compress] → [generate]
"""

import asyncio
import logging
import time
from difflib import SequenceMatcher
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGState
from src.agent.rag.retriever import hybrid_retrieve, _dedup_by_anchor
from src.agent.rag.compressor import compress_context

logger = logging.getLogger(__name__)

# 近似去重的相似度阈值（超过此值视为重复）
DEDUP_SIMILARITY_THRESHOLD = 0.85

# 短文本跳过去重的最小字符数（太短的不做语义去重，避免误杀）
DEDUP_MIN_CHARS = 50


def _semantic_dedup(chunks: list[dict], threshold: float = DEDUP_SIMILARITY_THRESHOLD) -> list[dict]:
    """基于文本相似度的语义去重。

    使用 difflib.SequenceMatcher 计算相邻 chunk 的文本相似度。
    与简单 hash 去重相比：
    - hash 只检测完全相同 → 分块重叠窗口导致的 80% 相似的块会漏网
    - SequenceMatcher 检测高度相似 → 更精确地过滤重叠块
    - 只比较相邻 chunk（排序后），O(n) 而非 O(n²)

    注意：保留第一个出现的版本（假设排序靠前的更相关）。

    Args:
        chunks: 待去重的 chunk 列表（已排序）。
        threshold: 相似度阈值，超过此值视为重复，默认 0.85。

    Returns:
        list[dict]: 去重后的 chunk 列表。
    """
    if len(chunks) <= 1:
        return list(chunks)

    deduped = [chunks[0]]
    for chunk in chunks[1:]:
        content = chunk.get("content", "")
        prev_content = deduped[-1].get("content", "")

        # 短文本跳过语义去重
        if len(content) < DEDUP_MIN_CHARS or len(prev_content) < DEDUP_MIN_CHARS:
            deduped.append(chunk)
            continue

        # 比较前 500 字符（性能与精度的折中）
        similarity = SequenceMatcher(
            None,
            prev_content[:500].lower(),
            content[:500].lower(),
        ).ratio()

        if similarity < threshold:
            deduped.append(chunk)

    return deduped


async def compress_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """压缩检索结果：语义去重 → 分数感知截断 → 来源标注。

    相比旧版改进：
    1. 语义去重替代简单 hash 去重
    2. 优先保留 rerank_score 高的 chunk
    3. 明确的降级路径

    Args:
        state: RAG 图状态。
        runtime: LangGraph 运行时。

    Returns:
        dict: compressed_context + 透传 query_type。
    """
    writer = get_stream_writer()
    writer({"type": "query:stage", "stage": "compress", "status": "running",
            "message": "正在压缩上下文...", "timestamp": time.time()})

    chunks = state.get("reranked_chunks") or state.get("retrieved_chunks", [])

    if not chunks:
        # 最终兜底：重试一次混合检索
        query = state.get("rewritten_query") or state.get("query", "")
        if query:
            try:
                chunks = await asyncio.to_thread(hybrid_retrieve, query, 15)
            except Exception:
                writer({"type": "query:stage", "stage": "compress", "status": "completed",
                        "message": "压缩完成（无可用 chunk）", "timestamp": time.time()})
                return {"compressed_context": "", "error": "No chunks and retrieval failed"}
        if not chunks:
            writer({"type": "query:stage", "stage": "compress", "status": "completed",
                    "message": "压缩完成（无可用 chunk）", "timestamp": time.time()})
            return {"compressed_context": "", "error": "No chunks available"}

    # ── 1. 语义去重 ──────────────────────────────────────
    deduped = _semantic_dedup(chunks)

    # ── 2. anchor_id 去重（相同 anchor 只保留最新版本）──
    deduped = _dedup_by_anchor(deduped)

    # ── 3. 分数感知排序（优先保留 rerank_score 高的）──
    # Cross-Encoder 分数 > 检索 score，保证最相关的排在前面
    deduped.sort(
        key=lambda c: c.get("rerank_score", c.get("score", 0)),
        reverse=True,
    )

    # ── 4. 压缩格式化 ────────────────────────────────────
    context = compress_context(deduped)

    writer({"type": "query:stage", "stage": "compress", "status": "completed",
            "message": "压缩完成", "timestamp": time.time()})
    return {
        "compressed_context": context,
        "query_type": state.get("query_type", "simple_fact"),
    }
