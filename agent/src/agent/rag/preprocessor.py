"""
文档预处理与去噪模块 —— RAG 摄入流水线的质量守门员。

本模块在文档解析（parse）之后、语义分块（chunk）之前运行，通过一个
九步清洗管道将原始解析文本转化为干净、结构化的内容，确保进入向量库
的每一个 Chunk 都是有效的知识单元。

核心设计原则：
    1. 管道式架构：每个清洗步骤是独立的纯函数，按固定顺序组合执行。
       输入为单页文本字符串，输出为清洗后的同类型字符串，天然可测试。
    2. 非破坏性清洗：只移除噪声，不改变文档的语义结构。段落边界、
       标题层级、表格内容等在清洗过程中完整保留。
    3. 启发式检测：不使用 LLM（避免成本和延迟），依靠正则、字符统计、
       跨页频率分析等经典 NLP 技术识别噪声。
    4. 可配置性：每个步骤提供独立的参数控制，不同文档类型可调整
       清洗强度（如 PDF 需要激进的页眉页脚移除，Markdown 则不需要）。
    5. LangChain 原生兼容：统一使用 langchain_core.documents.Document
       作为数据载体（方案 C 混合架构），可无缝接入 LangChain 生态。

清洗管道（按执行顺序）：
    1. normalize_unicode()      → Unicode NFC 标准化，修复编码 artifact
    2. remove_control_chars()   → 移除非打印控制字符（保留换行/制表）
    3. remove_garbled_text()    → 检测并标记乱码行（替换字符 � 密集区）
    4. remove_page_numbers()    → 移除独立页码行（- 1 - / 第1页 / Page 1）
    5. remove_headers_footers() → 跨页重复行频率分析，标记并移除页眉页脚
    6. normalize_whitespace()   → 压缩连续空行 → 语义段落分隔符
    7. remove_boilerplate()     → 移除模板文本（版权声明/广告/免责声明）
    8. deduplicate_paragraphs() → 相邻段落模糊去重（相似度 ≥ 0.85 → 合并）
    9. filter_empty_content()   → 过滤清洗后无实质内容的页面/段落

使用示例：
    from src.agent.rag.preprocessor import preprocess_pages, preprocess_text

    # 单文本清洗
    clean = preprocess_text(raw_text)

    # Document 列表批量清洗（LangChain Document 接口）
    from langchain_core.documents import Document
    docs = [Document(page_content="...", metadata={"page_num": 1}), ...]
    cleaned_docs, stats = preprocess_pages(docs)
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

from langchain_core.documents import Document

# ---------------------------------------------------------------------------
# 清洗管道参数常量
# ---------------------------------------------------------------------------

# 页眉页脚检测：分析每页前/后 N 行
HEADER_LINES = 3       # 页首检查行数
FOOTER_LINES = 3       # 页尾检查行数
# 页眉页脚判定：某行在总页数中出现的比例超过此阈值即判定为页眉/页脚
HEADER_FOOTER_FREQ_THRESHOLD = 0.6

# 乱码检测：非普通字符（文字+数字+标点+空白）比例超过此阈值即判定为乱码行
GARBLED_CHAR_RATIO_THRESHOLD = 0.5

# 页码检测：匹配到的行长度必须小于此值（字符），避免误删正文
PAGE_NUMBER_MAX_LENGTH = 30

# 段落去重：两个段落文本的 SequenceMatcher 相似度 ≥ 此值视为重复
DEDUP_SIMILARITY_THRESHOLD = 0.85

# 空内容判定：清洗后字符数少于此值的页面将被丢弃
MIN_PAGE_CONTENT_LENGTH = 10


# ============================================================================
# 主清洗接口
# ============================================================================

def preprocess_text(
    text: str,
    *,
    normalize_unicode_enabled: bool = True,
    remove_control_chars_enabled: bool = True,
    remove_garbled_enabled: bool = True,
    remove_page_numbers_enabled: bool = True,
    normalize_whitespace_enabled: bool = True,
    remove_boilerplate_enabled: bool = True,
    deduplicate_enabled: bool = True,
) -> str:
    """
    对单段文本执行完整的九步清洗管道，返回干净文本。

    这是预处理模块的顶层入口之一，适用于不需要跨页分析（页眉/页脚检测）
    的场景（如 Markdown、TXT、URL 网页解析结果）。

    参数：
        text: 待清洗的原始文本。
        normalize_unicode_enabled: 是否启用 Unicode 标准化。
        remove_control_chars_enabled: 是否启用控制字符清理。
        remove_garbled_enabled: 是否启用乱码检测与移除。
        remove_page_numbers_enabled: 是否启用页码移除。
        normalize_whitespace_enabled: 是否启用空白规范化。
        remove_boilerplate_enabled: 是否启用模板文本移除。
        deduplicate_enabled: 是否启用段落去重。

    返回值：
        str: 清洗后的文本。若输入为空字符串则返回空字符串。
    """
    if not text or not text.strip():
        return ""

    # ---- 第 1 步：Unicode 标准化 ----
    if normalize_unicode_enabled:
        text = _normalize_unicode(text)

    # ---- 第 2 步：控制字符清理 ----
    if remove_control_chars_enabled:
        text = _remove_control_chars(text)

    # ---- 第 3 步：乱码行检测与移除 ----
    if remove_garbled_enabled:
        text = _remove_garbled_text(text)

    # ---- 第 4 步：独立页码移除 ----
    if remove_page_numbers_enabled:
        text = _remove_page_numbers(text)

    # ---- 第 5 步：空白规范化（合并为段落分隔）----
    if normalize_whitespace_enabled:
        text = _normalize_whitespace(text)

    # ---- 第 6 步：模板文本移除 ----
    if remove_boilerplate_enabled:
        text = _remove_boilerplate(text)

    # ---- 第 7 步：相邻段落去重 ----
    if deduplicate_enabled:
        text = _deduplicate_paragraphs(text)

    return text.strip()


def preprocess_pages(
    docs: list[Document],
    **kwargs,
) -> tuple[list[Document], dict]:
    """
    对解析后的 LangChain Document 列表执行批量清洗。

    Document 粒度因来源格式而异：
        - PDF：每页一个 Document（有物理页、页眉页脚、页码需要跨页分析）
        - MD/TXT/HTML/DOCX/URL/Image：整个文件一个 Document（无"页"概念）

    与 preprocess_text() 的区别：
        - 增加了页眉/页脚检测（仅在 >= 3 个 Document 时触发，即 PDF 场景）
        - 增加了空内容过滤（清洗后无实质内容的 Document 直接丢弃）
        - 保留并传递原始 metadata，仅清洗 page_content 字段
        - 返回清洗后的 Document 列表 + 统计信息

    参数：
        docs: 解析后的 LangChain Document 列表。
        **kwargs: 传递给每个清洗步骤的开关参数（同 preprocess_text()）。

    返回值：
        tuple[list[Document], dict]:
            - list[Document]: 清洗后的 Document 列表（page_content 已清洗）。
            - dict: 清洗统计信息，包含 removed_chars / removed_pages /
                    garbled_lines / duplicate_paragraphs / header_footer_lines。
    """
    if not docs:
        return [], {
            "removed_chars": 0, "removed_pages": 0,
            "garbled_lines": 0, "duplicate_paragraphs": 0,
            "header_footer_lines": 0,
        }

    stats = {
        "removed_chars": 0,
        "removed_pages": 0,
        "garbled_lines": 0,
        "duplicate_paragraphs": 0,
        "header_footer_lines": 0,
    }

    # ---- 第 0 步（页面级前处理）：收集所有页面文本用于跨页分析 ----
    original_texts = [doc.page_content for doc in docs]
    total_pages = len(docs)

    # ---- 第 5 步（跨页）：页眉页脚检测与移除 ----
    enable_header_footer = kwargs.get("remove_headers_footers_enabled", True)
    if enable_header_footer and total_pages >= 3:
        header_patterns, footer_patterns = _detect_header_footer_patterns(original_texts)
    else:
        header_patterns, footer_patterns = set(), set()

    # ---- 逐页执行单文本清洗管道 ----
    cleaned_texts: list[str] = []
    for text in original_texts:
        original_len = len(text)

        if not text or not text.strip():
            cleaned_texts.append("")
            continue

        # 1-4: 基础清洗（与 preprocess_text 共用）
        text = _normalize_unicode(text)
        text = _remove_control_chars(text)
        text = _remove_garbled_text(text)
        text = _remove_page_numbers(text)

        # 5: 页眉页脚移除（使用跨页分析结果）
        if header_patterns or footer_patterns:
            before_hf_lines = len(text.split("\n"))
            text = _remove_header_footer_lines(text, header_patterns, footer_patterns)
            stats["header_footer_lines"] += max(0, before_hf_lines - len(text.split("\n")))

        # 6-8: 后续清洗
        text = _normalize_whitespace(text)
        text = _remove_boilerplate(text)
        text = _deduplicate_paragraphs(text)

        cleaned_len = len(text)
        stats["removed_chars"] += max(0, original_len - cleaned_len)
        cleaned_texts.append(text.strip())

    # ---- 第 9 步：空页面过滤 ----
    cleaned_docs: list[Document] = []
    for i, doc in enumerate(docs):
        cleaned_text = cleaned_texts[i]
        if not cleaned_text or len(cleaned_text) < MIN_PAGE_CONTENT_LENGTH:
            stats["removed_pages"] += 1
            continue
        # 构造新的 Document，保留原始 metadata 并更新 page_content
        cleaned_docs.append(Document(
            page_content=cleaned_text,
            metadata={
                **doc.metadata,  # 保留原始元数据
                "page_num": doc.metadata.get("page_num", i + 1),
                "preprocessed": True,  # 标记已清洗
            },
        ))

    return cleaned_docs, stats


# ============================================================================
# 清洗步骤 1：Unicode 标准化
# ============================================================================

def _normalize_unicode(text: str) -> str:
    """
    将文本统一为 Unicode NFC 规范化形式，修复编码 artifact。

    Unicode 有多种等价的表示方式（如 "é" 可以是一个预组合字符 U+00E9，
    也可以是 "e" + 组合重音符 U+0301）。NFC（Normalization Form C）
    将所有字符统一为最短的预组合形式，避免检索时因编码差异导致匹配失败。

    同时清理常见的编码 artifact：
        - 零宽字符（U+200B ZWS, U+200C ZWNJ, U+200D ZWJ, U+FEFF BOM）
        - 软连字符（U+00AD），PDF 复制时常见的不可见断字符
        - 全角数字/字母 → 半角（可选，目前保留原样以保持语义）

    参数：
        text: 待标准化的文本。

    返回值：
        str: NFC 规范化后的文本。
    """
    text = unicodedata.normalize("NFC", text)
    # 移除零宽字符和软连字符
    text = text.replace("​", "")   # ZERO WIDTH SPACE
    text = text.replace("‌", "")   # ZERO WIDTH NON-JOINER
    text = text.replace("‍", "")   # ZERO WIDTH JOINER
    text = text.replace("﻿", "")   # BYTE ORDER MARK / ZWNBSP
    text = text.replace("­", "")   # SOFT HYPHEN
    return text


# ============================================================================
# 清洗步骤 2：控制字符清理
# ============================================================================

def _remove_control_chars(text: str) -> str:
    """
    移除非打印的 ASCII 控制字符，保留必要的格式控制符。

    保留的字符及理由：
        - \\n (U+000A): 换行 —— 段落和标题的边界标识
        - \\t (U+0009): 制表符 —— 表格数据的列分隔
        - \\r (U+000D): 回车 —— 与 \\n 配合形成 Windows 换行符 \\r\\n

    移除的字符类别：
        - C0 控制字符（U+0000-U+001F）：除 \\n \\t \\r 外全部移除
        - C1 控制字符（U+0080-U+009F）：全部移除（PDF/OCR 常产生）
        - Unicode 控制字符（U+200E, U+200F 等方向控制符）

    参数：
        text: 待清理的文本。

    返回值：
        str: 清理后的文本。
    """
    # 保留的字符集合
    KEEP_CHARS = {"\n", "\t", "\r"}

    def _replace_control(match: re.Match) -> str:
        ch = match.group(0)
        return ch if ch in KEEP_CHARS else ""

    # 匹配控制字符（C0: U+0001-U+001F, C1: U+0080-U+009F）和 Unicode 方向控制符
    # 注意：不直接使用 \x00（null byte），Python 源码不允许嵌入 null 字符
    # 通过 re.compile 预编译模式，运行时构建字符类避免源码中的 null 字面量
    _CONTROL_CHAR_PATTERN = re.compile(
        "[" + chr(0) + "--‎‏]"
    )
    return _CONTROL_CHAR_PATTERN.sub(_replace_control, text)


# ============================================================================
# 清洗步骤 3：乱码文本检测与移除
# ============================================================================

def _remove_garbled_text(text: str) -> str:
    """
    检测并移除文本中的乱码行。

    乱码的典型特征（启发式规则）：
        1. 高密度替换字符（U+FFFD �）：PDF/OCR 无法识别的字符
        2. 高比例私有区字符（U+E000-U+F8FF）：字体编码错误
        3. 高比例非 CJK/拉丁/数字/标点/空白的"异类"字符
        4. 连续相同字符过多（如 "□□□□□□"）

    处理策略：
        - 单行判定：逐行计算"正常字符比例"，低于阈值则整行丢弃
        - 不会跨行修复（保持非破坏性原则）

    参数：
        text: 待检测的文本。

    返回值：
        str: 移除乱码行后的文本。
    """
    lines = text.split("\n")
    cleaned_lines: list[str] = []

    for line in lines:
        line_stripped = line.strip()
        if not line_stripped:
            cleaned_lines.append(line)  # 保留空行作为段落分隔
            continue

        if _is_garbled_line(line_stripped):
            continue  # 丢弃乱码行

        cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def _is_garbled_line(line: str) -> bool:
    """
    判断单行文本是否为乱码。

    使用多维度特征综合判断：
        1. 替换字符 � (U+FFFD) 出现 ≥ 3 次 → 乱码
        2. 私有区字符占总字符数的比例 ≥ GARBLED_CHAR_RATIO_THRESHOLD → 乱码
        3. 正常可打印字符（字母/数字/中文/标点/空白）占比 < 阈值 → 乱码

    参数：
        line: 单行文本（已去除首尾空白）。

    返回值：
        bool: True 表示该行被判定为乱码。
    """
    if not line:
        return False

    total = len(line)

    # 规则 1：替换字符密度过高
    replacement_count = line.count("�")
    if replacement_count >= 3:
        return True

    # 规则 2：私有区字符比例过高
    pua_count = sum(1 for c in line if "" <= c <= "")
    if pua_count / total >= GARBLED_CHAR_RATIO_THRESHOLD:
        return True

    # 规则 3：正常可打印字符比例过低
    normal_count = 0
    for ch in line:
        if _is_normal_char(ch):
            normal_count += 1
    # 如果正常字符占比低于 (1 - 阈值)，即异常字符占比高于阈值
    if normal_count / total < (1.0 - GARBLED_CHAR_RATIO_THRESHOLD):
        return True

    # 规则 4：连续重复非字母字符（如 "□□□□□□" 或 "#####"）
    if _has_excessive_repeats(line):
        return True

    return False


def _is_normal_char(ch: str) -> bool:
    """
    判断单个字符是否为"正常可打印字符"。

    正常字符包括：
        - 空白字符（空格、制表符）
        - 常用标点符号（中英文标点、数学符号、货币符号）
        - 字母（拉丁字母、希腊字母、西里尔字母）
        - CJK 字符（中日韩统一表意文字、假名、韩文）
        - 数字（0-9 和各语言数字符号）
        - 常用符号（箭头、几何图形、项目符号等）

    参数：
        ch: 单个字符。

    返回值：
        bool: True 表示该字符属于正常可打印类别。
    """
    cp = ord(ch)

    # 空白（除控制字符外的空格类）
    if ch in (" ", "\t", "　"):
        return True

    # ASCII 可打印（0x20-0x7E）
    if 0x20 <= cp <= 0x7E:
        return True

    # Latin-1 补充（0xA0-0xFF）：包括版权符号、度数符号等常用符号
    if 0xA0 <= cp <= 0xFF:
        return True

    # 拉丁扩展
    if 0x0100 <= cp <= 0x024F:
        return True

    # 希腊字母 + 西里尔字母
    if 0x0370 <= cp <= 0x04FF:
        return True

    # CJK 标点与符号
    if 0x3000 <= cp <= 0x303F:
        return True

    # 中文/日文标点（全角）
    if 0xFF00 <= cp <= 0xFFEF:
        return True

    # 平假名 + 片假名
    if 0x3040 <= cp <= 0x30FF:
        return True

    # CJK 统一表意文字（核心汉字区）
    if 0x4E00 <= cp <= 0x9FFF:
        return True

    # CJK 扩展 A
    if 0x3400 <= cp <= 0x4DBF:
        return True

    # 韩文音节
    if 0xAC00 <= cp <= 0xD7AF:
        return True

    # 通用标点（U+2000-U+206F）：包括各种空格、破折号、引号
    if 0x2000 <= cp <= 0x206F:
        return True

    # 货币符号
    if 0x20A0 <= cp <= 0x20CF:
        return True

    # 数学运算符
    if 0x2200 <= cp <= 0x22FF:
        return True

    # 箭头
    if 0x2190 <= cp <= 0x21FF:
        return True

    # 几何图形
    if 0x25A0 <= cp <= 0x25FF:
        return True

    # 装饰符号 / 项目符号
    if 0x2700 <= cp <= 0x27BF:
        return True

    # 表情符号（U+1F300-U+1F9FF）：不被视为正常文字字符
    # 不在白名单中 → 由调用方判定

    return False


def _has_excessive_repeats(line: str) -> bool:
    """
    检测单行文本中是否存在过度的字符重复模式。

    连续 5 个以上相同非空白、非字母数字字符组成重复序列
    （如 "□□□□□□"、"======"、"#######"），通常是格式 artifact。

    参数：
        line: 单行文本。

    返回值：
        bool: True 表示存在异常重复模式。
    """
    # 检测连续相同字符 ≥ 6 个（且非字母数字）
    if re.search(r"([^\w\s一-鿿])\1{5,}", line):
        return True
    return False


# ============================================================================
# 清洗步骤 4：页码移除
# ============================================================================

# 页码匹配模式集合（按优先级排列，匹配到的行若长度 < PAGE_NUMBER_MAX_LENGTH 则移除）
_PAGE_NUMBER_PATTERNS: list[re.Pattern] = [
    # 中文页码：第1页 / 第 12 页 / 第一页
    re.compile(r"^[\s]*第[\s]*[\d一二三四五六七八九十百千]+[\s]*页[\s]*$"),
    # 英文页码：Page 1 / page 12 / Pg. 3
    re.compile(r"^[\s]*[Pp]age\s*\d+[\s]*$"),
    re.compile(r"^[\s]*[Pp][Gg]?\.?\s*\d+[\s]*$"),
    # 装饰页码：- 1 - / — 12 — / ·3·
    re.compile(r"^[\s]*[-—·]\s*\d+\s*[-—·][\s]*$"),
    # 纯数字页码（单独成行）：1 / 12
    re.compile(r"^[\s]*\d{1,4}[\s]*$"),
    # 罗马数字页码：i / ii / iii / iv / v / x / xii
    re.compile(r"^[\s]*[IVXLCDMivxlcdm]{1,5}[\s]*$"),
    # 带斜杠页码：1/20 / 12 / 50
    re.compile(r"^[\s]*\d+\s*/\s*\d+[\s]*$"),
    # 页码+总页数形式：- 1 of 20 - / Page 1 of 10
    re.compile(r"^[\s]*[-—]?\s*\d+\s*(of|/)\s*\d+\s*[-—]?[\s]*$"),
    # 带括号页码：(1) / [12]
    re.compile(r"^[\s]*[\[(]\s*\d{1,4}\s*[\])][\s]*$"),
]


def _remove_page_numbers(text: str) -> str:
    """
    检测并移除文本中独立成行的页码。

    逐行扫描，若某行匹配任意页码模式且长度短于 PAGE_NUMBER_MAX_LENGTH，
    则判定为页码行并移除。长度限制是关键的误删防止机制：
    正文中的 "Page 12 of the document..." 等不会被误删。

    参数：
        text: 待处理的文本。

    返回值：
        str: 移除页码行后的文本。
    """
    lines = text.split("\n")
    kept_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        # 跳过空白行
        if not stripped:
            kept_lines.append(line)
            continue
        # 长度保护：超过阈值的行不可能是页码
        if len(stripped) > PAGE_NUMBER_MAX_LENGTH:
            kept_lines.append(line)
            continue
        # 模式匹配
        if _matches_page_number(stripped):
            continue  # 移除页码行
        kept_lines.append(line)

    return "\n".join(kept_lines)


def _matches_page_number(line: str) -> bool:
    """
    判断单行文本是否匹配任意页码模式。

    参数：
        line: 待检查的单行文本（已去除首尾空白）。

    返回值：
        bool: True 表示该行被识别为页码。
    """
    for pat in _PAGE_NUMBER_PATTERNS:
        if pat.match(line):
            return True
    return False


# ============================================================================
# 清洗步骤 5：页眉页脚检测与移除
# ============================================================================

def _detect_header_footer_patterns(texts: list[str]) -> tuple[set[str], set[str]]:
    """
    通过跨页频率分析检测页眉和页脚文本行。

    算法逻辑：
        1. 对每个页面的前 HEADER_LINES 行（页首）和后 FOOTER_LINES 行（页尾）
           分别提取非空行文本，归一化后统计全局出现频率。
        2. 若某行文本在 ≥ HEADER_FOOTER_FREQ_THRESHOLD 比例的页面中出现，
           则标记为页眉（或页脚）候选行。
        3. 特殊排除规则：长度过短的行（≤ 3 字符）不会被标记为页眉页脚，
           避免将标题缩写、数字等无意义短文本误判。

    归一化策略：
        - 去除行首尾空白
        - 统一全角/半角标点
        - 部分数字替换为占位符（以捕获 "Page 1" / "Page 2" 的共有模式）

    参数：
        texts: 所有页面的文本内容列表。

    返回值：
        tuple[set[str], set[str]]:
            - set[str]: 检测到的页眉行文本集合（精确匹配用）。
            - set[str]: 检测到的页脚行文本集合。
    """
    from collections import Counter

    total = len(texts)
    if total < 3:
        return set(), set()

    header_counter = Counter()
    footer_counter = Counter()

    for text in texts:
        if not text or not text.strip():
            continue
        lines = text.strip().split("\n")

        # 收集页首候选行
        for line in lines[:HEADER_LINES]:
            normalized = _normalize_header_footer_line(line)
            if normalized:
                header_counter[normalized] += 1

        # 收集页尾候选行
        for line in lines[-FOOTER_LINES:]:
            normalized = _normalize_header_footer_line(line)
            if normalized:
                footer_counter[normalized] += 1

    # 筛选高频行（出现页数比例 ≥ 阈值，且至少出现在 2 页以上）
    import math
    threshold_count = max(2, math.ceil(total * HEADER_FOOTER_FREQ_THRESHOLD))
    headers = {line for line, cnt in header_counter.items() if cnt >= threshold_count}
    footers = {line for line, cnt in footer_counter.items() if cnt >= threshold_count}

    return headers, footers


def _normalize_header_footer_line(line: str) -> Optional[str]:
    """
    归一化候选页眉/页脚行文本，用于跨页频率匹配。

    归一化操作：
        1. 去除首尾空白
        2. 过滤过短行（≤ 3 字符），不做处理
        3. 将数字序列替换为占位符 #（如 "Page 12" → "Page #"）
        4. 压缩连续空格为单个空格

    参数：
        line: 原始行文本。

    返回值：
        Optional[str]: 归一化后的文本，若过滤则返回 None。
    """
    line = line.strip()
    if not line or len(line) <= 3:
        return None
    # 数字序列 → # 占位符
    normalized = re.sub(r"\d+", "#", line)
    # 压缩空白
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _remove_header_footer_lines(
    text: str, header_patterns: set[str], footer_patterns: set[str],
) -> str:
    """
    从单页文本中移除匹配页眉/页脚模式的行。

    只处理页面首部和尾部的行，中间正文区域不做匹配，
    避免误删正文中与页眉/页脚文本相同的段落。

    参数：
        text: 单页文本。
        header_patterns: 检测到的页眉行模式集合。
        footer_patterns: 检测到的页脚行模式集合。

    返回值：
        str: 移除页眉页脚后的文本。
    """
    if not text or not text.strip():
        return text

    lines = text.strip().split("\n")
    total_lines = len(lines)
    if total_lines == 0:
        return text

    keep_mask = [True] * total_lines

    # 检查页首区域
    for i in range(min(HEADER_LINES, total_lines)):
        normalized = _normalize_header_footer_line(lines[i])
        if normalized and normalized in header_patterns:
            keep_mask[i] = False

    # 检查页尾区域
    footer_start = max(HEADER_LINES, total_lines - FOOTER_LINES)
    for i in range(footer_start, total_lines):
        normalized = _normalize_header_footer_line(lines[i])
        if normalized and normalized in footer_patterns:
            keep_mask[i] = False

    return "\n".join(line for line, keep in zip(lines, keep_mask) if keep)


# ============================================================================
# 清洗步骤 6：空白规范化
# ============================================================================

def _normalize_whitespace(text: str) -> str:
    """
    规范化文本中的空白字符，压缩连续空行为段落分隔。

    操作顺序：
        1. 将 \\r\\n 统一为 \\n（Windows → Unix 换行）
        2. 将 Tab 替换为单个空格（保留表格数据可读性）
        3. 将连续 ≥ 3 个换行压缩为 2 个（双换行 = 段落分隔符）
        4. 压缩行内连续空格为单个空格
        5. 去除行首尾的多余空白

    参数：
        text: 待处理的文本。

    返回值：
        str: 空白规范化后的文本。
    """
    # 统一换行符
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Tab → 空格
    text = text.replace("\t", " ")
    # 连续 ≥ 3 个换行 → 2 个换行（保留段落分隔）
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 行内连续空格 → 单个空格
    text = re.sub(r"[ \t]+", " ", text)
    # 去除每行首尾空白
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines)


# ============================================================================
# 清洗步骤 7：模板文本移除
# ============================================================================

# 常见模板/广告/声明文本的匹配模式（大小写不敏感）
_BOILERPLATE_PATTERNS: list[re.Pattern] = [
    # 版权声明
    re.compile(
        r"copyright\s*©?\s*\d{4}.*(all\s*rights?\s*reserved|保留所有权利)",
        re.IGNORECASE,
    ),
    re.compile(r"©\s*\d{4}\s+.*(all\s*rights?\s*reserved)?", re.IGNORECASE),
    # 免责声明
    re.compile(r"免责声明[：:].*", re.IGNORECASE),
    re.compile(r"disclaimer[：:].*", re.IGNORECASE),
    re.compile(r"本文(仅供|仅代表|不构成).*(参考|建议|投资)", re.IGNORECASE),
    # 转载声明
    re.compile(r"(转载请注明|未经许可|不得转载|未经授权).*", re.IGNORECASE),
    re.compile(r"reproduced?\s+(without|in\s+any\s+form|by\s+any\s+means).*", re.IGNORECASE),
    # 广告水印
    re.compile(r"(扫码|关注|加微信|QQ群|公众号|订阅|点击).*", re.IGNORECASE),
    re.compile(r"scan\s*(the\s*)?(QR\s*)?code.*", re.IGNORECASE),
    # 页面装饰
    re.compile(r"^[\s]*={5,}[\s]*$"),   # ===== 分隔线
    re.compile(r"^[\s]*-{5,}[\s]*$"),   # ----- 分隔线
    re.compile(r"^[\s]*\*{5,}[\s]*$"),  # ***** 装饰线
    # PDF 页码标记 artifact（如 "19/32" 纯数字斜杠）
    re.compile(r"^\d+\s*/\s*\d+$"),
    # 页眉常见文字（如 " Confidential "）
    re.compile(r"^\s*(confidential|draft|internal\s*use\s*only|内部资料)\s*$", re.IGNORECASE),
    # URL 广告链接（独立成行的 URL）
    re.compile(r"^\s*https?://.*\.(com|cn|net|org|io|co|cc)/?\s*$", re.IGNORECASE),
]


def _remove_boilerplate(text: str) -> str:
    """
    检测并移除文本中的模板/广告/声明等无关内容行。

    逐行匹配预定义的模板模式，匹配成功则整行移除。
    设计为保守策略：宁可漏删也不误删正文内容。

    参数：
        text: 待处理的文本。

    返回值：
        str: 移除模板文本后的文本。
    """
    lines = text.split("\n")
    kept_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            kept_lines.append(line)
            continue
        if _matches_boilerplate(stripped):
            continue
        kept_lines.append(line)

    return "\n".join(kept_lines)


def _matches_boilerplate(line: str) -> bool:
    """
    判断单行文本是否匹配常见模板模式。

    参数：
        line: 待检查的单行文本（已去除首尾空白）。

    返回值：
        bool: True 表示该行被识别为模板文本。
    """
    for pat in _BOILERPLATE_PATTERNS:
        if pat.search(line):
            return True
    return False


# ============================================================================
# 清洗步骤 8：相邻段落去重
# ============================================================================

def _deduplicate_paragraphs(text: str) -> str:
    """
    检测并合并相邻的重复/高度相似段落。

    按段落（以双换行分隔）遍历，使用 SequenceMatcher 计算相邻段落
    的文本相似度。若相似度 ≥ DEDUP_SIMILARITY_THRESHOLD，保留较长的
    版本（认为较短版本是截断 artifact），丢弃较短版本。

    这是保守的去重策略：
        - 只比较相邻段落（不跨段落搜索），避免误删不同位置但相似的内容
        - 相似度阈值 0.85 基于经验：低于此值的段落即使内容相关也被视为不同

    参数：
        text: 待去重的文本。

    返回值：
        str: 去重后的文本。
    """
    paragraphs = text.split("\n\n")
    if len(paragraphs) <= 1:
        return text

    deduped: list[str] = []
    i = 0
    while i < len(paragraphs):
        current = paragraphs[i].strip()
        if not current:
            i += 1
            continue

        # 检查与下一段的相似度
        if i + 1 < len(paragraphs):
            next_para = paragraphs[i + 1].strip()
            if next_para and _similarity(current, next_para) >= DEDUP_SIMILARITY_THRESHOLD:
                # 保留较长版本，跳过较短版本
                if len(current) >= len(next_para):
                    deduped.append(current)
                else:
                    deduped.append(next_para)
                i += 2  # 跳过 next_para
                continue

        deduped.append(current)
        i += 1

    return "\n\n".join(deduped)


def _similarity(a: str, b: str) -> float:
    """
    使用 SequenceMatcher 计算两个字符串的相似度。

    返回 [0, 1] 的浮点数，1 表示完全相同，0 表示完全不同。
    对于长度差异超过 5 倍的字符串对，直接返回 0（快速短路），
    因为长度差异极大的段落不可能是重复内容。

    参数：
        a: 第一个字符串。
        b: 第二个字符串。

    返回值：
        float: 相似度分数。
    """
    if not a or not b:
        return 0.0
    # 长度差异过大 → 快速短路
    if max(len(a), len(b)) > min(len(a), len(b)) * 5:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


# ============================================================================
# 辅助工具
# ============================================================================

def estimate_preprocess_savings(docs: list[Document]) -> dict:
    """
    预估预处理可节省的资源量（不实际执行清洗）。

    用于在用户执行 /import 前展示预处理的效果预估：
        - 预计移除的字符比例
        - 预计节省的 Embedding 调用次数
        - 预计节省的向量存储空间

    参数：
        docs: 待预处理的 LangChain Document 列表。

    返回值：
        dict: 预估的节省统计信息。
    """
    total_chars = sum(len(doc.page_content) for doc in docs)

    # 使用快速启发式估计噪声比例
    estimated_noise_ratio = 0.0
    for doc in docs:
        text = doc.page_content
        lines = text.split("\n")
        noisy_lines = sum(
            1 for line in lines
            if (
                (line.strip() and len(line.strip()) <= PAGE_NUMBER_MAX_LENGTH
                 and _matches_page_number(line.strip()))
                or _matches_boilerplate(line.strip())
                or _is_garbled_line(line.strip())
            )
        )
        if lines:
            estimated_noise_ratio += noisy_lines / len(lines)

    if docs:
        estimated_noise_ratio /= len(docs)

    estimated_chars_removed = int(total_chars * estimated_noise_ratio)
    # 按默认 chunk_size=512, CHARS_PER_TOKEN=2 估算 Embedding 次数
    estimated_embedding_savings = max(1, estimated_chars_removed // (512 * 2))

    return {
        "total_chars": total_chars,
        "estimated_noise_ratio": round(estimated_noise_ratio, 3),
        "estimated_chars_removed": estimated_chars_removed,
        "estimated_embedding_savings": estimated_embedding_savings,
    }
