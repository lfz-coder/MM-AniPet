"""
向量嵌入节点 —— RAG 文档摄入流水线第七阶段。

角色定位：
    接收上游 validate_chunk_node 输出的语义块列表，调用嵌入模型（embedding
    model）将每个 chunk 的文本内容转换为高维向量表示，为后续 Redis
    向量存储、PG pgvector 持久化、语义检索提供数值基础。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

嵌入向量流转：
    embed_chunk_node 生成的向量列表通过 state.embeddings 传递给
    store_chunk_node，后者将向量同时写入：
      1. PostgreSQL pgvector 列（持久化副本，数据安全层）
      2. Redis HNSW 索引（热缓存，毫秒级语义检索）

输入：
    - state.chunks: 校验后的语义块列表（list[Document]）。

输出：
    - embeddings: 嵌入向量列表（list[list[float]]），与 chunks 一一对应。
    - embedding_count: 成功生成的嵌入向量数量（int）。
    - error（异常路径）：错误描述字符串（str）。
"""

import asyncio
import logging
import time
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.common.llm import embed_texts

logger = logging.getLogger(__name__)


async def embed_chunk_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    为所有语义块生成向量嵌入，并通过 state 传递给下游存储节点。

    功能目的：
        批量调用嵌入模型将每个 chunk 的 content 文本转为固定维度的
        浮点数向量。生成的向量列表通过 state.embeddings 传递给
        store_chunk_node，后续同时写入 PG pgvector（持久化）和
        Redis HNSW（热缓存），实现冷热分层存储。

    参数：
        state (RAGIngestState): 共享状态，必需字段 chunks（list[Document]），
            每个 chunk 需包含 "content" 键。
        runtime (Runtime[ContextSchema]): LangGraph 运行时，通过 LLM 配置
            获取嵌入模型实例（如 text-embedding-3-small）。

    返回值：
        dict[str, Any]:
            - 成功：{"embeddings": list[list[float]], "embedding_count": int}
            - 空输入：{"error": str, "done": True}
            - 嵌入失败：{"embeddings": [], "embedding_count": 0, "error": str}

    设计理由：
        - 批量嵌入（batch embedding）：一次 API 调用处理全部文本，
          减少网络往返，降低延迟和成本。
        - 向量通过 state 传递：下游 store_chunk_node 可同时将向量
          写入 PG 和 Redis，避免重复编码。
        - 异常安全：嵌入生成失败时返回空列表并携带错误信息，
          不抛异常，让下游节点决定降级策略（仅做全文检索）。
    """
    # ---------- 获取上游输出：校验后的语义块列表 ----------
    chunks = state.get("chunks", [])

    writer = get_stream_writer()

    if not chunks:
        # 空 chunks → 无可嵌入内容，终止流水线
        writer({
            "type": "ingest:error",
            "stage": "embed",
            "message": "No chunks to embed",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No chunks to embed", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "embed",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 75,
        "timestamp": time.time(),
    })

    logger.info(f"[embed] 开始向量化 {len(chunks)} 个语义块 (首次调用需加载模型 ~2GB)...")

    try:
        # ---------- 提取所有 chunk 的纯文本内容 ----------
        texts = [c.page_content for c in chunks]
        total = len(texts)
        batch_size = 8
        all_embeddings = []

        # ---------- 分批调用嵌入模型（线程池卸载）----------
        # embed_texts 内部调用 SentenceTransformer.encode()，是同步阻塞调用
        # 使用 asyncio.to_thread 卸载到线程池，避免阻塞 ASGI 事件循环
        for i in range(0, total, batch_size):
            batch = texts[i:i + batch_size]
            current = min(i + batch_size, total)
            batch_embeddings = await asyncio.to_thread(embed_texts, batch)
            all_embeddings.extend(batch_embeddings)

            writer({
                "type": "ingest:chunk_progress",
                "stage": "embed",
                "current": current,
                "total": total,
                "progress_pct": 75 + int((current / total) * 13),
                "timestamp": time.time(),
            })

        # ---------- 将嵌入向量传递给下游存储节点 ----------
        # 转为标准 Python list[float] 以便 JSON 序列化和 state 传递
        vector_list = [e.tolist() if hasattr(e, "tolist") else list(e) for e in all_embeddings]

        logger.info(f"[embed] 向量化完成: {len(vector_list)} 个向量")
        writer({
            "type": "ingest:stage",
            "stage": "embed",
            "status": "completed",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "progress_pct": 88,
            "timestamp": time.time(),
        })
        return {
            "embeddings": vector_list,
            "embedding_count": len(vector_list),
        }
    except Exception as e:
        # 嵌入生成异常降级：返回空向量列表 + 错误信息
        # 下游节点可据此选择仅依赖 PostgreSQL 全文索引完成存储
        writer({
            "type": "ingest:error",
            "stage": "embed",
            "message": str(e),
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"embeddings": [], "embedding_count": 0, "embed_error": str(e)}
