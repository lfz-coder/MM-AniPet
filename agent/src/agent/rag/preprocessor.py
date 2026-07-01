"""
文档预处理与去噪模块 —— RAG 摄入流水线的质量守门员。

本模块在文档解析（parse）之后、语义分块（chunk）之前运行，通过一个
多步清洗管道将原始解析文本转化为干净、结构化的内容，确保进入向量库
的每一个 Chunk 都是有效的知识单元。

核心设计原则：
    1. 管道式架构：每个清洗步骤是独立的纯函数，按固定顺序组合执行。
       输入为单页文本字符串，输出为清洗后的同类型字符串，天然可测试。
    2. 非破坏性清洗：只移除噪声，不改变文档的语义结构。段落边界、
       标题层级、代码块、表格内容等在清洗过程中完整保留。
    3. 启发式检测：不使用 LLM（避免成本和延迟），依靠正则、字符统计、
       跨页频率分析等经典 NLP 技术识别噪声。
    4. 平台感知：覆盖中英文常见博客/文档平台的模板文本模式
       （CSDN、知乎、简书、微信公众号、Medium、Dev.to 等）。
    5. LangChain 原生兼容：统一使用 langchain_core.documents.Document
       作为数据载体。

清洗管道（按执行顺序）：
    1. normalize_unicode()       → Unicode NFC 标准化 + 移除不可见字符
    2. remove_control_chars()    → 移除非打印控制字符（保留换行/制表）
    3. remove_garbled_text()     → 检测并移除乱码行
    4. remove_page_numbers()     → 移除独立页码行（仅明确页码装饰的）
    5. remove_headers_footers()  → 跨页重复行频率分析，移除页眉页脚
    6. remove_blog_chrome()      → 移除博客平台外壳（CSDN/知乎/公众号等）
    7. normalize_whitespace()    → 去连字符、CJK空格规范化、压缩空行
    8. remove_boilerplate()      → 移除模板文本（版权/广告/免责声明/水印）
    9. deduplicate_paragraphs()  → 相邻段落模糊去重（相似度 ≥ 0.85）
   10. filter_empty_content()    → 过滤无实质内容的页面
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

from langchain_core.documents import Document

# ---------------------------------------------------------------------------
# 清洗管道参数常量
# ---------------------------------------------------------------------------

HEADER_LINES = 3
FOOTER_LINES = 3
HEADER_FOOTER_FREQ_THRESHOLD = 0.6
GARBLED_CHAR_RATIO_THRESHOLD = 0.5
PAGE_NUMBER_MAX_LENGTH = 30
DEDUP_SIMILARITY_THRESHOLD = 0.92
MIN_PAGE_CONTENT_LENGTH = 10
# 博客外壳检测：若文档开头 N 行内匹配多个博客模式，触发外壳剥离
BLOG_CHROME_HEAD_LINES = 60
# 博客外壳检测：若文档末尾 N 行内匹配多个底部模式，触发底部剥离
BLOG_CHROME_TAIL_LINES = 80


# ---------------------------------------------------------------------------
# 预编译正则模式（模块级，避免每次调用重复编译）
# ---------------------------------------------------------------------------

# ---- Unicode 不可见字符 ----
_UNICODE_INVISIBLE_PATTERN = re.compile(
    "[​‌‍﻿­‎‏]"
)

# ---- 控制字符（C0 除 \n\t\r, C1 全量, 方向控制符）----
_CONTROL_CHAR_PATTERN = re.compile(
    "[" + chr(0) + "-\x08\x0b\x0c\x0e-\x1f\x80-\x9f‎‏]"
)

# ---- PDF 行尾连字符：prepro-\ncessing → preprocessing ----
_DEHYPHENATION_PATTERN = re.compile(r"(\w{2,})-\n(\w+)")

# ---- CJK 字符间多余空格（PDF 文本提取常见 artifact）----
# 注意：使用 [ \t] 而非 \s，避免吞掉换行符破坏段落边界
_CJK_INTER_CHAR_SPACE = re.compile(
    r"([一-鿿㐀-䶿豈-﫿぀-ゟ゠-ヿ"
    r"가-힯])[ \t]+([一-鿿㐀-䶿豈-﫿"
    r"぀-ゟ゠-ヿ가-힯])"
)

# ---- Markdown 图片语法（常为追踪像素/广告图）----
_MARKDOWN_IMAGE_PATTERN = re.compile(r"!\[.*?\]\(https?://\S+\)")

# ---- Markdown 链接（保留文字，去掉 URL）----
_MARKDOWN_LINK_PATTERN = re.compile(r"\[([^\]]*?)\]\(https?://[^\)]+\)")

# ---- 博客外壳：头部元信息行（CSDN / 知乎 / 简书 / 公众号等）----
_BLOG_HEADER_PATTERNS: list[re.Pattern] = [
    # CSDN: "原创 已于 2026-03-30 12:27:27 修改 · 1k 阅读"
    re.compile(r"^(原创|转载|翻译)\s*(已于|发布)?\s*\d{4}[-/]\d{2}[-/]\d{2}"),
    # CSDN: "· 1k 阅读" / "· 17" (阅读/点赞计数行)
    re.compile(r"^[\s·]+\d+k?\s*(阅读|次阅|浏览)"),
    # CSDN: 点赞/收藏/评论图标+数字行（如 · ![](icon) 17 ·）
    re.compile(r"^[\s·!\[\]\(\)]+https?://[^\s]*csdnimg\.cn[^\s]*[\s·\d]*$"),
    # 通用: "xx 阅读" / "xx 次阅读" / "xx views"
    re.compile(r"^\s*\d+[kK]?\s*(阅读|次阅|浏览|views?|reads?)\s*$"),
    # 通用: "发布于 2024-01-01" / "Posted on ..."
    re.compile(r"^(发布于|发表于|Posted\s*on|Published)\s+\d{4}[-/]\d{2}[-/]\d{2}"),
    # CSDN: 版权声明行
    re.compile(r"^(本内容遵循|版权声明|本文为|本文系).*(CC\s*[\d.]+|BY-SA|版权协议|原创文章)"),
    # CSDN: "收录于" / "当前文章被收录于"
    re.compile(r"^(收录于|当前文章被收录于|该文章被收录于|文章被收录于)"),
    # 通用: 分类专栏标记
    re.compile(r"^分类专栏[：:]?\s*$"),
    # CSDN: "订阅专栏" / "查看详情"
    re.compile(r"^(订阅专栏|查看详情|订阅该专栏)\s*$"),
    # CSDN: "xx 篇文章 xx 人学习"
    re.compile(r"^\s*_?\d+_?\s*篇文章\s*_?\d+_?\s*人学习"),
    # CSDN: 文章被以下社区和专栏收录
    re.compile(r"^(当前文章被以下|该文章被以下|文章被以下)(社区|专栏)收录"),
    # 通用: "于 xxxx-xx-xx 首次发布"（可能含时间戳）
    re.compile(r"^于\s*\d{4}[-/]\d{2}[-/]\d{2}.*首次发布"),
    # CSDN: "开发板推荐" / 广告
    re.compile(r"^(开发板推荐|广告推荐|赞助商|Sponsored|超高性价比|比赛神器)"),
]

# ---- 博客外壳：底部/推荐/侧边栏模式 ----
_BLOG_FOOTER_PATTERNS: list[re.Pattern] = [
    # CSDN: "标签" / "Tags:"
    re.compile(r"^(标签|Tags?)[：:]\s*$"),
    # CSDN: "#c++" / "#开发语言" 标签列表（可多个空格分隔）
    # 注意：不匹配 Markdown 标题（### heading）
    re.compile(r"^\[?#[a-zA-Z0-9_一-鿿+#.-]+(\s+#[a-zA-Z0-9_一-鿿+#.-]+)*\]?\s*$"),
    # CSDN: "专栏目录" / "文章目录"
    re.compile(r"^(专栏目录|文章目录|推荐阅读|相关推荐|大家在看|热门文章)"),
    # CSDN: "TA的精选" / "TA的创作历程"
    re.compile(r"^(TA的精选|TA的创作历程|TA的最新|作者的精选|作者的创作)"),
    # 通用: "上一篇" / "下一篇" 导航
    re.compile(r"^(上一篇|下一篇|上一篇：|下一篇：|Previous|Next)[\s：:]*"),
    # CSDN: "评论" / "参与评论"（可后接其他文字）
    re.compile(r"^(评论|参与评论|发表评论|去评论|Comments?)"),
    # CSDN: "点赞" / "踩" / "收藏" 独立行
    re.compile(r"^\s*(点赞|踩|收藏|分享|举报)\s*$"),
    # 通用: "关注" / "私信" 按钮文本
    re.compile(r"^\s*(关注|私信|加关注|取消关注)\s*$"),
    # CSDN: "福利倒计时" / "确定要放弃本次机会" / "立减"
    re.compile(r"^(福利倒计时|确定要放弃本次机会|立减)"),
    # CSDN: "VIP" 促销相关
    re.compile(r"^(普通VIP|VIP年卡|立即使用|开通VIP)"),
    # CSDN: 红包/打赏相关
    re.compile(r"^(添加红包|祝福语|红包数量|红包总金额|红包金额|余额支付|需支付|当前余额|使用余额支付)"),
    # CSDN: "成就一亿技术人!"
    re.compile(r"^(成就一亿技术人|领取后你会自动成为)"),
    # CSDN: "抵扣说明" / "余额充值"
    re.compile(r"^(抵扣说明|余额充值|前往充值|钱包余额)"),
    # 通用: "展开全部" / "收起"
    re.compile(r"^(展开全部|收起|查看更多|加载更多|Read\s*more)"),
    # 通用: "转载自" / "原文链接" / "来源"
    re.compile(r"^(转载自|原文链接|原文出处|来源[：:])"),
    # CSDN: "开发板推荐" / 广告推荐
    re.compile(r"^(开发板推荐|广告推荐|赞助商|Sponsored)"),
    # CSDN: "超高性价比" / "比赛神器" (开发板广告语)
    re.compile(r"^(超高性价比|比赛神器|一板兼容百芯|沉金彩色丝印)"),
    # CSDN: "AI 阅读助手" / "目录"
    re.compile(r"^(AI 阅读助手|·\s*AI 阅读助手|目录)\s*$"),
    # CSDN: "复制链接" / "扫一扫"
    re.compile(r"^(复制链接|扫一扫|知道了)\s*$"),
    # CSDN: "分享到 QQ" / "分享到新浪微博"
    re.compile(r"^(分享到\s*(QQ|新浪微博|微信)|举报\s*$)"),
    # CSDN: "被折叠的条评论" / "查看更多评论"
    re.compile(r"^(被折叠的\s*条评论|查看更多评论|为什么被折叠)"),
    # CSDN: "博客等级" / "码龄"
    re.compile(r"^(博客等级|码龄\d+年|码龄)"),
    # CSDN: 作者统计行 "363 原创" / "6629 点赞" / "6236 收藏" / "1827 粉丝"
    re.compile(r"^\d+\s*(原创|点赞|收藏|粉丝|阅读)\s*$"),
    # CSDN: "历年创作"
    re.compile(r"^(历年创作|年\s*\d+篇)\s*$"),
    # CSDN: 作者卡片 "xxx的博客" / "xxx的专栏"
    re.compile(r"^[^\s]{1,20}的(博客|专栏)\s*$"),
    # CSDN: 日期+阅读数行 "08-16  1069" / "08-16 1069"
    re.compile(r"^\d{2}-\d{2}\s+\d+[kK]?\s*$"),
    # CSDN: "订阅专栏" / "查看详情"（可组合出现）
    # 注意：不用裸"订阅"避免误删"订阅者""订阅号"等
    re.compile(r"^(订阅专栏|订阅该专栏|查看详情)"),
    # CSDN: 分类+文章数 "C++  47篇" / "Linux系统  70篇"
    re.compile(r"^[A-Za-z+#一-鿿]{1,20}\s+\d+篇\s*$"),
    # CSDN: 文章数量统计 "_47_ 篇文章 _1_ 人学习"
    re.compile(r"^\s*_?\d+_?\s*篇文章\s*_?\d+_?\s*(人学习|人订阅)"),
    # CSDN: "当前文章被以下社区和专栏收录"（含变体）
    re.compile(r"^(当前|目前)文章被以下.*收录"),
    # 通用: "收录于"
    re.compile(r"^收录于\s*$"),
]

# ---- 页码匹配模式（仅匹配明确标有页码装饰的行）----
_PAGE_NUMBER_PATTERNS: list[re.Pattern] = [
    re.compile(r"^[\s]*第[\s]*[\d一二三四五六七八九十百千]+[\s]*页[\s]*$"),
    re.compile(r"^[\s]*[Pp]age\s*\d+[\s]*$"),
    re.compile(r"^[\s]*[Pp][Gg]?\.?\s*\d+[\s]*$"),
    re.compile(r"^[\s]*[-—–·*]\s*\d{1,4}\s*[-—–·*][\s]*$"),
    re.compile(r"^[\s]*[IVXLCDMivxlcdm]{1,5}[\s]*$"),
    re.compile(r"^[\s]*\d{1,4}\s*/\s*\d{1,4}[\s]*$"),
    re.compile(r"^[\s]*[-—]?\s*\d+\s+(of|/)\s+\d+\s*[-—]?[\s]*$"),
    re.compile(r"^[\s]*[\[(【]\s*\d{1,4}\s*[\])】][\s]*$"),
]

# ---- 模板文本（版权/广告/免责/水印）----
_BOILERPLATE_PATTERNS: list[re.Pattern] = [
    re.compile(
        r"copyright\s*©?\s*\d{4}.*(all\s*rights?\s*reserved|保留所有权利)",
        re.IGNORECASE,
    ),
    re.compile(r"©\s*\d{4}\s+.*(all\s*rights?\s*reserved)?", re.IGNORECASE),
    re.compile(r"免责声明[：:].*", re.IGNORECASE),
    re.compile(r"disclaimer[：:].*", re.IGNORECASE),
    re.compile(r"本文(仅供|仅代表|不构成).*(参考|建议|投资)", re.IGNORECASE),
    re.compile(r"(转载请注明|未经许可|不得转载|未经授权).*", re.IGNORECASE),
    re.compile(
        r"reproduced?\s+(without|in\s+any\s+form|by\s+any\s+means).*",
        re.IGNORECASE,
    ),
    re.compile(r"(扫码|关注|加微信|QQ群|公众号|订阅|点击).*", re.IGNORECASE),
    re.compile(r"scan\s*(the\s*)?(QR\s*)?code.*", re.IGNORECASE),
    # PDF 工具水印
    re.compile(r"evaluation\s+only\.?\s*(created\s+with)?", re.IGNORECASE),
    re.compile(
        r"created\s+with\s+(aspose|pdf\s*element|foxit|nitro|itext)",
        re.IGNORECASE,
    ),
    re.compile(
        r"aspose\s*(\.\s*|cells|\.words|\.pdf|\.slides|\.email)", re.IGNORECASE
    ),
    re.compile(r"powered\s+by\s+(aspose|foxit|itext)", re.IGNORECASE),
    re.compile(r"this\s+document\s+was\s+created\s+with", re.IGNORECASE),
    # 页面装饰线
    re.compile(r"^[\s]*={5,}[\s]*$"),
    re.compile(r"^[\s]*-{5,}[\s]*$"),
    re.compile(r"^[\s]*\*{5,}[\s]*$"),
    # 机密/草稿标记
    re.compile(
        r"^\s*(confidential|draft|internal\s*use\s*only|内部资料|机密文件|密级)\s*$",
        re.IGNORECASE,
    ),
    # 独立成行的 URL（广告/追踪链接）
    re.compile(
        r"^\s*https?://.*\.(com|cn|net|org|io|co|cc)/?\s*$", re.IGNORECASE
    ),
]

# ---- CSDN GEO 检测链接 ----
_CSDN_GEO_PATTERN = re.compile(r"\[?\s*GEO检测\s*\]?\(https?://mp\.csdn\.net/geo\?[^\)]+\)", re.IGNORECASE)

# ---- CSDN "点击查看" 广告 ----
_CSDN_AD_PATTERN = re.compile(r"\[点击查看\]\(https?://mall\.csdn\.net/[^\)]+\)")

# ---- 纯数字统计行（如 "17"、"1k" 单独成行）----
_STAT_NUMBER_LINE = re.compile(r"^[\s·]+\d+[kK]?[\s·]*$")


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
    remove_blog_chrome_enabled: bool = True,
    normalize_whitespace_enabled: bool = True,
    remove_boilerplate_enabled: bool = True,
    deduplicate_enabled: bool = True,
) -> str:
    """
    对单段文本执行完整的多步清洗管道，返回干净文本。

    适用于不需要跨页分析的场景（Markdown、TXT、URL 网页解析结果）。
    对于 URL/博客类内容，会额外执行博客外壳剥离。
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

    # ---- 第 5 步：空白规范化（含去连字符、CJK空格）----
    if normalize_whitespace_enabled:
        text = _dehyphenate(text)
        text = _normalize_cjk_spaces(text)
        text = _normalize_whitespace(text)

    # ---- 第 6 步：博客外壳剥离（仅博客/URL 类内容）----
    if remove_blog_chrome_enabled and _has_blog_chrome(text):
        text = _remove_blog_chrome(text)

    # ---- 第 7 步：模板文本移除 ----
    if remove_boilerplate_enabled:
        text = _remove_boilerplate(text)

    # ---- 第 8 步：相邻段落去重 ----
    if deduplicate_enabled:
        text = _deduplicate_paragraphs(text)

    return text.strip()


def preprocess_pages(
    docs: list[Document],
    **kwargs,
) -> tuple[list[Document], dict]:
    """
    对解析后的 LangChain Document 列表执行批量清洗。

    与 preprocess_text() 的区别：
        - 增加了页眉/页脚检测（仅在 >= 3 个 Document 时触发）
        - 增加了空内容过滤
        - 保留并传递原始 metadata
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

    original_texts = [doc.page_content for doc in docs]
    total_pages = len(docs)

    # ---- 跨页分析：页眉页脚检测 ----
    enable_header_footer = kwargs.get("remove_headers_footers_enabled", True)
    if enable_header_footer and total_pages >= 3:
        header_patterns, footer_patterns = _detect_header_footer_patterns(original_texts)
    else:
        header_patterns, footer_patterns = set(), set()

    # 判断是否 URL/博客类内容（单页、含博客特征）
    is_blog_like = total_pages == 1 and _has_blog_chrome(original_texts[0])

    # ---- 逐页执行清洗管道 ----
    cleaned_texts: list[str] = []
    for text in original_texts:
        original_len = len(text)

        if not text or not text.strip():
            cleaned_texts.append("")
            continue

        # 1-4: 基础清洗
        text = _normalize_unicode(text)
        text = _remove_control_chars(text)
        text = _remove_garbled_text(text)
        text = _remove_page_numbers(text)

        # 5: 页眉页脚移除（仅 PDF 多页场景）
        if header_patterns or footer_patterns:
            before_hf = len(text.split("\n"))
            text = _remove_header_footer_lines(text, header_patterns, footer_patterns)
            stats["header_footer_lines"] += max(0, before_hf - len(text.split("\n")))

        # 6: 空白规范化
        text = _dehyphenate(text)
        text = _normalize_cjk_spaces(text)
        text = _normalize_whitespace(text)

        # 7: 博客外壳剥离（URL 内容）
        if is_blog_like:
            text = _remove_blog_chrome(text)

        # 8: 模板文本移除
        text = _remove_boilerplate(text)

        # 9: 段落去重
        before_dedup_paras = len(text.split("\n\n"))
        text = _deduplicate_paragraphs(text)
        stats["duplicate_paragraphs"] += max(0, before_dedup_paras - len(text.split("\n\n")))

        stats["removed_chars"] += max(0, original_len - len(text))
        cleaned_texts.append(text.strip())

    # ---- 空页面过滤 ----
    cleaned_docs: list[Document] = []
    for i, doc in enumerate(docs):
        cleaned_text = cleaned_texts[i]
        if not cleaned_text or len(cleaned_text) < MIN_PAGE_CONTENT_LENGTH:
            stats["removed_pages"] += 1
            continue
        cleaned_docs.append(Document(
            page_content=cleaned_text,
            metadata={
                **doc.metadata,
                "page_num": doc.metadata.get("page_num", i + 1),
                "preprocessed": True,
            },
        ))

    return cleaned_docs, stats


# ============================================================================
# 步骤 1：Unicode 标准化
# ============================================================================

def _normalize_unicode(text: str) -> str:
    """NFC 标准化 + 移除不可见字符（零宽字符、BOM、软连字符等）。"""
    text = unicodedata.normalize("NFC", text)
    text = _UNICODE_INVISIBLE_PATTERN.sub("", text)
    return text


# ============================================================================
# 步骤 2：控制字符清理
# ============================================================================

def _remove_control_chars(text: str) -> str:
    """移除 C0/C1 控制字符，保留 \\n \\t \\r。"""
    def _keep_or_drop(match: re.Match) -> str:
        ch = match.group(0)
        return ch if ch in ("\n", "\t", "\r") else ""
    return _CONTROL_CHAR_PATTERN.sub(_keep_or_drop, text)


# ============================================================================
# 步骤 3：乱码文本检测与移除
# ============================================================================

def _remove_garbled_text(text: str) -> str:
    """逐行检测乱码，移除乱码行，保留空行作为段落分隔。"""
    lines = text.split("\n")
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned.append(line)
            continue
        if _is_garbled_line(stripped):
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


def _is_garbled_line(line: str) -> bool:
    """多维度判断单行是否为乱码。"""
    if not line:
        return False
    total = len(line)

    # 规则 1：替换字符 � 过多
    if line.count("�") >= 3:
        return True

    # 规则 2：私有区字符比例过高（使用 ord 比较，避免源码中嵌入 PUA 字符）
    pua_count = sum(1 for c in line if 0xE000 <= ord(c) <= 0xF8FF)
    if pua_count / total >= GARBLED_CHAR_RATIO_THRESHOLD:
        return True

    # 规则 3：正常可打印字符比例过低
    normal_count = sum(1 for c in line if _is_normal_char(c))
    if normal_count / total < (1.0 - GARBLED_CHAR_RATIO_THRESHOLD):
        return True

    # 规则 4：连续重复非字母数字字符（如 □□□□□□）
    if _has_excessive_repeats(line):
        return True

    return False


def _is_normal_char(ch: str) -> bool:
    """判断单个字符是否为正常可打印字符。"""
    cp = ord(ch)
    if ch in (" ", "\t", "　"):
        return True
    if 0x20 <= cp <= 0x7E:      # ASCII printable
        return True
    if 0xA0 <= cp <= 0xFF:      # Latin-1 supplement
        return True
    if 0x0100 <= cp <= 0x024F:  # Latin Extended
        return True
    if 0x0370 <= cp <= 0x04FF:  # Greek + Cyrillic
        return True
    if 0x2000 <= cp <= 0x206F:  # General Punctuation
        return True
    if 0x2070 <= cp <= 0x209F:  # Superscripts/Subscripts
        return True
    if 0x20A0 <= cp <= 0x20CF:  # Currency Symbols
        return True
    if 0x2100 <= cp <= 0x214F:  # Letterlike Symbols
        return True
    if 0x2190 <= cp <= 0x21FF:  # Arrows
        return True
    if 0x2200 <= cp <= 0x22FF:  # Math Operators
        return True
    if 0x25A0 <= cp <= 0x25FF:  # Geometric Shapes
        return True
    if 0x2700 <= cp <= 0x27BF:  # Dingbats
        return True
    if 0x3000 <= cp <= 0x303F:  # CJK Symbols
        return True
    if 0x3040 <= cp <= 0x30FF:  # Hiragana + Katakana
        return True
    if 0x3400 <= cp <= 0x4DBF:  # CJK Ext-A
        return True
    if 0x4E00 <= cp <= 0x9FFF:  # CJK Unified Ideographs
        return True
    if 0xAC00 <= cp <= 0xD7AF:  # Hangul
        return True
    if 0xFF00 <= cp <= 0xFFEF:  # Halfwidth/Fullwidth
        return True
    if 0xF900 <= cp <= 0xFAFF:  # CJK Compatibility
        return True
    return False


def _has_excessive_repeats(line: str) -> bool:
    """检测连续 ≥6 个相同非字母数字符号。"""
    return bool(re.search(r"([^\w\s一-鿿])\1{5,}", line))


# ============================================================================
# 步骤 4：页码移除
# ============================================================================

def _remove_page_numbers(text: str) -> str:
    """移除独立成行的页码（仅匹配明确有页码装饰的模式）。"""
    lines = text.split("\n")
    kept: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            kept.append(line)
            continue
        if len(stripped) > PAGE_NUMBER_MAX_LENGTH:
            kept.append(line)
            continue
        if _matches_page_number(stripped):
            continue
        kept.append(line)
    return "\n".join(kept)


def _matches_page_number(line: str) -> bool:
    """检查单行是否匹配页码模式。"""
    for pat in _PAGE_NUMBER_PATTERNS:
        if pat.match(line):
            return True
    return False


# ============================================================================
# 步骤 5：页眉页脚检测与移除（跨页分析）
# ============================================================================

def _detect_header_footer_patterns(texts: list[str]) -> tuple[set[str], set[str]]:
    """跨页频率分析，返回高频页眉/页脚行集合。"""
    from collections import Counter
    import math

    total = len(texts)
    if total < 3:
        return set(), set()

    header_counter = Counter()
    footer_counter = Counter()

    for text in texts:
        if not text or not text.strip():
            continue
        lines = text.strip().split("\n")
        for line in lines[:HEADER_LINES]:
            normalized = _normalize_header_footer_line(line)
            if normalized:
                header_counter[normalized] += 1
        for line in lines[-FOOTER_LINES:]:
            normalized = _normalize_header_footer_line(line)
            if normalized:
                footer_counter[normalized] += 1

    threshold = max(2, math.ceil(total * HEADER_FOOTER_FREQ_THRESHOLD))
    headers = {line for line, cnt in header_counter.items() if cnt >= threshold}
    footers = {line for line, cnt in footer_counter.items() if cnt >= threshold}
    return headers, footers


def _normalize_header_footer_line(line: str) -> Optional[str]:
    """归一化候选页眉/页脚行。"""
    line = line.strip()
    if not line or len(line) <= 3:
        return None
    normalized = re.sub(r"\d+", "#", line)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _remove_header_footer_lines(
    text: str, header_patterns: set[str], footer_patterns: set[str],
) -> str:
    """从单页中移除匹配页眉/页脚模式的行。"""
    if not text or not text.strip():
        return text
    lines = text.strip().split("\n")
    total = len(lines)
    if total == 0:
        return text

    keep = [True] * total
    for i in range(min(HEADER_LINES, total)):
        n = _normalize_header_footer_line(lines[i])
        if n and n in header_patterns:
            keep[i] = False
    footer_start = max(HEADER_LINES, total - FOOTER_LINES)
    for i in range(footer_start, total):
        n = _normalize_header_footer_line(lines[i])
        if n and n in footer_patterns:
            keep[i] = False
    return "\n".join(line for line, ok in zip(lines, keep) if ok)


# ============================================================================
# 步骤 6：空白规范化（去连字符 + CJK 空格 + 压缩空行）
# ============================================================================

def _dehyphenate(text: str) -> str:
    """修复 PDF 行尾连字符断词：prepro-\ncessing → preprocessing。"""
    # 多次迭代以处理连续多行断词
    for _ in range(5):
        new_text = _DEHYPHENATION_PATTERN.sub(r"\1\2", text)
        if new_text == text:
            break
        text = new_text
    return text


def _normalize_cjk_spaces(text: str) -> str:
    """移除 CJK 字符之间的多余空格（PDF 提取常见 artifact）。"""
    # 多次迭代以处理长序列
    for _ in range(5):
        new_text = _CJK_INTER_CHAR_SPACE.sub(r"\1\2", text)
        if new_text == text:
            break
        text = new_text
    return text


def _normalize_whitespace(text: str) -> str:
    """
    规范化空白字符：
    1. 统一换行符 → \n
    2. Tab → 空格
    3. 压缩 ≥3 个连续换行 → 双换行（段落分隔）
    4. 行内连续空格 → 单个空格
    5. 去除每行尾部的多余空白（保留行首缩进）
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\t", " ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    # 只去除行尾空白，保留行首缩进（对代码块友好）
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines)


# ============================================================================
# 步骤 7：博客外壳剥离
# ============================================================================

def _has_blog_chrome(text: str) -> bool:
    """快速检测文本是否包含博客平台外壳特征。"""
    lines = text.split("\n")
    score = 0
    for line in lines[:min(BLOG_CHROME_HEAD_LINES, len(lines))]:
        stripped = line.strip()
        if not stripped:
            continue
        if _is_blog_header_line(stripped):
            score += 1
        if score >= 1:
            return True
    # Also check footer patterns for short blog detection
    tail_start = max(0, len(lines) - min(BLOG_CHROME_TAIL_LINES, len(lines)))
    for line in lines[tail_start:]:
        stripped = line.strip()
        if not stripped:
            continue
        if _is_blog_footer_line(stripped):
            score += 1
        if score >= 1:
            return True
    return False


def _remove_blog_chrome(text: str) -> str:
    """
    剥离博客平台外壳，保留正文内容。

    策略（全文档扫描 + 上下文感知）：
    1. 全行扫描，标记所有匹配博客模式的"候选噪声行"
    2. 根据上下文判断是否真正移除：
       - 头部区域（文档前部，连续噪声行）→ 移除
       - 中部区域（文章正文之间）→ 仅移除周围都是噪声/空行的独立 UI 行
       - 尾部区域（文档后部，连续噪声行）→ 移除
    3. 清理图片/链接语法
    """
    lines = text.split("\n")
    total = len(lines)
    if total == 0:
        return text

    # ---- 第一遍：标记每一行的类型 ----
    # line_type: 'noise' | 'content' | 'blank'
    line_type: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            line_type.append("blank")
        elif _is_any_blog_chrome_line(stripped) or _is_standalone_blog_ui(stripped):
            line_type.append("noise")
        else:
            line_type.append("content")

    # ---- 第二遍：找到正文区域边界 ----
    # 正文开始：第一个连续 ≥2 行 content 的区域
    body_start = 0
    content_run = 0
    for i in range(total):
        if line_type[i] == "content":
            content_run += 1
            if content_run >= 2 and body_start == 0:
                body_start = i - 1  # 包含前一行
                break
        else:
            content_run = 0

    # 正文结束：从末尾向前，第一个连续 ≥2 行 content 的区域
    body_end = total
    content_run = 0
    for i in range(total - 1, -1, -1):
        if line_type[i] == "content":
            content_run += 1
            if content_run >= 2 and body_end == total:
                body_end = i + 2  # 包含后一行
                break
        else:
            content_run = 0

    # 如果没找到正文区域 → 全文档扫描移除所有噪声行
    if body_start == 0 or body_end == total:
        keep = [True] * total
        for i in range(total):
            if line_type[i] == "noise":
                keep[i] = False
        # ---- 构建结果 ----
        result_lines = [line for line, ok in zip(lines, keep) if ok]
        result = "\n".join(result_lines)
    else:
        # ---- 第三遍：根据区域决定是否移除 ----
        keep = [True] * total
        for i in range(total):
            if line_type[i] != "noise":
                continue

            if i < body_start:
                # 头部噪声 → 移除
                keep[i] = False
            elif i >= body_end:
                # 尾部噪声 → 移除
                keep[i] = False
            else:
                # 中部：孤立的博客外壳行（周围是噪声/空行）→ 移除
                stripped = lines[i].strip()
                if _is_any_blog_chrome_line(stripped):
                    prev_type = line_type[i - 1] if i > 0 else "blank"
                    next_type = line_type[i + 1] if i < total - 1 else "blank"
                    if prev_type in ("noise", "blank") and next_type in ("noise", "blank"):
                        keep[i] = False

        # ---- 第四遍：构建结果 ----
        result_lines = [line for line, ok in zip(lines, keep) if ok]
        result = "\n".join(result_lines)

    # 清理图片/链接/广告（两种路径共用）
    result = _MARKDOWN_IMAGE_PATTERN.sub("", result)
    result = _CSDN_GEO_PATTERN.sub("", result)
    result = _CSDN_AD_PATTERN.sub("", result)
    result = _MARKDOWN_LINK_PATTERN.sub(r"\1", result)

    # 清理多余空行
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def _is_any_blog_chrome_line(line: str) -> bool:
    """判断单行是否为任何类型的博客外壳内容。"""
    if not line:
        return False
    return (
        _is_blog_header_line(line)
        or _is_blog_footer_line(line)
        or _is_pure_noise_line(line)
        or _is_standalone_blog_ui(line)
    )


def _is_standalone_blog_ui(line: str) -> bool:
    """判断单行是否为独立的博客 UI 元素（标签、收藏数、评论等）。"""
    if not line:
        return False
    # 标签行："标签" 单独一行，或 "#tag" 列表
    if re.match(r"^(标签|Tags?)[：:]*\s*$", line):
        return True
    # 博客操作 UI："点赞收藏" / "觉得还不错? 一键收藏"
    if re.match(r"^(点赞|踩|收藏|分享|举报|一键收藏|觉得还不错|赞|喜欢).*$", line):
        return True
    # 评论入口
    if re.match(r"^(评论|参与评论|发表评论|Comments?)\s*$", line):
        return True
    # "订阅专栏" 等
    if re.match(r"^(订阅专栏|订阅该专栏|查看详情)\s*$", line):
        return True
    # CSDN 博客等级/码龄
    if re.match(r"^(码龄\d+年|博客等级|博客专家|关注|私信)\s*$", line):
        return True
    # 分类专栏标题行
    if re.match(r"^(分类专栏|专栏目录|大家在看|TA的精选|TA的创作历程|热门文章|推荐阅读|相关推荐)\s*$", line):
        return True
    # "展开全部" / "收起"
    if re.match(r"^(展开全部|收起|查看更多|加载更多)\s*$", line):
        return True
    return False


def _is_blog_header_line(line: str) -> bool:
    """判断单行是否为博客头部元信息。"""
    if not line:
        return False
    for pat in _BLOG_HEADER_PATTERNS:
        if pat.search(line):
            return True
    return False


def _is_blog_footer_line(line: str) -> bool:
    """判断单行是否为博客底部推荐/导航。"""
    if not line:
        return False
    for pat in _BLOG_FOOTER_PATTERNS:
        if pat.search(line):
            return True
    return False


def _is_pure_noise_line(line: str) -> bool:
    """判断单行是否为纯噪声（统计数字、纯图标行等）。"""
    if not line:
        return False
    # 纯统计数字行
    if _STAT_NUMBER_LINE.match(line):
        return True
    # 只包含图片 Markdown 语法
    if _MARKDOWN_IMAGE_PATTERN.search(line):
        remaining = _MARKDOWN_IMAGE_PATTERN.sub("", line).strip()
        if not remaining or len(remaining) < 3:
            return True
    # CSDN 图标+数字行（如点赞/收藏 UI）
    # 检测特征：包含 csdnimg.cn 图片 URL + 仅含数字/标点/空白
    if "csdnimg.cn" in line:
        cleaned = re.sub(r"!\[.*?\]\(https?://[^\)]+\)", "", line)
        cleaned = cleaned.strip()
        # 移除图片后只剩数字/标点/空白则为纯 UI 行
        if re.match(r"^[\s\d\.·,，、;；:：!！?？\-—+\-*/|\\·]+$", cleaned):
            return True
    return False


# ============================================================================
# 步骤 8：模板文本移除
# ============================================================================

def _remove_boilerplate(text: str) -> str:
    """逐行匹配预定义的模板/广告/声明模式，移除匹配行。"""
    lines = text.split("\n")
    kept: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            kept.append(line)
            continue
        if _matches_boilerplate(stripped):
            continue
        kept.append(line)
    return "\n".join(kept)


def _matches_boilerplate(line: str) -> bool:
    """判断单行是否匹配模板文本模式。"""
    for pat in _BOILERPLATE_PATTERNS:
        if pat.search(line):
            return True
    return False


# ============================================================================
# 步骤 9：相邻段落去重
# ============================================================================

def _deduplicate_paragraphs(text: str) -> str:
    """相邻段落模糊去重，保留较长版本。"""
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
        if i + 1 < len(paragraphs):
            nxt = paragraphs[i + 1].strip()
            if nxt and _similarity(current, nxt) >= DEDUP_SIMILARITY_THRESHOLD:
                deduped.append(current if len(current) >= len(nxt) else nxt)
                i += 2
                continue
        deduped.append(current)
        i += 1
    return "\n\n".join(deduped)


def _similarity(a: str, b: str) -> float:
    """SequenceMatcher 相似度，长度差异 >5x 快速短路。"""
    if not a or not b:
        return 0.0
    if max(len(a), len(b)) > min(len(a), len(b)) * 5:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


# ============================================================================
# 辅助工具
# ============================================================================

def estimate_preprocess_savings(docs: list[Document]) -> dict:
    """预估预处理可节省的资源量（不实际执行清洗）。"""
    total_chars = sum(len(doc.page_content) for doc in docs)
    estimated_noise_ratio = 0.0
    for doc in docs:
        text = doc.page_content
        lines = text.split("\n")
        noisy = sum(
            1 for line in lines
            if (
                (line.strip() and len(line.strip()) <= PAGE_NUMBER_MAX_LENGTH
                 and _matches_page_number(line.strip()))
                or _matches_boilerplate(line.strip())
                or _is_garbled_line(line.strip())
                or _is_blog_header_line(line.strip())
                or _is_blog_footer_line(line.strip())
                or _is_pure_noise_line(line.strip())
            )
        )
        if lines:
            estimated_noise_ratio += noisy / len(lines)
    if docs:
        estimated_noise_ratio /= len(docs)

    estimated_chars_removed = int(total_chars * estimated_noise_ratio)
    estimated_embedding_savings = max(1, estimated_chars_removed // (512 * 2))
    return {
        "total_chars": total_chars,
        "estimated_noise_ratio": round(estimated_noise_ratio, 3),
        "estimated_chars_removed": estimated_chars_removed,
        "estimated_embedding_savings": estimated_embedding_savings,
    }
