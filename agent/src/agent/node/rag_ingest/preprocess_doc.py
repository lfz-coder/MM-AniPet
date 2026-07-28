"""
文档预处理与去噪节点 —— RAG 文档摄入流水线第二阶段。

角色定位：
    接收上游 parse_doc_node 输出的 LangChain Document 列表，调用
    预处理管道对每个 Document 的 page_content 执行九步清洗，移除
    噪声内容（乱码、页眉页脚、页码、广告、重复段落等），为下游
    语义分块节点提供干净、结构化的文本输入。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

输入：
    - state.parsed_content: 解析节点输出的 LangChain Document 列表（list[Document]）。
    - state.stats: 上游传递的统计容器，本节点将写入 preprocess_stats。

输出：
    - preprocessed_docs: list[Document]，page_content 已清洗的 Document 列表。
    - stats: 更新的统计信息（包含 preprocess_stats 清洗详情）。
    - error（空输入）：错误描述，同时设置 done=True。
"""

import logging
import time
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.preprocessor import preprocess_pages, estimate_preprocess_savings

logger = logging.getLogger(__name__)


async def preprocess_doc_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    对解析后的文档 Document 列表执行九步去噪清洗管道。

    功能目的：
        在语义分块之前清除文档中的所有噪声内容，确保进入向量库的
        每一个 Chunk 都是有效的知识单元。噪声内容会生成大量无效 Chunk，
        干扰检索匹配并浪费向量存储和 Embedding 算力。

    清洗管道（由 preprocess_pages() 内部执行）：
        1. Unicode NFC 标准化
        2. 控制字符清理
        3. 乱码行检测与移除
        4. 独立页码行移除
        5. 跨页页眉/页脚检测与移除（需 ≥ 3 页）
        6. 空白规范化（压缩连续空行为段落分隔）
        7. 模板文本（广告/版权/免责声明）移除
        8. 相邻段落模糊去重
        9. 空页面过滤

    参数：
        state (RAGIngestState): 共享状态，必需字段：
            - parsed_content (list[Document]): 解析后的 Document 列表。
            - stats (dict): 上游统计容器（可选，本节点会增量更新）。
        runtime (Runtime[ContextSchema]): LangGraph 运行时。

    返回值：
        dict[str, Any]:
            - 成功：{"preprocessed_docs": list[Document], "stats": dict}。
            - 空输入：{"error": str, "done": True}。

    设计理由：
        - 管道式架构遵循单一职责原则：parse 负责提取，preprocess 负责清洗，
          chunk 负责切分，各司其职。
        - 跨页分析（页眉页脚检测）在此节点完成，因为它需要所有页面的
          全局视图，而单文本清洗函数（preprocess_text）没有此能力。
        - 清洗统计信息通过 stats 传递到下游，便于在最终存储时写入
          清洗日志，支持后续质量审计和参数调优。
    """
    # ---------- 获取上游输出：解析后的 Document 列表 ----------
    docs = state.get("parsed_content", [])

    writer = get_stream_writer()

    if not docs:
        writer({
            "type": "ingest:error",
            "stage": "preprocess",
            "message": "No parsed content to preprocess",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No parsed content to preprocess", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "preprocess",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 12,
        "timestamp": time.time(),
    })

    logger.info(f"[preprocess] 开始去噪，共 {len(docs)} 页...")

    # ---------- 预处理前预估（日志用，不影响清洗逻辑）----------
    savings = estimate_preprocess_savings(docs)
    logger.info(
        f"[preprocess] 预估噪声比例: {savings['estimated_noise_ratio']:.1%}, "
        f"预计节省 Embedding 调用 ~{savings['estimated_embedding_savings']} 次"
    )

    # ---------- 核心操作：执行九步清洗管道 ----------
    cleaned_docs, preprocess_stats = preprocess_pages(docs)

    # ---------- 增量更新统计信息 ----------
    stats = state.get("stats", {})
    stats["preprocess_stats"] = preprocess_stats
    stats["preprocess_removed_chars"] = preprocess_stats.get("removed_chars", 0)
    stats["preprocess_removed_pages"] = preprocess_stats.get("removed_pages", 0)

    logger.info(
        f"[preprocess] 去噪完成: {len(cleaned_docs)} 页保留 "
        f"(移除 {preprocess_stats['removed_pages']} 空页), "
        f"移除 {preprocess_stats['removed_chars']} 个噪声字符"
    )
    writer({
        "type": "ingest:stage",
        "stage": "preprocess",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 25,
        "cleaned_pages": len(cleaned_docs),
        "timestamp": time.time(),
    })
    return {"preprocessed_docs": cleaned_docs, "stats": stats}
