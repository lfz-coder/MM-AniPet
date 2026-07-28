"""
Chunk 后置校验与过滤节点 —— RAG 文档摄入流水线第六阶段。

角色定位：
    在语义块存入向量库前的最后一道质量关卡。接收上游 enrich_chunk_node
    输出的增强 Document 列表，执行多维质量校验，过滤无效块、标记可疑块、
    统计质量指标。确保进入向量库的每个 Chunk 都是有效的知识单元。

流水线阶段：
    文档解析（Parse）→ 预处理去噪（Preprocess）→ 语义分块（Chunk）
    → 语义重叠（Overlap）→ 元数据丰富（Enrich）
    → 后置校验（Validate）→ 向量嵌入（Embed）→ 存储（Store）

校验维度（6 项）：
    1. 空内容检测       → 直接移除
    2. 最小长度校验     → token_count < 50 → 移除
    3. 噪声残留检测     → 乱码占比过高 → 移除
    4. 语义断裂检测     → 开头/结尾在句子中间 → 标记（不移除）
    5. 重复内容检测     → 相邻 chunk 高度相似 → 标记
    6. 最大长度校验     → 超出 chunk_size 过多 → 标记告警

质量评分（0-100）：
    起始 100 分，每命中一项缺陷扣分：
    - 语义断裂开头   : -15
    - 语义断裂结尾   : -15
    - 长度超标       : -10
    - 相邻重复       : -20
    - 噪声/空/过短   : 直接移除（不评分）
"""

import logging
import re
import time
from difflib import SequenceMatcher
from typing import Any

from langgraph.config import get_stream_writer

from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 校验阈值常量
# ---------------------------------------------------------------------------

MIN_TOKEN_COUNT = 50            # 最小 Token 数（行业标准底线）
MAX_NOISE_CHAR_RATIO = 0.40     # 噪声字符占比超过此值 → 移除
MAX_DUPLICATE_SIMILARITY = 0.90 # 相邻 chunk 相似度超过此值 → 标记为重复
MAX_LENGTH_OVERSIZE_RATIO = 1.5 # chunk 超出策略 chunk_size 的比例阈值


async def validate_chunk_node(
    state: RAGIngestState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """
    对增强后的语义块执行多维质量校验，过滤无效块。

    参数：
        state (RAGIngestState): 共享状态，必需字段 chunks（list[Document]）。
        runtime (Runtime[ContextSchema]): LangGraph 运行时。

    返回值：
        dict[str, Any]:
            - 成功：{"chunks": list[Document], "stats": dict}。
            - 空输入/全部无效：{"error": str, "done": True}。
    """
    chunks = state.get("chunks", [])

    writer = get_stream_writer()

    if not chunks:
        writer({
            "type": "ingest:error",
            "stage": "validate",
            "message": "No chunks to validate",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {"error": "No chunks to validate", "done": True}

    writer({
        "type": "ingest:stage",
        "stage": "validate",
        "status": "running",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 62,
        "timestamp": time.time(),
    })

    total = len(chunks)
    logger.info(f"[validate] 开始校验 {total} 个 chunk...")

    kept: list[Any] = []
    removed_count = 0
    warned_count = 0
    removed_reasons: dict[str, int] = {}

    for chunk in chunks:
        content = _get_text(chunk)
        token_count = _get_token_count(chunk)

        # ===== 硬过滤（确定性规则，直接移除）=====

        # 规则 1：空内容
        if not content or not content.strip():
            removed_count += 1
            removed_reasons["empty"] = removed_reasons.get("empty", 0) + 1
            continue

        # 规则 2：低于最小 Token 数（50）
        if token_count < MIN_TOKEN_COUNT:
            removed_count += 1
            removed_reasons["too_short"] = removed_reasons.get("too_short", 0) + 1
            continue

        # 规则 3：噪声残留
        noise_ratio = _calculate_noise_ratio(content)
        if noise_ratio > MAX_NOISE_CHAR_RATIO:
            removed_count += 1
            removed_reasons["noise"] = removed_reasons.get("noise", 0) + 1
            continue

        # ===== 软标记（保留但记录缺陷）=====
        quality_score = 100

        if _starts_mid_sentence(content):
            quality_score -= 15
            _set_meta(chunk, "semantic_break_start", True)
            warned_count += 1

        if _ends_mid_sentence(content):
            quality_score -= 15
            _set_meta(chunk, "semantic_break_end", True)
            warned_count += 1

        strategy_size = _get_meta(chunk, "strategy_chunk_size", 512)
        if token_count > strategy_size * MAX_LENGTH_OVERSIZE_RATIO:
            quality_score -= 10
            _set_meta(chunk, "oversized", True)
            warned_count += 1

        if kept and _is_near_duplicate(_get_text(kept[-1]), content):
            quality_score -= 20
            _set_meta(chunk, "near_duplicate_of_prev", True)
            warned_count += 1

        _set_meta(chunk, "quality_score", max(0, quality_score))
        _set_meta(chunk, "validated", True)
        kept.append(chunk)

    if not kept:
        writer({
            "type": "ingest:error",
            "stage": "validate",
            "message": f"All {total} chunks failed validation: {removed_reasons}",
            "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
            "timestamp": time.time(),
        })
        return {
            "error": f"All {total} chunks failed validation: {removed_reasons}",
            "done": True,
        }

    stats = state.get("stats", {})
    scores = [_get_meta(c, "quality_score", 100) for c in kept]
    stats["validation_stats"] = {
        "total_input": total,
        "kept": len(kept),
        "removed": removed_count,
        "removed_reasons": removed_reasons,
        "flagged_for_review": warned_count,
        "avg_quality_score": round(sum(scores) / len(kept), 1),
    }

    logger.info(
        f"[validate] {len(kept)}/{total} 通过 "
        f"(移除 {removed_count}: {removed_reasons}), "
        f"平均质量 {stats['validation_stats']['avg_quality_score']} 分"
    )
    writer({
        "type": "ingest:stage",
        "stage": "validate",
        "status": "completed",
        "doc_path": state.get("stats", {}).get("file_path", state.get("source_paths", [""])[0]),
        "progress_pct": 75,
        "kept": stats["validation_stats"]["kept"],
        "removed": stats["validation_stats"]["removed"],
        "avg_quality": stats["validation_stats"]["avg_quality_score"],
        "timestamp": time.time(),
    })
    return {"chunks": kept, "stats": stats}


# ============================================================================
# 校验检测函数
# ============================================================================

def _calculate_noise_ratio(text: str) -> float:
    """
    计算文本中噪声字符的占比 [0.0, 1.0]。
    噪声 = 替换字符 U+FFFD + 私有区 U+E000-F8FF + 连续重复标点。
    """
    if not text:
        return 1.0
    total = len(text)
    noise_count = 0
    for ch in text:
        cp = ord(ch)
        if cp == 0xFFFD:
            noise_count += 1
        elif 0xE000 <= cp <= 0xF8FF:
            noise_count += 1
    # 连续重复标点
    repeat_noise = len(re.findall(r"([^\w\s])\1{4,}", text)) * 5
    noise_count += repeat_noise
    return min(1.0, noise_count / total)


def _starts_mid_sentence(text: str) -> bool:
    """
    判断 chunk 是否在句子中间开始。
    正常开头：大写字母、CJK字符、数字、标题标记
    异常开头：小写ASCII字母、逗号、分号、句末标点
    """
    if not text or not text.strip():
        return False
    ch = text.strip()[0]
    cp = ord(ch)

    # 正常开头
    if ch.isupper() or ch.isdigit():
        return False
    if 0x4E00 <= cp <= 0x9FFF:  # CJK 表意文字
        return False
    if ch in "#*>-":  # 标题/列表标记
        return False
    if cp in (0x2018, 0x2019, 0x201C, 0x201D):  # 花引号
        return False
    if ch in ('(', '[', '{'):  # 前括号
        return False

    # 异常开头
    if ch.islower() and ch.isascii():  # 小写英文 → 句子中间
        return True
    if ch in (',', ';', ':', '.', '!', '?'):  # ASCII 标点开头
        return True
    # CJK 标点开头（逗号、分号、冒号、句号、感叹号、问号、顿号、右括号）
    if cp in (0xFF0C, 0x3001, 0xFF1B, 0xFF1A, 0x3002, 0xFF01, 0xFF1F,
              0xFF09, 0x3011, 0x300B):
        return True

    return False


def _ends_mid_sentence(text: str) -> bool:
    """
    判断 chunk 是否在句子中间结束。
    正常结尾：句末标点、换行符、字母数字
    异常结尾：逗号、分号、冒号、顿号、省略号
    """
    if not text or not text.rstrip():
        return False
    ch = text.rstrip()[-1]
    cp = ord(ch)

    # 正常结尾
    if ch in ('\n', '\r') or ch.isalnum():
        return False
    if cp in (0x3002, 0x002E, 0xFF01, 0x0021, 0xFF1F, 0x003F):  # 。！？.!?
        return False
    if ch in ('"', "'", ')', ']', '}'):  # 引号/后括号
        return False

    # 异常结尾
    if ch in (',', ';', ':'):  # ASCII 标点结尾 → 断裂
        return True
    if cp in (0xFF0C, 0x3001, 0xFF1B, 0xFF1A, 0x2014, 0x2026, 0x00B7):
        # ，、；：—…·
        return True

    return False


def _is_near_duplicate(prev_text: str, current_text: str) -> bool:
    """
    判断两个相邻 chunk 是否为近重复（相似度 >= 90%）。
    比较前 200 字符 + 后 200 字符，优化长文本比较。
    """
    if not prev_text or not current_text:
        return False
    if max(len(prev_text), len(current_text)) > min(len(prev_text), len(current_text)) * 3:
        return False
    sample_size = 200
    prev_sample = prev_text[:sample_size] + prev_text[-sample_size:]
    curr_sample = current_text[:sample_size] + current_text[-sample_size:]
    return SequenceMatcher(None, prev_sample, curr_sample).ratio() >= MAX_DUPLICATE_SIMILARITY


# ============================================================================
# 兼容层
# ============================================================================

def _get_text(obj: Any) -> str:
    if hasattr(obj, "page_content"):
        return obj.page_content
    if isinstance(obj, dict):
        return obj.get("content", "")
    return ""


def _get_token_count(obj: Any) -> int:
    if hasattr(obj, "metadata"):
        return obj.metadata.get("token_count", 0)
    if isinstance(obj, dict):
        return obj.get("token_count", 0)
    return 0


def _get_meta(obj: Any, key: str, default: Any = None) -> Any:
    if hasattr(obj, "metadata"):
        return obj.metadata.get(key, default)
    if isinstance(obj, dict):
        return obj.get(key, default)
    return default


def _set_meta(obj: Any, key: str, value: Any) -> None:
    if hasattr(obj, "metadata") and isinstance(obj.metadata, dict):
        obj.metadata[key] = value
    elif isinstance(obj, dict):
        obj[key] = value
