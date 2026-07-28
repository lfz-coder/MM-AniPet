"""
语义重叠窗口节点 —— RAG 文档摄入流水线第四阶段。

角色定位：
    接收上游 chunk_doc_node 产出的无重叠语义块列表，为相邻 chunk 之间
    注入语义完整的重叠窗口文本，确保跨块上下文连贯，避免切分边界破坏
    完整知识点。

流水线阶段：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 向量嵌入（Embed）
    → Redis + PostgreSQL 双写存储（Store）

核心原理：
    相邻 Chunk 之间预留 10%~20% 的重复文本（约 50~200 Token）。
    重叠比例严格遵循行业标准：
        - 小粒度文档（200-500 Token）：10% ← 内容精简，过多冗余
        - 中粒度文档（500-1000 Token）：15% ← 语义连贯与成本的最佳平衡 ⭐
        - 大粒度文档（1000-2000 Token）：20% ← 长文本断裂风险高，需更高补偿

    与旧版粗暴截取的区别：
        旧版：取上一个 chunk 末尾 N 字符 → 可能在句子中间截断
        新版：在语义边界（句号/段落）处开始重叠 → 保证重叠区是完整语义单元

输入：
    - state.chunks: 分块节点输出的无重叠 Document 列表（list[Document]）。
    - state.stats: 上游统计容器（含 strategy_overlap 等策略参数）。

输出：
    - chunks: 添加语义重叠后的 Document 列表。
    - error（空输入）：错误描述，同时设置 done=True。
"""

import logging
import time
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState

logger = logging.getLogger(__name__)

# 重叠比例行业标准（用于校验和告警）
MIN_OVERLAP_RATIO = 0.10   # 最低 10%
MAX_OVERLAP_RATIO = 0.20   # 最高 20%


async def overlap_chunk_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    为相邻语义块注入语义完整的重叠窗口。

    功能目的：
        1. 根据策略配置的 overlap 参数，在相邻 chunk 间创建重叠区
        2. 在自然语义边界（句子/段落结尾）处开始重叠，确保重叠区语义完整
        3. 校验重叠比例是否在 10%-20% 行业标准区间内，异常时告警
        4. 代码块不参与重叠（代码结构不应被重复）

    算法（语义边界感知重叠）：
        1. 从上游 stat中获得 chunk_size 和 overlap 参数
        2. 对每对相邻 chunk（N, N+1）：
           a. 从 chunk N 末尾取 overlap * 2 作为候选区
           b. 在候选区内搜索最近的语义边界（。！？\n）
           c. 从语义边界处截取重叠文本
           d. 将重叠文本注入 chunk N+1 的开头（前导上下文）
        3. 校验重叠比例，超出 10-20% 时记录告警日志
        4. 将实际使用的 overlap token 数写入每个 chunk 的 metadata

    参数：
        state (RAGIngestState): 共享状态，必需字段：
            - chunks (list[Document]): 无重叠的语义块列表。
            - stats (dict): 含 strategy_chunk_size / strategy_overlap 等参数。
        runtime (Runtime[ContextSchema]): LangGraph 运行时。

    返回值：
        dict[str, Any]:
            - 成功：{"chunks": list[Document]} —— 添加重叠后的 chunk 列表。
            - 空输入或单 chunk：直接透传，不添加重叠。
    """
    # ---------- 获取上游输出 ----------
    chunks = state.get("chunks", [])

    writer = get_stream_writer()

    if not chunks:
        writer({
            "type": "ingest:error",
            "stage": "overlap",
            "message": "No chunks to overlap",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No chunks to overlap", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "overlap",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 38,
        "timestamp": time.time(),
    })

    if len(chunks) == 1:
        # 单 chunk → 无相邻块，无需重叠
        logger.info("[overlap] 仅 1 个 chunk，跳过重叠")
        writer({
            "type": "ingest:stage",
            "stage": "overlap",
            "status": "completed",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "progress_pct": 50,
            "overlap_ratio": 0.0,
            "timestamp": time.time(),
        })
        return {"chunks": chunks}

    # ---------- 从 stats 获取策略参数 ----------
    stats = state.get("stats", {})
    chunk_size = stats.get("strategy_chunk_size", 512)
    overlap = stats.get("strategy_overlap", 128)

    # ---------- 校验重叠比例 ----------
    overlap_ratio = overlap / chunk_size if chunk_size > 0 else 0
    if overlap_ratio < MIN_OVERLAP_RATIO:
        logger.warning(
            f"[overlap] 重叠比例过低: {overlap_ratio:.1%} < {MIN_OVERLAP_RATIO:.0%}，"
            f"可能导致跨块语义断裂"
        )
    elif overlap_ratio > MAX_OVERLAP_RATIO:
        logger.warning(
            f"[overlap] 重叠比例过高: {overlap_ratio:.1%} > {MAX_OVERLAP_RATIO:.0%}，"
            f"信息冗余增加存储成本"
        )
    else:
        logger.info(
            f"[overlap] 重叠比例: {overlap_ratio:.1%} "
            f"({overlap}/{chunk_size} token) ✓ 行业标准区间"
        )

    # ---------- 核心操作：为相邻 chunk 注入语义重叠 ----------
    enriched_chunks = _apply_semantic_overlap(chunks, overlap)

    # ---------- 更新统计 ----------
    total_overlap_chars = 0
    for c in enriched_chunks:
        total_overlap_chars += c.metadata.get("overlap_chars", 0)

    stats["overlap_ratio"] = round(overlap_ratio, 3)
    stats["total_overlap_chars"] = total_overlap_chars
    stats["overlapped_chunks"] = len(enriched_chunks)

    logger.info(
        f"[overlap] 完成: {len(enriched_chunks)} chunks, "
        f"重叠比例 {overlap_ratio:.1%}, 总重叠 {total_overlap_chars} 字符"
    )
    writer({
        "type": "ingest:stage",
        "stage": "overlap",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 50,
        "overlap_ratio": round(overlap_ratio, 3),
        "timestamp": time.time(),
    })
    return {"chunks": enriched_chunks, "stats": stats}


# ============================================================================
# 语义重叠核心算法
# ============================================================================

def _apply_semantic_overlap(
    chunks: list[Any], overlap_tokens: int,
) -> list[Any]:
    """
    为 chunk 列表注入语义边界感知的重叠窗口。

    每个 chunk（除第一个外）的开头会被注入前一个 chunk 末尾的重叠文本。
    重叠文本在语义边界处截取，确保是一个完整的句子/段落片段。

    算法细节：
        1. 不修改第一个 chunk（它没有"上一个"）
        2. 对 chunk i（i ≥ 1）：
           a. 取 chunk[i-1] 的 page_content 末尾 overlap_chars * 2 作为候选区
           b. 在候选区内从右向左搜索语义边界（。！？后 / .!?后 / 换行）
           c. 从边界处截取重叠文本
           d. 将 overlap_text + "\n\n" + chunk[i].page_content 合并为新 content
        3. 代码块（chunk_type="code"）不参与重叠

    参数：
        chunks: chunk 对象列表（LangChain Document 或 dict）。
        overlap_tokens: 重叠窗口大小（Token 数）。内部按 CHARS_PER_TOKEN=2 转换为字符数。

    返回值：
        list: 注入重叠后的 chunk 列表。
    """
    from src.agent.rag.chunker import CHARS_PER_TOKEN

    overlap_chars = overlap_tokens * CHARS_PER_TOKEN
    if len(chunks) <= 1 or overlap_chars <= 0:
        return chunks

    result = [chunks[0]]  # 第一个 chunk 不变

    for i in range(1, len(chunks)):
        prev = chunks[i - 1]
        current = chunks[i]

        prev_content = _get_content(prev)
        current_content = _get_content(current)

        # 代码块跳过重叠
        if _get_chunk_type(prev) == "code" or _get_chunk_type(current) == "code":
            result.append(current)
            continue

        # ---- 提取语义边界感知的重叠文本 ----
        overlap_text = _extract_overlap_at_boundary(prev_content, overlap_chars)

        if overlap_text and overlap_text.strip():
            # 注入重叠文本到当前 chunk 开头
            new_content = overlap_text + "\n\n" + current_content
            # 更新对象
            updated = _set_content(current, new_content)
            _set_metadata(updated, "overlap_chars", len(overlap_text))
            _set_metadata(updated, "overlap_tokens", len(overlap_text) // CHARS_PER_TOKEN)
            _set_metadata(updated, "has_overlap", True)
            result.append(updated)
        else:
            # 无有效重叠文本 → 不注入
            _set_metadata(current, "has_overlap", False)
            result.append(current)

    return result


def _extract_overlap_at_boundary(prev_content: str, max_overlap_chars: int) -> str:
    """
    从前一个 chunk 末尾提取语义边界感知的重叠文本。

    搜索范围：prev_content 末尾 max_overlap_chars * 2 字符。
    在该范围内从右向左搜索最近的语义边界，从边界处截取到末尾作为重叠文本。

    语义边界搜索优先级：
        1. 中文句末标点（。！？；）后 → 保证中文句子完整
        2. 英文句末标点（. ! ?）+ 空格后 → 保证英文句子完整
        3. 中文子句标点（，：）后 → 保证子句完整
        4. 换行符后 → 保证段落完整
        5. 退化为末尾 max_overlap_chars 字符

    参数：
        prev_content: 前一个 chunk 的完整 page_content。
        max_overlap_chars: 最大重叠字符数。

    返回值：
        str: 语义边界感知的重叠文本。
    """
    if not prev_content:
        return ""

    # 候选搜索范围：末尾 max_overlap_chars * 2（留足空间找到语义边界）
    search_start = max(0, len(prev_content) - max_overlap_chars * 2)
    candidate = prev_content[search_start:]

    # 在候选区内从右向左搜索
    boundary = _find_best_boundary(candidate)

    if boundary >= 0:
        overlap = candidate[boundary:]
    else:
        # 无合适边界 → 退化为末尾截取
        overlap = prev_content[-max_overlap_chars:]

    # 限制最终重叠文本不超过 max_overlap_chars
    if len(overlap) > max_overlap_chars:
        # 再次在 overlap 内部搜索边界来截断
        boundary2 = _find_best_boundary(overlap[-max_overlap_chars:])
        if boundary2 >= 0:
            overlap = overlap[-max_overlap_chars:][boundary2:]
        else:
            overlap = overlap[-max_overlap_chars:]

    return overlap


def _find_best_boundary(text: str) -> int:
    """
    在文本中从右向左搜索最佳语义边界。

    优先级：
        1. 中文句末标点（。！？；）→ 返回标点后一位
        2. 英文句末（. ! ? 后跟空格/换行/末尾）→ 返回标点后一位
        3. 中文子句标点（，：）→ 返回标点后一位
        4. 换行符 → 返回换行后一位
        5. 未找到 → 返回 -1

    参数：
        text: 待搜索的文本。

    返回值：
        int: 边界位置（边界字符后一位的索引），未找到返回 -1。
    """
    # 优先级 1：中文句末
    for i in range(len(text) - 1, -1, -1):
        if text[i] in "。！？；":
            return i + 1

    # 优先级 2：英文句末（后跟空格/换行/字符串末尾）
    for i in range(len(text) - 1, -1, -1):
        if text[i] in ".!?":
            if i + 1 >= len(text) or text[i + 1] in " \n\t":
                return i + 1

    # 优先级 3：中文子句标点
    for i in range(len(text) - 1, -1, -1):
        if text[i] in "，：":
            return i + 1

    # 优先级 4：换行符
    for i in range(len(text) - 1, -1, -1):
        if text[i] == "\n":
            return i + 1

    return -1


# ============================================================================
# 兼容层：统一 LangChain Document 和 dict 的操作
# ============================================================================

def _get_content(obj: Any) -> str:
    """获取 chunk 的文本内容（兼容 Document 和 dict）。"""
    if hasattr(obj, "page_content"):
        return obj.page_content
    if isinstance(obj, dict):
        return obj.get("content", "")
    return ""


def _get_chunk_type(obj: Any) -> str:
    """获取 chunk 的类型标记。"""
    if hasattr(obj, "metadata"):
        return obj.metadata.get("chunk_type", "text")
    if isinstance(obj, dict):
        return obj.get("chunk_type", "text")
    return "text"


def _set_content(obj: Any, new_content: str) -> Any:
    """设置 chunk 的文本内容并更新 token_count（返回修改后的对象）。"""
    from src.agent.rag.chunker import CHARS_PER_TOKEN

    if hasattr(obj, "page_content"):
        obj.page_content = new_content
        obj.metadata["token_count"] = len(new_content) // CHARS_PER_TOKEN
        return obj
    if isinstance(obj, dict):
        obj["content"] = new_content
        obj["token_count"] = len(new_content) // CHARS_PER_TOKEN
        return obj
    return obj


def _set_metadata(obj: Any, key: str, value: Any) -> None:
    """设置 chunk 的 metadata 字段。"""
    if hasattr(obj, "metadata") and isinstance(obj.metadata, dict):
        obj.metadata[key] = value
    elif isinstance(obj, dict):
        obj[key] = value
