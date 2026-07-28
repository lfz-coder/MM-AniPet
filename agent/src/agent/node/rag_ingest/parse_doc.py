"""
文档解析节点 —— RAG 文档摄入流水线第一阶段。

角色定位：
    作为 Agent 架构中 RAG（检索增强生成）文档摄入流水线的入口节点，
    负责识别输入源类型（本地文件路径或远程 URL），调用对应的解析器
    将原始文档拆分为带页码的文本页面列表，供下游分块节点消费。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

输入：
    - state.source_paths: 文件路径或 URL 列表。
    - runtime: LangGraph Runtime，提供共享上下文（ContextSchema）。

输出：
    - parsed_content: list[dict]，每个字典包含 page_number/content 等字段。
    - doc_type: 文件类型标识，如 "pdf"、"markdown"、"html" 等。
    - stats: 统计信息字典，含 total_chunks/total_tokens/file_count/title/file_hash 等。
    - error（异常路径）: 错误描述字符串，同时设置 done=True 终止流水线。
"""

import asyncio
import logging
import time
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.rag.parser import parse_file, parse_url

logger = logging.getLogger(__name__)


async def parse_doc_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    解析一个或多个源路径（本地文件或远程 URL），输出统一页面列表。

    功能目的：
        遍历 source_paths 中的每个路径，根据协议前缀（http:// / https://）
        路由到 URL 解析器或本地文件解析器。将所有解析出的页面合并到一个
        扁平列表中，同时提取文档类型、标题和文件哈希等元信息。

    参数：
        state (RAGIngestState): RAG 摄入流水线的共享状态对象，
            至少包含 source_paths（list[str]）字段。
        runtime (Runtime[ContextSchema]): LangGraph 运行时，提供 LLM 配置、
            日志器等共享资源。

    返回值：
        dict[str, Any]:
            - 成功路径：{"parsed_content": list[dict], "doc_type": str,
                         "stats": dict}。
            - 早期失败（空输入）：{"error": str, "done": True}。
            - 全部解析失败：{"error": str, "done": True}。

    设计理由：
        - 支持多源输入（多文件/URL），一次运行即可摄入多个文档。
        - 异常不中断循环：单个路径解析失败时记录错误继续处理其余，
          只有全部路径均失败时才终止流水线（done=True），实现优雅降级。
        - stats 中预置 total_chunks=0, total_tokens=0，为下游分块节点
          提供可增量更新的统计容器。
    """
    # ---------- 前置校验：必须有源路径 ----------
    paths = state.get("source_paths", [])

    writer = get_stream_writer()

    if not paths:
        # 空输入 → 立即终止流水线，避免无意义的空运行
        writer({
            "type": "ingest:error",
            "stage": "parse",
            "message": "No source paths provided",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No source paths provided", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "parse",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 0,
        "timestamp": time.time(),
    })

    logger.info(f"[parse] 开始解析 {len(paths)} 个源路径: {paths}")

    from langchain_core.documents import Document

    all_docs: list[Document] = []  # 所有解析出的 Document（跨多源合并）
    errors: list[str] = []      # 单路径解析失败时收集的错误信息
    doc_type = ""               # 文档类型，如 "pdf" / "markdown" / "html"
    title = ""                  # 文档标题（取最后一个成功解析的结果）
    file_hash = ""              # 文件内容哈希，用于去重和缓存校验

    # ---------- 按路径逐一解析 ----------
    for path in paths:
        try:
            # 路由决策：根据传输协议前缀选择解析器
            if path.startswith(("http://", "https://")):
                # HTTP/HTTPS URL → 异步网络解析（fetch + 提取纯文本）
                result = await parse_url(path)
                doc_type = result["file_type"]
                title = result["title"]
                file_hash = result["file_hash"]
                all_docs.extend(result["documents"])
            else:
                # 本地文件路径 → 同步文件解析（根据扩展名选择适配器）
                # 使用 to_thread 将同步 I/O + PDF 解析（fitz/pdfplumber）
                # 卸载到线程池，避免阻塞 ASGI 事件循环
                result = await asyncio.to_thread(parse_file, path)
                doc_type = result["file_type"]
                title = result["title"]
                file_hash = result["file_hash"]
                all_docs.extend(result["documents"])
        except Exception as e:
            # 单路径降级：捕获异常并记录，不阻塞其他路径的处理
            errors.append(f"{path}: {e}")

    # ---------- 全失败检查 ----------
    if not all_docs:
        # 所有路径均解析失败 → 无法继续流水线，终止并返回错误摘要
        writer({
            "type": "ingest:error",
            "stage": "parse",
            "message": "; ".join(errors),
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "; ".join(errors), "done": True}

    # ---------- 正常返回：传递解析结果给下游 ----------
    logger.info(
        f"[parse] 解析完成: {len(all_docs)} 页, "
        f"类型={doc_type}, 标题={title}, "
        f"部分失败={len(errors)}"
    )
    writer({
        "type": "ingest:stage",
        "stage": "parse",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 12,
        "doc_count": len(all_docs),
        "file_type": doc_type,
        "timestamp": time.time(),
    })
    return {
        "parsed_content": all_docs,   # 合并后的页面列表 → 分块节点
        "doc_type": doc_type,          # 文档类型 → 存储节点用于分类索引
        "stats": {
            "total_chunks": 0,         # 预置为 0，由 chunk_doc_node 填充
            "total_tokens": 0,         # 预置为 0，由 chunk_doc_node 填充
            "file_count": len(paths),  # 源路径数量，用于统计展示
            "errors": errors,          # 部分失败的详情（空列表 = 全部成功）
            "title": title,            # 文档标题 → 存储节点的元数据
            "file_hash": file_hash,    # 内容哈希 → 去重与缓存
            "file_path": paths[0],     # 主文件路径 → 存储节点的主键
        },
    }
