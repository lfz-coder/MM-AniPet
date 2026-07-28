"""
元数据丰富节点 —— RAG 文档摄入流水线第三阶段。

角色定位：
    接收上游 chunk_doc_node 输出的语义块（LangChain Document 列表），
    为每个 chunk 注入增强元数据：结构上下文、位置信息、相邻块引用、
    关键词提取和文档摘要等。增强后的元数据显著提升向量检索的召回精度
    和 LLM 生成答案的上下文完整性。

流水线阶段（8 阶段）：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）→ 后置校验（Validate）
    → 向量嵌入（Embed）→ Redis + PostgreSQL 双写存储（Store）

设计理念（"固定中粒度 + 元数据增强" 模式的核心环节）：
    Chunk 本身保持中粒度（500-800 Token），不膨胀体积；
    通过元数据补全 chunk 自身无法携带的上下文信息：
    - 结构上下文（heading_context）：chunk 属于文档的哪个章节
    - 位置上下文（position）：chunk 在文档中的位置（第 N 块/共 M 块）
    - 相邻上下文（adjacent）：前后 chunk 的首句（跨块语义桥接）
    - 关键词（keywords）：chunk 的关键术语（增强稀疏检索）
    - 文档上下文（document_title/source_file）：来源信息

输入：
    - state.chunks: 分块节点输出的 LangChain Document 列表（list[Document]）。
    - state.stats: 上游统计容器。

输出：
    - chunks: 增强后的 Document 列表（page_content 不变，metadata 增强）。
    - error（空输入）：错误描述，同时设置 done=True。
"""

import hashlib
import logging
import re
import time
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState

logger = logging.getLogger(__name__)

# 中文停用词（高频无意义词，关键词提取时过滤）
_STOP_WORDS: set[str] = {
    "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一",
    "一个", "上", "也", "很", "到", "说", "要", "去", "你", "会", "着",
    "没有", "看", "好", "自己", "这", "他", "她", "它", "们", "那", "些",
    "所", "为", "所以", "因为", "但是", "然而", "而且", "或者", "如果",
    "虽然", "可以", "这个", "那个", "这里", "那里", "什么", "怎么", "怎样",
    "如何", "为什么", "吗", "呢", "吧", "啊", "哦", "嗯",
    # 英文停用词
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "can", "shall", "to", "of", "in", "for",
    "on", "with", "at", "by", "from", "as", "into", "through", "during",
    "before", "after", "above", "below", "between", "under", "again",
    "further", "then", "once", "here", "there", "when", "where", "why",
    "how", "all", "both", "each", "few", "more", "most", "other", "some",
    "such", "no", "nor", "not", "only", "own", "same", "so", "than",
    "too", "very", "just", "it", "its", "and", "but", "or", "if",
    "this", "that", "these", "those",
}

# 关键词提取：每 chunk 最多提取的关键词数
_MAX_KEYWORDS = 8
# 关键词最小长度（字符）
_MIN_KEYWORD_LENGTH = 2


async def enrich_chunk_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    为每个语义块注入增强元数据（Phase 2：完整实现）。

    增强内容（5 个维度）：
        1. 结构上下文：统一 heading_path → heading_context（章节归属）
        2. 位置上下文：chunk_index / total_chunks（相对位置）
        3. 相邻上下文：prev_sentence / next_sentence（跨块语义桥接）
        4. 关键词提取：keywords（高频术语，增强稀疏检索）
        5. 文档上下文：document_title / source_file（来源溯源）

    全部增强均基于规则和统计（无 LLM 调用），零额外成本。

    参数：
        state (RAGIngestState): 共享状态，必需字段 chunks（list[Document]）。
        runtime (Runtime[ContextSchema]): LangGraph 运行时。

    返回值：
        dict[str, Any]:
            - 成功：{"chunks": list[Document]} —— 增强后的 chunk 列表。
            - 空输入：{"error": str, "done": True}。
    """
    # ---------- 获取上游输出 ----------
    chunks = state.get("chunks", [])
    if not chunks:
        return {"error": "No chunks to enrich", "done": True}

    writer = get_stream_writer()
    writer({
        "type": "ingest:stage",
        "stage": "enrich",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", ""),
        "progress_pct": 50,
        "timestamp": time.time(),
    })

    total = len(chunks)
    logger.info(f"[enrich] 开始增强 {total} 个语义块的元数据...")

    # ---------- 逐块增强 ----------
    for i, chunk in enumerate(chunks):
        content = chunk.page_content
        meta = chunk.metadata

        # ---- 维度 1：结构上下文 ----
        # 优先使用 chunker 已写入的 heading_path，补充为完整的 heading_context
        existing_heading = meta.get("heading_path", "")
        if existing_heading:
            meta["heading_context"] = existing_heading
        else:
            # chunker 没有写入 → 从 page_content 推断
            meta["heading_context"] = _infer_heading_from_content(content)

        # ---- 维度 2：位置上下文 ----
        meta["chunk_position"] = i + 1
        meta["chunk_total"] = total

        # ---- 维度 3：相邻上下文（跨块桥接）----
        if i > 0:
            prev_content = chunks[i - 1].page_content
            meta["prev_chunk_preview"] = _extract_first_sentence(prev_content, max_len=80)
        if i < total - 1:
            next_content = chunks[i + 1].page_content
            meta["next_chunk_preview"] = _extract_first_sentence(next_content, max_len=80)

        # ---- 维度 4：关键词提取 ----
        meta["keywords"] = _extract_keywords(content, _MAX_KEYWORDS)

        # ---- 维度 6：稳定锚点 ID（v2 新增）----
        # 基于 heading_context + page + 段落编号生成稳定锚点
        # 文档小幅修改时，同名锚点的 chunk 可跨版本匹配
        heading = meta.get("heading_context", meta.get("heading_path", ""))
        page = meta.get("page", 0)

        # 尝试识别段落/章节编号（如 "3.1.2" / "第X条" / "1-1"）
        para_match = re.search(
            r'(?:^|\n)\s*(?:第[一二三四五六七八九十\d]+[章节条]|'
            r'\d+[\.\-\、]\d+(?:[\.\-\、]\d+)*)\s*',
            content
        )
        para_id = para_match.group(0).strip() if para_match else f"p{i}"

        anchor_seed = f"{heading}|{page}|{para_id}"
        anchor_id = hashlib.md5(anchor_seed.encode()).hexdigest()[:12]
        meta["anchor_id"] = anchor_id

        # ---- 维度 5：文档上下文（从已有 metadata 整理）----
        meta["document_title"] = meta.get("title", meta.get("source_file", "未知文档"))

    # ---- 统计 ----
    stats = state.get("stats", {})
    stats["enriched_chunks"] = total
    avg_keywords = sum(len(c.metadata.get("keywords", [])) for c in chunks) / max(total, 1)
    stats["avg_keywords_per_chunk"] = round(avg_keywords, 1)

    logger.info(
        f"[enrich] 增强完成: {total} chunks, "
        f"平均 {avg_keywords:.1f} 关键词/chunk"
    )

    writer({
        "type": "ingest:stage",
        "stage": "enrich",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", ""),
        "progress_pct": 62,
        "avg_keywords": avg_keywords,
        "chunk_count": total,
        "timestamp": time.time(),
    })

    return {"chunks": chunks}


# ============================================================================
# 增强辅助函数
# ============================================================================

def _extract_first_sentence(text: str, max_len: int = 80) -> str:
    """
    提取文本的第一句话（作为相邻 chunk 的预览）。

    按优先级匹配句子边界：
        1. 中文句末标点（。！？）
        2. 英文句末标点 + 空格（. ! ? ）
        3. 换行符
        4. 截断到 max_len

    参数：
        text: 完整文本。
        max_len: 最大返回长度（字符）。

    返回值：
        str: 第一句话（截断到 max_len）。
    """
    if not text:
        return ""

    # 尝试在中文句末截断
    for ch in "。！？":
        idx = text.find(ch)
        if 0 < idx < max_len:
            return text[:idx + 1]

    # 尝试在英文句末截断
    for ch in [". ", "! ", "? "]:
        idx = text.find(ch)
        if 0 < idx < max_len:
            return text[:idx + 1]

    # 尝试在换行处截断
    idx = text.find("\n")
    if 0 < idx < max_len:
        return text[:idx]

    # 兜底截断
    return text[:max_len] + ("..." if len(text) > max_len else "")


def _extract_keywords(text: str, max_keywords: int = 8) -> list[str]:
    """
    从文本中提取关键词（基于词频统计 + 停用词过滤）。

    算法：
        1. 用正则分割中英文词汇（中文逐字组合，英文按空格分词）
        2. 过滤停用词和短词
        3. 按词频降序排列
        4. 取 Top-N 作为关键词

    注意：这是轻量级的规则提取，准确度不如 LLM/Jieba 分词，
    但零成本、零延迟，适合作为碎片检索的增强信号。

    参数：
        text: chunk 文本内容。
        max_keywords: 最多返回的关键词数。

    返回值：
        list[str]: 关键词列表（按重要性降序）。
    """
    if not text:
        return []

    # 提取中文词（2-4 字组合）和英文词
    words: list[str] = []

    # 英文词（连续字母）
    english_words = re.findall(r"[a-zA-Z]{2,}", text)
    words.extend(w.lower() for w in english_words)

    # 中文词（连续 CJK 字符的 2-4 字滑动窗口）
    cjk_chars = re.findall(r"[一-鿿㐀-䶿]", text)
    for window_size in (4, 3, 2):  # 优先长词
        for i in range(len(cjk_chars) - window_size + 1):
            words.append("".join(cjk_chars[i:i + window_size]))

    # 数字+单位组合（如 "8GB", "4核"）
    unit_words = re.findall(r"\d+[A-Za-z一-鿿]+", text)
    words.extend(unit_words)

    # 计数
    from collections import Counter
    word_counts = Counter(words)

    # 过滤：去除停用词 + 短词
    filtered = [
        (w, c) for w, c in word_counts.items()
        if w.lower() not in _STOP_WORDS
        and len(w) >= _MIN_KEYWORD_LENGTH
        and not w.isdigit()
    ]

    # 按频率降序，取 Top-N
    filtered.sort(key=lambda x: x[1], reverse=True)
    return [w for w, _ in filtered[:max_keywords]]


def _infer_heading_from_content(text: str) -> str:
    """
    从 page_content 中推断标题上下文（当 chunker 未写入 heading_path 时使用）。

    扫描文本前 3 行，检测 Markdown 标题或明显的大标题模式。

    参数：
        text: chunk 文本内容。

    返回值：
        str: 推断的标题上下文，若无则返回空字符串。
    """
    if not text:
        return ""

    lines = text.strip().split("\n")[:3]  # 只看前 3 行

    headings = []
    for line in lines:
        line = line.strip()
        # Markdown 标题
        if re.match(r"^#{1,6}\s+", line):
            headings.append(re.sub(r"^#{1,6}\s+", "", line))
        # 全行都是 CJK/字母且长度适中（20-80 字），可能是标题
        elif 5 <= len(line) <= 80 and re.match(r"^[一-鿿\w\s\d]+$", line):
            if not any(kw in line for kw in ("是", "的", "在", "和", "了")):
                headings.append(line)

    return " > ".join(headings) if headings else ""
