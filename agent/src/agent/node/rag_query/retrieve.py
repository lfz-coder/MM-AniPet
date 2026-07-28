"""混合检索节点 —— RRF 融合 + 多查询增强 + step-back 扩展。

参照 Elasticsearch 8.x RRF / Google Multi-Query 的策略：
  - RRF（Reciprocal Rank Fusion）：基于排名融合，免分数校准
  - 多查询增强：拆解出的子查询各自检索，RRF 自动提升共同命中文档
  - step-back 扩展：用更高层的抽象问题做额外一路稠密检索，扩大召回面

流水线位置：
  RAG 查询流水线 → [analyze] → [hyde] → [retrieve] → [rerank] → [compress] → [generate]
"""

import time
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGState
from src.agent.rag.retriever import (
    hybrid_retrieve,
    hyde_hybrid_retrieve,
    multi_query_retrieve,
)


async def retrieve_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """执行增强混合检索：多查询 + HyDE + step-back，RRF 融合。

    检索策略按查询类型自动选择：
    - multi_hop / comparison → 多子查询各自检索，RRF 融合
    - 其他 → HyDE 增强检索（有假设答案）或标准检索
    - 有 step_back 时额外追加一路稠密检索

    Args:
        state: RAG 图状态。
        runtime: LangGraph 运行时。

    Returns:
        dict: retrieved_chunks + query_type 透传。
    """
    writer = get_stream_writer()
    writer({"type": "query:stage", "stage": "retrieve", "status": "running",
            "message": "正在检索知识库...", "timestamp": time.time()})

    query = state.get("rewritten_query") or state.get("query", "")
    hypothesis = state.get("hypothesis_answer", "")
    query_type = state.get("query_type", "simple_fact")
    sub_queries = state.get("sub_queries", [])
    step_back = state.get("step_back_question", "")
    keywords = state.get("keywords", [])

    if not query:
        writer({"type": "query:stage", "stage": "retrieve", "status": "completed",
                "message": "检索完成（无查询）", "timestamp": time.time()})
        return {"retrieved_chunks": [], "error": "No query for retrieval"}

    try:
        # ── 策略选择 ──────────────────────────────────────────
        if query_type in ("multi_hop", "comparison") and len(sub_queries) > 1:
            # 多查询增强：每个子查询独立检索，RRF 自动融合
            chunks = multi_query_retrieve(
                queries=sub_queries,
                hypothesis=hypothesis,
                top_k=15,
                filter_active=True,
            )
        elif hypothesis:
            # HyDE 增强：假设答案做稠密检索 + 原查询做稀疏检索
            dense_query = step_back or hypothesis
            chunks = hyde_hybrid_retrieve(
                query=query,
                hypothesis=dense_query,
                top_k=15,
                filter_active=True,
            )
        else:
            # 标准混合检索
            chunks = hybrid_retrieve(query, top_k=15, filter_active=True)

        writer({"type": "query:stage", "stage": "retrieve", "status": "completed",
                "message": "检索完成", "timestamp": time.time()})
        return {
            "retrieved_chunks": chunks,
            "query_type": query_type,  # 透传给下游
        }

    except Exception as e:
        writer({"type": "query:stage", "stage": "retrieve", "status": "completed",
                "message": f"检索失败: {e}", "timestamp": time.time()})
        return {"retrieved_chunks": [], "error": str(e)}
