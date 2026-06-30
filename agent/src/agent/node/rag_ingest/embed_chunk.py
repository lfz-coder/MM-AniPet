"""
向量嵌入节点 —— RAG 文档摄入流水线第四阶段。

角色定位：
    接收上游 enrich_chunk_node 输出的语义块列表，调用嵌入模型（embedding
    model）将每个 chunk 的文本内容转换为高维向量表示，为后续 Redis
    向量存储和语义检索提供数值基础。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

当前状态（Phase 1）：
    仅执行嵌入生成与计数追踪，暂不将嵌入结果回写到 chunks 列表或
    持久化到 state 中。嵌入计数用于流水线统计和进度展示。

输入：
    - state.chunks: 丰富后的语义块列表（list[dict]），每个 chunk 需含 content 字段。

输出：
    - embedding_count: 成功生成的嵌入向量数量（int）。
    - error（异常路径）：错误描述字符串（str）。
"""

import asyncio
import logging
from typing import Any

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
    为所有语义块生成向量嵌入（Phase 1：嵌入生成与计数追踪）。

    功能目的：
        批量调用嵌入模型将每个 chunk 的 content 文本转为固定维度的
        浮点数向量。Phase 1 仅生成嵌入并返回计数，暂不将嵌入注入
        chunks 结构。后续阶段将在存储节点中完成嵌入与 chunk 的关联写入。

    参数：
        state (RAGIngestState): 共享状态，必需字段 chunks（list[dict]），
            每个 chunk 需包含 "content" 键。
        runtime (Runtime[ContextSchema]): LangGraph 运行时，通过 LLM 配置
            获取嵌入模型实例（如 text-embedding-3-small）。

    返回值：
        dict[str, Any]:
            - 成功：{"embedding_count": int} —— 成功生成的嵌入数量。
            - 空输入：{"error": str, "done": True}。
            - 嵌入失败：{"embedding_count": 0, "error": str}。

    设计理由：
        - 批量嵌入（batch embedding）：一次 API 调用处理全部文本，
          减少网络往返，降低延迟和成本。
        - 异常安全：嵌入生成失败时返回 embedding_count=0 并携带错误信息，
          不抛异常，让下游节点根据 embedding_count 决定是降级（仅做全文检索）
          还是终止流水线。
        - Phase 1 简化设计：嵌入仅计数而不注入 state，便于与存储节点解耦；
          Phase 2 可将嵌入直接附加到 chunks[i]["embedding"] 中。
    """
    # ---------- 获取上游输出：丰富后的语义块列表 ----------
    chunks = state.get("chunks", [])
    if not chunks:
        # 空 chunks → 无可嵌入内容，终止流水线
        return {"error": "No chunks to embed", "done": True}

    logger.info(f"[embed] 开始向量化 {len(chunks)} 个语义块 (首次调用需加载模型 ~2GB)...")

    try:
        # ---------- 提取所有 chunk 的纯文本内容 ----------
        # 从 Document.page_content 提取纯文本作为嵌入模型的输入
        texts = [c.page_content for c in chunks]

        # ---------- 批量调用嵌入模型（线程池卸载）----------
        # embed_texts 内部调用 SentenceTransformer.encode()，是同步阻塞调用
        # 使用 asyncio.to_thread 卸载到线程池，避免阻塞 ASGI 事件循环
        embeddings = await asyncio.to_thread(embed_texts, texts)

        # ---------- 返回嵌入计数（Phase 1 暂不注入 chunks） ----------
        # embedding_count 应与 len(chunks) 一致，除非嵌入模型有
        # token 限制导致部分文本被截断或跳过
        logger.info(f"[embed] 向量化完成: {len(embeddings)} 个向量")
        return {"embedding_count": len(embeddings)}
    except Exception as e:
        # 嵌入生成异常降级：返回零计数 + 错误信息
        # 下游节点可据此选择仅依赖 PostgreSQL 全文索引完成存储
        return {"embedding_count": 0, "error": str(e)}
