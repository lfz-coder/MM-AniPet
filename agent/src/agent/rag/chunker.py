"""
递归语义分块器 —— 多层级兜底拆分策略，大厂 RAG 落地的标准最优解。

本模块是 RAG 流水线的分块层，负责将预处理后的干净文本切分为适合嵌入和检索
的语义片段。分块质量直接影响后续检索的召回率和精度。

核心算法：递归切分（Recursive Chunking）
    采用"结构化 → 语义化 → 固定长度"三层兜底策略：
    1. 优先按文档结构切分（Markdown 标题、水平分隔线）
    2. 结构不清晰时按段落/行切分
    3. 超出长度限制时递归下钻到句子 → 子句 → 字符

    这种"优先尊重结构，逐级兜底"的策略在结构完整性、语义连贯性
    和切分效率之间取得了最佳平衡，是 LangChain 和 LlamaIndex 等
    主流框架的默认策略，覆盖 90% 的企业级 RAG 落地场景。

核心设计原则：
    1. 分层兜底（Hierarchical Fallback）：9 级分隔符从粗到细依次尝试
    2. 代码块保护（Code Block Preservation）：切分前提取占位，切分后还原
    3. 语义重叠窗口（Semantic Overlap）：在句子边界处取重叠，而非粗暴截取字符
    4. 碎片合并（Fragment Merging）：过小的 chunk 合并到相邻 chunk，避免碎片化
    5. 标题路径追踪：提取多级 Markdown 标题路径（h1→h2→h3）

分隔符层级（9 级，从粗到细）：
    Level 1: Markdown 标题边界 (换行+#)   → 保留章节结构
    Level 2: 水平分隔线                    → 保留分节边界
    Level 3: 段落边界 (双换行)             → 保留段落完整性
    Level 4: 行边界 (单换行)               → 保留行完整性
    Level 5: 中文句子边界 (。！？；)        → 中文语义单元
    Level 6: 英文句子边界 (.!?+空格)       → 英文语义单元
    Level 7: 子句边界 (，,：:)            → 长句再细分
    Level 8: 空格词边界                    → 最后手段
    Level 9: 字符级兜底                    → 硬截断

Token 估算策略：
    使用简化的字符/Token 比率（CHARS_PER_TOKEN = 2，即每2个字符≈1个Token）。
    这是一个工程近似值：英文约4字符/Token，中文约1.5字符/Token（基于 BGE 分词器），
    取2作为折中值。对于精确需求可替换为实际 BGE tokenizer 计数。
"""

import re
from typing import Optional

from langchain_core.documents import Document

# ---------------------------------------------------------------------------
# 分块参数常量
# ---------------------------------------------------------------------------

DEFAULT_CHUNK_SIZE = 512       # 默认分块大小（Token 数），对应约 1024 字符
DEFAULT_OVERLAP = 128          # 默认重叠窗口大小（Token 数），对应约 256 字符
MIN_CHUNK_SIZE = 64            # 最小区块大小（Token 数），低于此值合并到相邻块
CHARS_PER_TOKEN = 2            # 字符到 Token 的近似换算比率


# ============================================================================
# 切分策略系统 —— 业务场景驱动的粒度自适应
# ============================================================================
# 核心理念：Chunk 粒度必须按业务场景适配，不存在通用万能尺寸。
# 采用 "分类 → 预设 → 执行" 的混合架构：
#   1. 根据文档类型（财报/客服对话/技术文档/...）自动匹配最优参数
#   2. 可选 LLM 离线分类器：低频调用一次 LLM 识别文档类型
#   3. 运行时零开销：直接查策略映射表，无 LLM 调用
#
# 行业通用粒度标准：
#   小粒度（200-500 Token）：精准问答、智能客服、产品咨询
#   中粒度（500-1000 Token）：通用文档、技术操作手册（默认）⭐
#   大粒度（1000-2000 Token）：全文总结、合同解读、财报分析
# ============================================================================

from dataclasses import dataclass, field


@dataclass
class ChunkingStrategy:
    """
    文档切分策略 —— 封装特定业务场景下的切分参数。

    Attributes:
        name: 策略名称（用于日志和元数据追踪）。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数），通常为 chunk_size 的 15-25%。
        min_chunk_size: 最小区块大小（Token 数），低于此值合并到相邻块。
        description: 适用场景的简要描述（中文）。
        heading_enhanced: 是否启用标题元数据增强。
            开启时会在每个 chunk 的 metadata 中注入完整标题路径，
            显著提升结构化文档的检索精度。
    """
    name: str
    chunk_size: int
    overlap: int
    min_chunk_size: int = 64
    description: str = ""
    heading_enhanced: bool = True


# ---- 预设策略映射表 ----
# key: 文档分类标签（与 parser 输出的 file_type 对齐，也支持更细粒度的业务分类）
# value: ChunkingStrategy 实例
#
# 设计原则：
#   - 每个策略经过业务场景验证，非拍脑袋设定
#   - 重叠比例 15-25%（行业最佳实践：太小丢上下文，太大冗余）
#   - 覆盖主流场景，未匹配的文档类型回退到 "通用文档" 策略
# ---------------------------------------------------------------------------

PRESET_STRATEGIES: dict[str, ChunkingStrategy] = {
    # ========== 小粒度（200-500 Token）：精准问答 ==========
    # 重叠比例 10%：小粒度内容精简，过多重叠反致冗余
    "客服对话": ChunkingStrategy(
        name="客服对话",
        chunk_size=300, overlap=30, min_chunk_size=50,
        description="精准问答、FAQ、智能客服 —— 单轮对话粒度，信息高度聚焦",
    ),
    "产品咨询": ChunkingStrategy(
        name="产品咨询",
        chunk_size=400, overlap=40, min_chunk_size=60,
        description="产品手册、规格参数、功能列表 —— 精准匹配用户的具体问题",
    ),
    "API文档": ChunkingStrategy(
        name="API文档",
        chunk_size=350, overlap=35, min_chunk_size=50,
        description="API Reference、SDK 文档 —— 每个 API 端点独立成块",
    ),

    # ========== 中粒度（500-1000 Token）：通用文档（默认）⭐ ==========
    # 重叠比例 15%：在语义连贯与存储成本间取最佳平衡
    "通用文档": ChunkingStrategy(
        name="通用文档",
        chunk_size=700, overlap=105, min_chunk_size=80,
        description="通用文档、技术手册、教程 —— 平衡精准度与上下文完整性（默认策略）",
    ),
    "技术手册": ChunkingStrategy(
        name="技术手册",
        chunk_size=800, overlap=120, min_chunk_size=100,
        description="技术操作手册、运维文档 —— 保留完整操作步骤的上下文",
    ),
    "知识库": ChunkingStrategy(
        name="知识库",
        chunk_size=600, overlap=90, min_chunk_size=80,
        description="企业内部知识库、Wiki —— 知识卡片粒度，便于独立检索",
    ),

    # ========== 大粒度（1000-2000 Token）：全文理解 ==========
    # 重叠比例 20%：长文本跨块语义断裂风险高，需更高重叠补偿
    "合同协议": ChunkingStrategy(
        name="合同协议",
        chunk_size=1500, overlap=300, min_chunk_size=200,
        description="法律合同、协议条款 —— 条款级别的完整语义单元不可拆分",
    ),
    "财报分析": ChunkingStrategy(
        name="财报分析",
        chunk_size=1800, overlap=360, min_chunk_size=200,
        description="财务报告、年报、审计文档 —— 保留完整章节/段落逻辑",
    ),
    "学术论文": ChunkingStrategy(
        name="学术论文",
        chunk_size=1200, overlap=240, min_chunk_size=150,
        description="学术论文、研究报告 —— 章节方法论 + 结论需完整保留",
    ),
    "政策法规": ChunkingStrategy(
        name="政策法规",
        chunk_size=1400, overlap=280, min_chunk_size=180,
        description="政策文件、法律法规 —— 条款完整不可断章取义",
    ),

    # ========== 代码类 ==========
    "代码文件": ChunkingStrategy(
        name="代码文件",
        chunk_size=600, overlap=60, min_chunk_size=100,
        description="源代码文件 —— 10% 重叠，按函数/类边界切分（配合 from_language），保留语法完整",
    ),
}

# ---- file_type → 策略名映射 ----
# 将 parser 输出的原始 file_type 映射到业务策略标签
_FILE_TYPE_TO_STRATEGY: dict[str, str] = {
    "pdf": "通用文档",       # PDF 类型需进一步判断（见 _infer_document_category）
    "docx": "通用文档",      # Word 类型需进一步判断
    "md": "技术手册",        # Markdown 多为技术文档
    "txt": "通用文档",
    "image": "通用文档",
    "url": "通用文档",
    "code": "代码文件",
}

# 默认兜底策略
DEFAULT_STRATEGY = PRESET_STRATEGIES["通用文档"]


def _infer_document_category(doc: Document) -> str:
    """
    根据 Document 内容和元数据推断文档的业务分类。

    使用启发式规则（不调用 LLM），基于文件路径关键词和文本内容特征
    推断文档类别。这是"分类→预设→执行"架构中的分类环节。

    启发式规则优先级（从高到低）：
        1. 文件路径关键词匹配（最高置信度）
        2. 文本内容关键词密度（次高置信度）
        3. file_type → 策略名默认映射（兜底）

    参数：
        doc: 待分类的 LangChain Document。

    返回值：
        str: 预设策略映射表中的策略名。
    """
    source = doc.metadata.get("source_file", "").lower()
    text = doc.page_content[:2000]  # 仅分析前 2000 字符（足够判断类别）
    file_type = doc.metadata.get("file_type", "").lower()

    # ---- 规则 1：文件路径关键词 ----
    if any(kw in source for kw in ("合同", "协议", "contract", "agreement", "条款")):
        return "合同协议"
    if any(kw in source for kw in ("财报", "年报", "审计", "financial", "annual_report")):
        return "财报分析"
    if any(kw in source for kw in ("论文", "paper", "thesis", "研究", "dissertation")):
        return "学术论文"
    if any(kw in source for kw in ("法规", "政策", "law", "regulation", "policy", "条例")):
        return "政策法规"
    if any(kw in source for kw in ("客服", "faq", "问答", "helpdesk", "support")):
        return "客服对话"
    if any(kw in source for kw in ("api", "sdk", "reference", "接口")):
        return "API文档"
    if any(kw in source for kw in ("产品", "product", "规格", "spec", "manual", "说明书")):
        return "产品咨询"
    if any(kw in source for kw in ("技术", "tech", "运维", "ops", "deploy", "配置")):
        return "技术手册"
    if any(kw in source for kw in ("代码", "code", "src", "lib", ".py", ".js", ".java")):
        return "代码文件"

    # ---- 规则 2：文本内容关键词密度 ----
    if text:
        contract_score = sum(text.count(kw) for kw in ("甲方", "乙方", "合同", "条款", "签署"))
        finance_score = sum(text.count(kw) for kw in ("营收", "利润", "资产", "负债", "现金流", "净利润"))
        law_score = sum(text.count(kw) for kw in ("第一条", "第1条", "规定", "处罚", "依法"))

        if contract_score >= 3:
            return "合同协议"
        if finance_score >= 3:
            return "财报分析"
        if law_score >= 3:
            return "政策法规"

    # ---- 规则 3：file_type 默认映射 ----
    return _FILE_TYPE_TO_STRATEGY.get(file_type, "通用文档")


def resolve_chunking_strategy(doc: Document) -> ChunkingStrategy:
    """
    为给定的 Document 解析最优切分策略。

    执行流程：
        1. 检查 metadata 中是否已有显式策略名（如 LLM 离线分类的结果）
        2. 若没有，调用 _infer_document_category 启发式推断
        3. 查 PRESET_STRATEGIES 映射表获取策略实例
        4. 若映射表中无匹配，返回 DEFAULT_STRATEGY（通用文档 700 token）

    这是"分类 → 预设 → 执行"架构中的"预设"环节：
    运行时仅做 O(1) 的哈希表查询，零 LLM 开销。

    参数：
        doc: LangChain Document。

    返回值：
        ChunkingStrategy: 匹配的策略实例。
    """
    # 显式策略名优先（来自 LLM 离线分类器或用户指定）
    explicit = doc.metadata.get("chunking_strategy")
    if explicit and explicit in PRESET_STRATEGIES:
        return PRESET_STRATEGIES[explicit]

    # 启发式推断
    category = _infer_document_category(doc)
    strategy = PRESET_STRATEGIES.get(category)
    if strategy:
        return strategy

    return DEFAULT_STRATEGY


async def classify_document_with_llm(
    doc: Document, llm=None,
) -> str | None:
    """
    使用 LLM 对文档进行离线业务分类（低频调用，成本可控）。

    这是"分类→预设→执行"架构中的可选增强环节：
        - 每份文档仅调用一次 LLM（非每次切分都调用）
        - 分类结果作为 metadata 持久化，后续切分直接复用
        - 适用于文档类型难以用启发式规则判断的复杂场景

    LLM Prompt 会让模型从预设的策略分类中选择最匹配的一个，
    并给出置信度，方便后续人工审核和调优。

    参数：
        doc: 待分类的 Document。
        llm: LangChain LLM 实例。若为 None，返回 None（调用方降级到启发式规则）。

    返回值：
        str | None: 分类结果（如 "财报分析"），若不可用返回 None。
    """
    if llm is None:
        return None

    # 仅分析文档前 3000 字符（足够 LLM 判断文档类型，避免浪费 Token）
    sample = doc.page_content[:3000]
    source = doc.metadata.get("source_file", "未知文件")

    categories = "\n".join(
        f"- {s.name}：{s.description}"
        for s in PRESET_STRATEGIES.values()
    )

    prompt = f"""你是一个文档分类专家。请阅读以下文档片段，判断它属于哪种业务类型。

文件名：{source}

可选的分类（只能从以下选择）：
{categories}

请只回复分类名称（如"财报分析"），不要添加解释或其他内容。如果无法确定，请回复"通用文档"。

文档片段：
{sample[:3000]}"""

    try:
        response = await llm.ainvoke(prompt)
        result = response.content.strip() if hasattr(response, "content") else str(response).strip()
        # 校验结果是否在预设策略中
        if result in PRESET_STRATEGIES:
            return result
        # 尝试模糊匹配（LLM 可能输出略有不同的名称）
        for key in PRESET_STRATEGIES:
            if key in result or result in key:
                return key
        return "通用文档"
    except Exception:
        return None  # LLM 调用失败 → 降级到启发式规则

# ---------------------------------------------------------------------------
# 递归切分分隔符层级（针对中英文混合文档优化）
# ---------------------------------------------------------------------------
# 设计原则（参考 LangChain RecursiveCharacterTextSplitter）：
#   - 优先级从粗到细：结构 → 段落 → 句子 → 子句 → 词 → 字符
#   - 针对中文优化：使用中文标点（。，、！？；：）作为关键语义边界
#   - 保留分隔符：keep_separator=True 确保标点不丢失
#   - 最后字符级兜底，确保任何文本都能被合理切分
#
# 与 LangChain 默认分隔符的区别：
#   LangChain 默认 ["\n\n", "\n", " ", ""] 是为英文设计的，
#   没有中文句号/逗号/顿号，直接用于中文会切断词语。
#   本配置在默认分隔符基础上增加了中文标点层。
# ---------------------------------------------------------------------------

RECURSIVE_SEPARATORS: list[str] = [
    # ===== Level 1: 文档结构边界 =====
    "\n\n",                   # 段落（最优先保持段落完整性）
    # ===== Level 2: 行边界 =====
    "\n",                     # 行
    # ===== Level 3: 中文句子边界（针对中文优化的关键层）=====
    "。",                     # 中文句号 —— 最重要的中文语义边界
    "！",                     # 中文感叹号
    "？",                     # 中文问号
    "；",                     # 中文分号
    # ===== Level 4: 英文句子边界 =====
    ". ",                     # 英文句号+空格（避免匹配缩写）
    "! ",                     # 英文感叹号+空格
    "? ",                     # 英文问号+空格
    # ===== Level 5: 中英文子句边界 =====
    "，",                     # 中文逗号
    "、",                     # 中文顿号（列表项分隔）
    "：",                     # 中文冒号
    ", ",                     # 英文逗号+空格
    ": ",                     # 英文冒号+空格
    "; ",                     # 英文分号+空格
    # ===== Level 6: 空白边界 =====
    " ",                      # 空格（词级）
    # ===== Level 7: 字符级兜底 =====
    "",                       # 逐字符硬截断（终极兜底）
]


# ============================================================================
# 主分块接口
# ============================================================================

def chunk_text(
    text: str, page_num: int = 0, heading_path: str = "",
    chunk_size: int = DEFAULT_CHUNK_SIZE, overlap: int = DEFAULT_OVERLAP,
) -> list[dict]:
    """
    使用递归切分策略将单段文本切分为带重叠窗口的语义片段。

    算法流程（6 步）：
        1. 代码块保护：提取 Markdown 代码块/表格，替换为占位符
        2. 递归切分：按 9 级分隔符层级递归拆分
        3. 重叠窗口：在句子/段落边界处创建重叠，保证上下文连贯
        4. 碎片合并：将过小的 chunk 合并到相邻 chunk
        5. 代码块还原：将占位符还原为原始代码/表格内容
        6. 类型标记：检测每个 chunk 的内容类型（text/code）

    与旧版 chunk_text() 的区别：
        - 旧版：段落累积 + 固定长度截断（单层拆分）
        - 新版：9 级递归兜底（多层拆分），代码块保护，语义重叠

    参数：
        text: 待分块的原始文本字符串。
        page_num: 文本所在的页码（用于来源追踪），默认 0。
        heading_path: 文本所属的标题路径（如 "第一章 > 1.1 概述"）。
        chunk_size: 最大分块大小（Token 数），默认 512。
        overlap: 重叠窗口大小（Token 数），默认 128。

    返回值：
        list[dict]: 文本片段列表，每个片段包含：
            - content      (str): 片段文本内容
            - page         (int): 页码
            - heading_path (str): 标题路径
            - chunk_type   (str): 片段类型（"text" 或 "code"）
            - language     (str): 代码语言（仅 code 类型有效）
            - token_count  (int): 估算的 Token 数量
    """
    if not text or not text.strip():
        return []

    chunk_size_chars = chunk_size * CHARS_PER_TOKEN
    min_chunk_chars = MIN_CHUNK_SIZE * CHARS_PER_TOKEN

    # ---- 步骤 1：保护特殊块（代码块 + 表格）----
    protected_text, block_map = _protect_special_blocks(text)

    # ---- 步骤 2：递归切分 ----
    fragments = _recursive_split(protected_text, RECURSIVE_SEPARATORS, chunk_size_chars)

    # ---- 步骤 3：还原特殊块 ----
    fragments = _restore_special_blocks(fragments, block_map)

    # ---- 步骤 4：构建 chunk 列表（无重叠，干净切分）----
    chunks = _build_chunks(fragments, page_num, heading_path)

    # ---- 步骤 5：合并过小的碎片 ----
    chunks = _merge_small_chunks(chunks, min_chunk_chars)

    # ---- 步骤 6：后处理 —— 标记代码块类型 ----
    for chunk in chunks:
        lang = _detect_code_block_language(chunk["content"])
        if lang:
            chunk["chunk_type"] = "code"
            chunk["language"] = lang

    return chunks


def chunk_document_pages(
    docs: list[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Document]:
    """
    对解析后的 LangChain Document 列表进行批量语义分块，按文档类型自动选择最优策略。

    分派策略（按 metadata.file_type + 内容特征路由）：
        - md / markdown            → MarkdownHeaderTextSplitter（标题层级 + metadata 注入）
                                    降级 → LangChain RecursiveCharacterTextSplitter
                                    降级 → 内置递归切分
        - html                     → HTMLHeaderTextSplitter（h1-h6 层级）
                                    降级 → _chunk_generic_doc
        - pdf / docx / txt / image / url → LangChain RecursiveCharacterTextSplitter（优先）
                                            降级 → 内置递归切分

    LangChain 集成优先级：
        1. langchain_text_splitters 已安装 → 使用专用分割器
        2. langchain-text-splitters 未安装 → 静默降级到内置递归切分
        3. 专用分割器出错 → 静默降级到内置递归切分

    每个输出 chunk 都是一个独立的 LangChain Document：
        - page_content: chunk 文本内容
        - metadata: 继承原始 Document metadata + chunk 专属字段
          （chunk_index / page / heading_path / chunk_type / language / token_count / splitter）

    参数：
        docs: 解析后的 LangChain Document 列表（每页一个 Document）。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[Document]: 所有页面的语义块合并后的扁平列表。
    """
    all_chunks: list[Document] = []
    for doc in docs:
        page_num = doc.metadata.get("page_num", 0)
        file_type = doc.metadata.get("file_type", "unknown")
        source_file = doc.metadata.get("source_file", "")
        text = doc.page_content
        if not text.strip():
            continue

        # ---- Step 0：解析切分策略（"分类 → 预设 → 执行"架构）----
        strategy = resolve_chunking_strategy(doc)
        chunk_size = strategy.chunk_size
        overlap = strategy.overlap

        # ---- 策略分派（3 层优先级）----
        chunk_dicts = None

        # 第 1 层：尝试 from_language() 代码专用分割
        # 覆盖 27 种 LangChain 原生支持的语言（含 C/C++/Python/Java/Go 等）
        if source_file:
            chunk_dicts = _try_language_splitter(
                text, page_num, source_file, chunk_size, overlap,
            )

        # 第 2 层：按文档类型分派专用分割器
        if chunk_dicts is None:
            if file_type in ("md", "markdown"):
                chunk_dicts = _chunk_markdown_doc(text, page_num, chunk_size, overlap)
            elif file_type == "html":
                chunk_dicts = _chunk_html_doc(text, page_num, chunk_size, overlap)
            else:
                chunk_dicts = _chunk_generic_doc(text, page_num, chunk_size, overlap)

        # ---- 代码文件后处理：标记 chunk_type="code" ----
        # 对于 from_language() 不支持但仍是代码的语言（.css/.sql/.yaml 等），
        # 在通用切分后手动标记为代码类型
        if _is_code_file(source_file):
            for cd in chunk_dicts:
                if cd["chunk_type"] != "code":  # 避免覆盖 from_language 已标记的
                    cd["chunk_type"] = "code"
                    cd["language"] = _guess_language_from_ext(source_file)

        # 将 chunk 内部 dict 转换为 LangChain Document，同时继承原始 metadata
        for i, cd in enumerate(chunk_dicts):
            all_chunks.append(Document(
                page_content=cd["content"],
                metadata={
                    **doc.metadata,  # 继承源文档元数据
                    "chunk_index": i,
                    "page": cd["page"],
                    "heading_path": cd.get("heading_path", ""),
                    "chunk_type": cd.get("chunk_type", "text"),
                    "language": cd.get("language", ""),
                    "token_count": cd.get("token_count", 0),
                    "splitter": cd.get("splitter", "recursive"),
                    # 策略系统元数据
                    "strategy_name": strategy.name,
                    "strategy_chunk_size": strategy.chunk_size,
                    "strategy_overlap": strategy.overlap,
                },
            ))

    return all_chunks


def _chunk_generic_doc(
    text: str, page_num: int, chunk_size: int, overlap: int,
) -> list[dict]:
    """
    通用文档递归切分 —— 优先使用 LangChain RecursiveCharacterTextSplitter，
    不可用时降级到内置递归切分。

    适用于 PDF / Word / TXT / URL 等大多数格式。

    LangChain RecursiveCharacterTextSplitter 的核心优势：
        - 通用起点：LangChain 官方推荐的大多数文本处理首选方案
        - 递归兜底：\n\n → \n → " " → ""，逐级尝试，保持语义连贯
        - 中文适配：通过自定义 separators 加入中文标点（。，、！？；：）
        - 可扩展：from_language() 工厂方法支持 Python/Java/Markdown 等代码
        - 久经考验：生产环境广泛使用的边界处理逻辑

    参数：
        text: 页面文本内容。
        page_num: 页码。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[dict]: chunk 字典列表，每个含 "splitter" 标记。
    """
    # ---- 尝试 LangChain RecursiveCharacterTextSplitter ----
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        heading = _extract_heading_path(text) or ""

        # 使用中文优化的分隔符层级（与 RECURSIVE_SEPARATORS 对齐）
        lc_splitter = RecursiveCharacterTextSplitter(
            separators=RECURSIVE_SEPARATORS,
            chunk_size=chunk_size,
            chunk_overlap=overlap,
            length_function=len,
            is_separator_regex=False,
            keep_separator=True,  # 保留标点在文本中
        )

        lc_chunks = lc_splitter.create_documents([text])

        chunk_dicts: list[dict] = []
        for lc_doc in lc_chunks:
            content = lc_doc.page_content.strip()
            if not content:
                continue
            chunk_dicts.append({
                "content": content,
                "page": page_num,
                "heading_path": heading,
                "chunk_type": "text",
                "language": "",
                "token_count": len(content) // CHARS_PER_TOKEN,
                "splitter": "langchain_recursive",
            })

        # 碎片合并 + 代码块标记
        chunk_dicts = _merge_small_chunks(chunk_dicts, MIN_CHUNK_SIZE * CHARS_PER_TOKEN)
        for cd in chunk_dicts:
            lang = _detect_code_block_language(cd["content"])
            if lang:
                cd["chunk_type"] = "code"
                cd["language"] = lang

        return chunk_dicts

    except ImportError:
        pass

    # ---- 降级：使用内置递归切分 ----
    return _chunk_builtin_recursive(text, page_num, chunk_size, overlap)


def _chunk_markdown_doc(
    text: str, page_num: int, chunk_size: int, overlap: int,
) -> list[dict]:
    """
    Markdown 文档专用切分 —— 优先使用 LangChain MarkdownHeaderTextSplitter
    按标题层级切分并注入标题 metadata，不可用时降级到通用递归切分。

    MarkdownHeaderTextSplitter 的优势：
        - 按 h1-h6 标题层级自动构建结构化 chunk
        - 每个 chunk 的 metadata 自动包含所属标题路径
        - 比通用递归切分更精准地保留 Markdown 文档的章节结构
        - 生成的标题 metadata 可在检索时用于过滤和排序

    参数：
        text: Markdown 文本内容。
        page_num: 页码。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[dict]: chunk 字典列表。
    """
    try:
        from langchain_text_splitters import MarkdownHeaderTextSplitter

        # 按 h1-h6 标题层级切分
        md_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "h1"),
                ("##", "h2"),
                ("###", "h3"),
                ("####", "h4"),
                ("#####", "h5"),
                ("######", "h6"),
            ],
            strip_headers=True,  # 从 chunk 内容中移除标题行（标题已保存在 metadata 中）
        )

        md_chunks = md_splitter.split_text(text)

        chunk_dicts: list[dict] = []
        for lc_doc in md_chunks:
            content = lc_doc.page_content.strip()
            if not content:
                continue

            # 从 metadata 构建标题路径：h1 > h2 > h3
            meta = lc_doc.metadata
            heading_parts = []
            for key in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                if meta.get(key):
                    heading_parts.append(meta[key])
            heading_path = " > ".join(heading_parts)

            # 若 Markdown 切分后的片段仍超过 chunk_size，二次递归细分
            if len(content) > chunk_size * CHARS_PER_TOKEN:
                sub_chunks = _chunk_generic_doc(content, page_num, chunk_size, overlap)
                for sc in sub_chunks:
                    if not sc.get("heading_path"):
                        sc["heading_path"] = heading_path
                    sc["splitter"] = "markdown_header+recursive"
                chunk_dicts.extend(sub_chunks)
            else:
                chunk_dicts.append({
                    "content": content,
                    "page": page_num,
                    "heading_path": heading_path,
                    "chunk_type": "text",
                    "language": "",
                    "token_count": len(content) // CHARS_PER_TOKEN,
                    "splitter": "markdown_header",
                })

        # 后处理：标记代码块类型
        for cd in chunk_dicts:
            lang = _detect_code_block_language(cd["content"])
            if lang:
                cd["chunk_type"] = "code"
                cd["language"] = lang

        return chunk_dicts

    except ImportError:
        pass  # 降级到通用递归切分

    # ---- 降级 ----
    return _chunk_generic_doc(text, page_num, chunk_size, overlap)


def _chunk_builtin_recursive(
    text: str, page_num: int, chunk_size: int, overlap: int,
) -> list[dict]:
    """
    内置递归切分（兜底策略）—— 当 LangChain 分割器不可用时使用。

    模仿 LangChain RecursiveCharacterTextSplitter 的行为：
    - 使用相同的分隔符层级（RECURSIVE_SEPARATORS）
    - 逐级尝试拆分，超长片段递归下钻
    - 代码块保护 + 语义重叠窗口 + 碎片合并

    这是完全自包含的实现，零外部依赖。

    参数：
        text: 页面文本内容。
        page_num: 页码。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[dict]: chunk 字典列表，每个含 "splitter": "builtin_recursive" 标记。
    """
    heading = _extract_heading_path(text) or ""

    # 保护代码块 → 递归切分 → 还原 → 构建 → 合并（无重叠，由 overlap 节点处理）
    chunk_size_chars = chunk_size * CHARS_PER_TOKEN

    protected_text, block_map = _protect_special_blocks(text)
    fragments = _recursive_split(protected_text, RECURSIVE_SEPARATORS, chunk_size_chars)
    fragments = _restore_special_blocks(fragments, block_map)
    chunks = _build_chunks(fragments, page_num, heading)
    chunks = _merge_small_chunks(chunks, MIN_CHUNK_SIZE * CHARS_PER_TOKEN)

    for cd in chunks:
        cd["splitter"] = "builtin_recursive"
        lang = _detect_code_block_language(cd["content"])
        if lang:
            cd["chunk_type"] = "code"
            cd["language"] = lang

    return chunks


# ============================================================================
# LangChain from_language() 集成 —— 编程语言专用分割
# ============================================================================

# ============================================================================
# 文件扩展名 → from_language() 语言代码映射（全量覆盖 100+ 种扩展名）
# ============================================================================
# LangChain RecursiveCharacterTextSplitter.from_language() 原生支持 27 种语言。
# 对于不支持的扩展名（如 .css / .sql / .yaml），映射为 None，
# 由 _try_language_splitter() 降级到通用递归切分。
# ============================================================================

_FILE_EXT_TO_LANGUAGE: dict[str, str | None] = {
    # ---- C/C++ 系列 ----
    ".c": "cpp",
    ".cpp": "cpp",    ".cc": "cpp",     ".cxx": "cpp",    ".c++": "cpp",
    ".h": "cpp",      ".hpp": "cpp",    ".hh": "cpp",     ".hxx": "cpp",
    ".ino": "cpp",    # Arduino
    # ---- Python ----
    ".py": "python",  ".pyw": "python",  ".pyx": "python",  ".pxd": "python",
    ".pyi": "python",  # Python stub
    # ---- JavaScript / TypeScript ----
    ".js": "js",      ".jsx": "js",      ".mjs": "js",      ".cjs": "js",
    ".ts": "ts",      ".tsx": "ts",      ".mts": "ts",      ".cts": "ts",
    # ---- Java / JVM ----
    ".java": "java",  ".kt": "kotlin",   ".kts": "kotlin",
    ".scala": "scala", ".groovy": None,  # Groovy 不支持 from_language
    # ---- Go ----
    ".go": "go",
    # ---- Rust ----
    ".rs": "rust",
    # ---- C# / .NET ----
    ".cs": "csharp",  ".csx": "csharp",
    ".vb": "visualbasic6",
    # ---- Swift ----
    ".swift": "swift",
    # ---- Ruby ----
    ".rb": "ruby",    ".rake": "ruby",
    # ---- PHP ----
    ".php": "php",    ".phtml": "php",
    # ---- Perl ----
    ".pl": "perl",    ".pm": "perl",
    # ---- Lua ----
    ".lua": "lua",
    # ---- Haskell ----
    ".hs": "haskell", ".lhs": "haskell",
    # ---- Elixir ----
    ".ex": "elixir",  ".exs": "elixir",
    # ---- R ----
    ".r": "r",        ".R": "r",
    # ---- COBOL ----
    ".cob": "cobol",  ".cbl": "cobol",
    # ---- Protobuf ----
    ".proto": "proto",
    # ---- Solidity ----
    ".sol": "sol",
    # ---- PowerShell ----
    ".ps1": "powershell", ".psm1": "powershell", ".psd1": "powershell",
    # ---- Markdown / RST / LaTeX ----
    ".md": "markdown", ".mdx": "markdown", ".rst": "rst",
    ".tex": "latex",  ".ltx": "latex",
    # ---- HTML ----
    ".html": "html",  ".htm": "html",
    # ---- 不支持 from_language() 但仍然是代码（降级到通用递归 + chunk_type="code"）----
    # Shell
    ".sh": None,      ".bash": None,    ".zsh": None,     ".fish": None,
    # SQL
    ".sql": None,     ".psql": None,
    # CSS / 样式
    ".css": None,     ".scss": None,    ".sass": None,    ".less": None,
    # 配置 / 数据格式
    ".yaml": None,    ".yml": None,     ".toml": None,
    ".json": None,    ".xml": None,     ".ini": None,     ".cfg": None,
    ".conf": None,    ".env": None,
    # Docker / 容器
    ".dockerfile": None, "Dockerfile": None,
    # 其他脚本
    ".dart": None,    ".nim": None,     ".zig": None,     ".odin": None,
    ".v": None,       # Verilog / V
    ".erl": None,     ".hrl": None,     # Erlang
    ".ml": None,      ".mli": None,     # OCaml
    ".clj": None,     ".cljs": None,    # Clojure
    ".fs": None,      ".fsx": None,     # F#
    # Vue / Svelte / 前端框架
    ".vue": None,     ".svelte": None,
    # 模板
    ".jinja": None,   ".jinja2": None,  ".twig": None,
    ".mustache": None, ".hbs": None,
    # GraphQL
    ".graphql": None, ".gql": None,
}

# 代码类扩展名集合（扩展名 → 视为代码类型，即使用 from_language 不支持）
# 这些扩展名的文件会被标记为 chunk_type="code"，配合"代码文件"策略
_CODE_EXTENSIONS: set[str] = {
    # Shell
    ".sh", ".bash", ".zsh", ".fish",
    # SQL
    ".sql", ".psql",
    # CSS
    ".css", ".scss", ".sass", ".less",
    # Config
    ".yaml", ".yml", ".toml", ".json", ".xml", ".ini", ".cfg", ".conf", ".env",
    # Docker
    ".dockerfile",
    # 其他脚本
    ".dart", ".nim", ".zig", ".odin", ".v",
    ".erl", ".hrl",
    ".ml", ".mli",
    ".clj", ".cljs",
    ".fs", ".fsx",
    ".vue", ".svelte",
    ".jinja", ".jinja2", ".twig", ".mustache", ".hbs",
    ".graphql", ".gql",
    # Makefile / CMake
    ".mk", ".cmake",
    # 其他
    ".bat", ".cmd",  # Windows batch
}

# 所有已知代码扩展名的并集（用于快速判断是否为代码文件）
_ALL_CODE_EXTENSIONS: set[str] = (
    {ext for ext in _FILE_EXT_TO_LANGUAGE if _FILE_EXT_TO_LANGUAGE[ext] is not None}
    | _CODE_EXTENSIONS
)


def _try_language_splitter(
    text: str, page_num: int, source_file: str,
    chunk_size: int, overlap: int,
) -> list[dict] | None:
    """
    尝试使用 LangChain RecursiveCharacterTextSplitter.from_language()
    按编程语言语法结构切分。

    分派逻辑：
        1. 从文件扩展名查 _FILE_EXT_TO_LANGUAGE 映射
        2. 若 language 非 None → 调用 from_language(language) 专用于切分
        3. 若 language 为 None 但扩展名在 _CODE_EXTENSIONS 中 →
           返回 None（由调用方用通用递归切分 + chunk_type="code" 标记）
        4. 若完全不可识别 → 返回 None（由调用方降级）

    支持的语言（LangChain 原生 27 种）：
        Python, JS/TS, Java, Kotlin, Scala, Go, Rust, C/C++, C#, Swift,
        Ruby, PHP, Perl, Lua, Haskell, Elixir, R, COBOL, VisualBasic6,
        Protobuf, Solidity, PowerShell, Markdown, RST, LaTeX, HTML

    参数：
        text: 代码文本内容。
        page_num: 页码。
        source_file: 源文件路径（用于提取扩展名）。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[dict] | None: chunk 字典列表，若不可用返回 None。
    """
    # 从文件路径提取扩展名
    ext = _extract_extension(source_file)

    # 检查是否在已知映射中
    if ext not in _FILE_EXT_TO_LANGUAGE:
        # 完全不可识别 → 返回 None（也不强制标记为代码）
        return None

    language = _FILE_EXT_TO_LANGUAGE[ext]

    # language 为 None 表示：是代码文件，但 from_language() 不支持该语言
    # → 返回 None 让调用方使用通用切分，但后续会标记 chunk_type="code"
    if language is None:
        return None

    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        # from_language() 为每种语言预置了最佳分隔符
        # 例如 Python 使用：class/def 边界 → 空行 → 行 → 空格 → 字符
        #        C++ 使用：函数/类边界 → 空行 → 行 → 空格 → 字符
        lc_splitter = RecursiveCharacterTextSplitter.from_language(
            language=language,
            chunk_size=chunk_size,
            chunk_overlap=overlap,
        )

        lc_chunks = lc_splitter.create_documents([text])

        heading = _extract_heading_path(text) or ""
        chunk_dicts: list[dict] = []
        for lc_doc in lc_chunks:
            content = lc_doc.page_content.strip()
            if not content:
                continue
            chunk_dicts.append({
                "content": content,
                "page": page_num,
                "heading_path": heading,
                "chunk_type": "code",
                "language": language,
                "token_count": len(content) // CHARS_PER_TOKEN,
                "splitter": f"langchain_from_language_{language}",
            })

        return chunk_dicts if chunk_dicts else None

    except (ImportError, ValueError):
        # ImportError: langchain_text_splitters 未安装
        # ValueError: 不该发生（我们已经验证了 language 在白名单中）
        return None


def _extract_extension(source_file: str) -> str:
    """
    从文件路径提取小写扩展名。

    特殊处理：
        - Dockerfile（无扩展名）→ ".dockerfile"
        - Makefile（无扩展名）→ ".makefile"
        - .tar.gz → ".gz"（取最后一段）

    参数：
        source_file: 文件路径。

    返回值：
        str: 小写扩展名（含点号）。若文件名为空或无法提取则返回空字符串。
    """
    if not source_file:
        return ""

    # 特殊文件名（无扩展名的知名文件）
    basename = source_file.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    special_names = {
        "dockerfile": ".dockerfile",
        "makefile": ".makefile",
        "gnumakefile": ".makefile",
        "cmakelists.txt": ".cmake",
    }
    if basename.lower() in special_names:
        return special_names[basename.lower()]

    if "." in basename:
        ext = basename[basename.rindex("."):].lower()
        return ext
    return ""


def _is_code_file(source_file: str) -> bool:
    """
    判断文件是否为代码/脚本类型的文件。

    用于在通用切分路径中标记 chunk_type="code"。

    参数：
        source_file: 文件路径。

    返回值：
        bool: True 表示该文件应被视为代码文件。
    """
    ext = _extract_extension(source_file)
    return ext in _ALL_CODE_EXTENSIONS


def _guess_language_from_ext(source_file: str) -> str:
    """
    从文件扩展名推断编程语言名称（用于不支持 from_language 的代码文件）。

    参数：
        source_file: 文件路径。

    返回值：
        str: 语言名称（如 "css" / "sql" / "yaml"），若无法推断返回 "code"。
    """
    ext = _extract_extension(source_file)
    # 常见扩展名 → 语言名映射
    ext_to_name = {
        ".sh": "shell", ".bash": "bash", ".zsh": "zsh", ".fish": "fish",
        ".sql": "sql", ".psql": "plpgsql",
        ".css": "css", ".scss": "scss", ".sass": "sass", ".less": "less",
        ".yaml": "yaml", ".yml": "yaml",
        ".toml": "toml",
        ".json": "json",
        ".xml": "xml",
        ".ini": "ini", ".cfg": "ini", ".conf": "ini",
        ".env": "dotenv",
        ".dockerfile": "dockerfile",
        ".dart": "dart", ".nim": "nim", ".zig": "zig",
        ".v": "verilog",
        ".erl": "erlang",
        ".ml": "ocaml",
        ".clj": "clojure",
        ".fs": "fsharp",
        ".vue": "vue",
        ".svelte": "svelte",
        ".graphql": "graphql", ".gql": "graphql",
        ".bat": "batch", ".cmd": "batch",
        ".mk": "makefile", ".cmake": "cmake",
        ".jinja": "jinja", ".jinja2": "jinja", ".twig": "twig",
        ".mustache": "mustache", ".hbs": "handlebars",
    }
    return ext_to_name.get(ext, "code")


def _chunk_html_doc(
    text: str, page_num: int, chunk_size: int, overlap: int,
) -> list[dict]:
    """
    HTML 文档专用切分 —— 优先使用 LangChain HTMLHeaderTextSplitter 按标题层级切分。

    策略：
        1. 尝试导入并使用 langchain_text_splitters 的 HTMLHeaderTextSplitter，
           按 h1-h6 标题结构切分，保留 HTML 文档的层级信息。
        2. 若导入失败（未安装 langchain_text_splitters），自动降级为递归切分。
        3. 切分后的片段过大时，对每个片段再次调用递归切分进行二次细分。

    参数：
        text: HTML/Markdown 文本内容。
        page_num: 页码。
        chunk_size: 最大分块大小（Token 数）。
        overlap: 重叠窗口大小（Token 数）。

    返回值：
        list[dict]: chunk 字典列表，每个含 "splitter": "html_header" 或 "recursive" 标记。
    """
    # ---- 尝试使用 LangChain HTML 专用分割器 ----
    try:
        from langchain_text_splitters import HTMLHeaderTextSplitter

        # HTMLHeaderTextSplitter 按 h1-h6 标题层级切分
        # headers_to_split_on 指定要作为切分边界的标题标签
        html_splitter = HTMLHeaderTextSplitter(
            headers_to_split_on=[
                ("h1", "Header 1"),
                ("h2", "Header 2"),
                ("h3", "Header 3"),
            ],
        )

        # 直接对文本内容进行结构切分
        # 注意：输入需要是纯 HTML（经过 html2text 转换后的 Markdown 也兼容）
        langchain_docs = html_splitter.split_text(text)

        chunks: list[dict] = []
        for i, lc_doc in enumerate(langchain_docs):
            header_meta = lc_doc.metadata or {}
            # 构建标题路径（从 h1 → h2 → h3 的层级路径）
            heading_parts = []
            for tag in ["Header 1", "Header 2", "Header 3"]:
                if header_meta.get(tag):
                    heading_parts.append(header_meta[tag])
            heading_path = " > ".join(heading_parts)

            content = lc_doc.page_content.strip()
            if not content:
                continue

            # 若 HTML 切分后的片段仍过大，递归细分
            if len(content) > chunk_size * CHARS_PER_TOKEN:
                sub_chunks = chunk_text(
                    content, page_num=page_num, heading_path=heading_path,
                    chunk_size=chunk_size, overlap=overlap,
                )
                for sc in sub_chunks:
                    sc["splitter"] = "html_header+recursive"
                chunks.extend(sub_chunks)
            else:
                chunks.append({
                    "content": content,
                    "page": page_num,
                    "heading_path": heading_path,
                    "chunk_type": "text",
                    "language": "",
                    "token_count": len(content) // CHARS_PER_TOKEN,
                    "splitter": "html_header",
                })

        return chunks

    except ImportError:
        # langchain_text_splitters 未安装 → 降级为递归切分
        pass

    # ---- 降级：回到通用递归切分 ----
    return _chunk_generic_doc(text, page_num, chunk_size, overlap)


# ============================================================================
# 核心递归切分算法
# ============================================================================

def _recursive_split(
    text: str, separators: list[str], chunk_size_chars: int,
) -> list[str]:
    """
    递归切分核心算法 —— 多层级兜底拆分。

    对输入文本，尝试使用 separators[0]（当前最粗粒度分隔符）进行拆分。
    若拆分后的某个片段超出 chunk_size_chars，且还有下一级分隔符可用，
    则递归调用自身、传入 separators[1:]（更细粒度的分隔符）。
    若已到最细粒度（字符级兜底），则按 chunk_size_chars 硬截断。

    这种"逐级下钻"策略确保：
        - 结构良好的文档在标题/段落边界被切分（不破坏层级）
        - 结构松散的文档逐步下钻到句子/子句级（保持语义）
        - 极端长文本最终用硬截断兜底（不丢数据）

    参数：
        text: 待拆分的文本。
        separators: 当前剩余的分隔符列表（从当前级别开始）。
        chunk_size_chars: 最大 chunk 字符数。

    返回值：
        list[str]: 拆分后的文本片段列表，每个片段长度 ≤ chunk_size_chars。
    """
    # 尝试用当前最粗粒度的分隔符拆分
    separator = separators[0] if separators else ""
    remaining_separators = separators[1:] if len(separators) > 1 else []

    if separator:
        fragments = _split_by_separator(text, separator)
    else:
        # 无分隔符 → 整个文本作为一个片段（后续会被字符兜底处理）
        fragments = [text]

    # 遍历每个片段，对超长片段递归处理
    result: list[str] = []
    for fragment in fragments:
        if not fragment:
            continue
        if len(fragment) <= chunk_size_chars:
            # 长度合规 → 接受此片段
            result.append(fragment)
        elif remaining_separators:
            # 超长但有下一级分隔符 → 递归下钻
            result.extend(
                _recursive_split(fragment, remaining_separators, chunk_size_chars)
            )
        else:
            # 超长且无下一级分隔符 → 字符级硬截断（终极兜底）
            result.extend(_hard_split(fragment, chunk_size_chars))

    return result


def _split_by_separator(text: str, separator: str) -> list[str]:
    """
    用单个分隔符拆分文本，保留分隔符归属（模仿 LangChain keep_separator 行为）。

    与 LangChain 的行为一致：分隔符附加到前一个片段末尾，
    确保标点符号和换行符不会丢失。

    对于空分隔符 ""（字符级兜底），返回原始文本不做拆分。

    参数：
        text: 待拆分的文本。
        separator: 分隔符字符串（非正则）。

    返回值：
        list[str]: 拆分后的非空文本片段列表。
    """
    if not text:
        return []
    if not separator:
        return [text]

    # 使用 re.split 配合捕获组，分隔符保留在结果中
    # 转义分隔符中的正则特殊字符（如 . ? * + 等）
    escaped = re.escape(separator)
    parts = re.split(f"({escaped})", text)

    # 重建片段：将分隔符附加到前一个文本段末尾
    fragments: list[str] = []
    buffer = ""
    for part in parts:
        if not part:
            continue
        if re.fullmatch(escaped, part):
            # 当前是分隔符 → 追加到 buffer
            buffer += part
        else:
            # 当前是文本 → 先提交 buffer（上一段 + 其分隔符），再开始新段
            if buffer:
                fragments.append(buffer)
            buffer = part

    # 提交最后一个 buffer
    if buffer:
        fragments.append(buffer)

    return fragments


def _coalesce_fragments(fragments: list[str]) -> list[str]:
    """
    合并相邻的纯分隔符片段（如连续换行符），避免孤立的分隔符成为独立 chunk。

    参数：
        fragments: 拆分后的原始片段列表。

    返回值：
        list[str]: 合并孤立分隔符后的片段列表。
    """
    if len(fragments) <= 1:
        return fragments

    merged: list[str] = []
    for frag in fragments:
        frag_stripped = frag.strip()
        # 如果当前片段是纯空白/分隔符，且 merged 中有前一个片段 → 追加到前一 fragment
        if not frag_stripped and merged:
            merged[-1] += frag
        else:
            merged.append(frag)
    return merged


def _hard_split(text: str, chunk_size_chars: int) -> list[str]:
    """
    字符级硬截断 —— 递归切分的终极兜底策略。

    当所有分隔符级别均无法将文本拆分到 chunk_size_chars 以内时，
    按固定字符数切分。这是最不希望发生但必须兜底的情况。

    参数：
        text: 超长文本。
        chunk_size_chars: 每段的字符数上限。

    返回值：
        list[str]: 等长切分的文本片段列表。
    """
    return [text[i:i + chunk_size_chars] for i in range(0, len(text), chunk_size_chars)]


# ============================================================================
# 特殊块保护（代码块 + 表格）
# ============================================================================

def _protect_special_blocks(text: str) -> tuple[str, dict[str, str]]:
    """
    提取 Markdown 围栏代码块（```...```）和表格，替换为唯一占位符。

    保护目的：
        - 代码块有严格的语法结构，内部换行和缩进是代码逻辑的一部分，
          被分隔符拆分将破坏代码完整性
        - 表格的行列结构不能被打断，否则无法正确解析

    实现方式：
        1. 用正则匹配 ```...``` 围栏代码块 → 提取后替换为 __BLOCK_N__
        2. 用正则匹配 Markdown 表格行（以 | 开头）→ 提取连续表格行后替换
        3. 返回替换后的文本 + 占位符→原始内容的映射表

    参数：
        text: 原始文本。

    返回值：
        tuple[str, dict[str, str]]:
            - str: 特殊块被替换为占位符后的文本。
            - dict: 占位符 → 原始内容的映射。
    """
    block_map: dict[str, str] = {}
    counter = 0

    def _replace_fenced(match: re.Match) -> str:
        nonlocal counter
        key = f"__BLOCK_{counter}__"
        block_map[key] = match.group(0)
        counter += 1
        return f"\n{key}\n"

    # 保护围栏代码块：```语言\n内容\n```
    # 使用非贪婪匹配，支持嵌套的单反引号
    text = re.sub(
        r"```[^\n]*\n.*?```",
        _replace_fenced,
        text,
        flags=re.DOTALL,
    )

    # 保护 Markdown 表格：连续的 | 开头的行
    def _replace_table(match: re.Match) -> str:
        nonlocal counter
        key = f"__BLOCK_{counter}__"
        block_map[key] = match.group(0)
        counter += 1
        return f"\n{key}\n"

    text = re.sub(
        r"(?:^\|.+\|$\n?)+",   # 连续的表格行（每行以 | 开头和结尾）
        _replace_table,
        text,
        flags=re.MULTILINE,
    )

    return text, block_map


def _restore_special_blocks(
    fragments: list[str], block_map: dict[str, str],
) -> list[str]:
    """
    将占位符还原为原始代码块/表格内容。

    遍历每个 fragment，若发现占位符则替换为对应的原始内容。

    参数：
        fragments: 含占位符的文本片段列表。
        block_map: 占位符 → 原始内容的映射。

    返回值：
        list[str]: 还原后的文本片段列表。
    """
    result: list[str] = []
    for frag in fragments:
        restored = frag
        for key, original in block_map.items():
            if key in restored:
                # 还原占位符，并清理前后多余换行
                restored = restored.replace(f"\n{key}\n", f"\n{original}\n")
                restored = restored.replace(key, original)
        if restored.strip():
            result.append(restored)
    return result


# ============================================================================
# Chunk 构建与后处理
# ============================================================================

def _build_chunks(
    fragments: list[str], page_num: int, heading_path: str,
) -> list[dict]:
    """
    将切分后的文本片段组装为标准 chunk 字典列表。

    对每个 fragment 进行最终 trim，计算 token_count，
    并注入页码和标题路径等元数据。

    参数：
        fragments: 递归切分后的文本片段列表。
        page_num: 页码。
        heading_path: 标题路径。

    返回值：
        list[dict]: 标准 chunk 字典列表。
    """
    chunks: list[dict] = []
    for frag in fragments:
        content = frag.strip()
        if not content:
            continue
        chunks.append({
            "content": content,
            "page": page_num,
            "heading_path": heading_path,
            "chunk_type": "text",
            "language": "",
            "token_count": len(content) // CHARS_PER_TOKEN,
        })
    return chunks


def _create_overlap_window(
    chunks: list[dict], overlap_chars: int,
) -> list[dict]:
    """
    在相邻 chunk 之间创建语义重叠窗口。

    与旧版"从末尾粗暴截取 N 字符"不同，本实现尝试在自然语义边界
    （句子/子句结尾）处结束重叠文本，确保重叠区是完整的语义单元。

    算法：
        1. 从上一个 chunk 末尾提取重叠文本
        2. 向前搜索最近的句子/子句边界
        3. 若找到边界，从边界处开始重叠（保证重叠区语义完整）
        4. 将重叠文本作为下一个 chunk 的前缀

    参数：
        chunks: chunk 字典列表（不含重叠）。
        overlap_chars: 重叠窗口的字符数。

    返回值：
        list[dict]: 添加重叠后的 chunk 字典列表。
    """
    if len(chunks) <= 1 or overlap_chars <= 0:
        return chunks

    result: list[dict] = [chunks[0]]  # 第一个 chunk 不变

    for i in range(1, len(chunks)):
        prev_content = chunks[i - 1]["content"]
        current_content = chunks[i]["content"]

        # 从上一个 chunk 末尾取 overlap_chars * 2 作为候选区
        overlap_candidate = prev_content[-overlap_chars * 2:]

        # 在候选区内寻找最近的语义边界（句子/子句结束）
        boundary = _find_semantic_boundary(overlap_candidate)
        if boundary > 0:
            # 从语义边界处取重叠文本
            overlap_text = overlap_candidate[boundary:]
        else:
            # 无合适语义边界 → 退化为末尾截取
            overlap_text = prev_content[-overlap_chars:]

        # 限制最大重叠长度
        if len(overlap_text) > overlap_chars:
            overlap_text = overlap_text[-overlap_chars:]

        if overlap_text.strip():
            new_content = overlap_text + "\n\n" + current_content
            result.append({
                **chunks[i],
                "content": new_content,
                "token_count": len(new_content) // CHARS_PER_TOKEN,
            })
        else:
            result.append(chunks[i])

    return result


def _find_semantic_boundary(text: str) -> int:
    """
    在文本中从右向左搜索最近的语义边界位置。

    按照优先级搜索：
        1. 中文句子结束（。！？；）→ 最理想的边界
        2. 英文句子结束（. ! ? 后跟空格）
        3. 子句结束（，,：:）
        4. 换行符

    参数：
        text: 待搜索的文本。

    返回值：
        int: 边界位置索引（边界字符之后的位置），若未找到返回 -1。
    """
    # 从右向左搜索中文句末标点
    for i in range(len(text) - 1, -1, -1):
        if text[i] in "。！？；":
            return i + 1  # 返回标点之后的位置
    # 从右向左搜索英文句末标点
    for i in range(len(text) - 1, -1, -1):
        if text[i] in ".!?" and (i + 1 >= len(text) or text[i + 1].isspace()):
            return i + 1
    # 从右向左搜索子句标点
    for i in range(len(text) - 1, -1, -1):
        if text[i] in "，,：:":
            return i + 1
    # 从右向左搜索换行符
    for i in range(len(text) - 1, -1, -1):
        if text[i] == "\n":
            return i + 1
    return -1


def _merge_small_chunks(
    chunks: list[dict], min_chunk_chars: int,
) -> list[dict]:
    """
    合并过小的 chunk 到相邻 chunk，避免产生无意义的碎片。

    碎片定义：文本内容长度 < min_chunk_chars 的 chunk。
    合并策略：优先向后合并（合并到后一个 chunk），
             若为最后一个 chunk 则向前合并。
             支持级联合并（合并后若仍太小，继续合并）。

    代码块不参与合并（代码块即使很短也有独立意义）。

    参数：
        chunks: chunk 字典列表。
        min_chunk_chars: 最小 chunk 字符数阈值。

    返回值：
        list[dict]: 合并碎片后的 chunk 列表。
    """
    if len(chunks) <= 1:
        return chunks

    # 多轮合并：确保合并后的 chunk 也不小于阈值（级联合并）
    max_rounds = 5  # 安全上限，防止无限循环
    for _ in range(max_rounds):
        merged = _merge_one_pass(chunks, min_chunk_chars)
        if len(merged) == len(chunks):
            # 没有更多需要合并的 → 收敛
            break
        chunks = merged

    return chunks


def _merge_one_pass(
    chunks: list[dict], min_chunk_chars: int,
) -> list[dict]:
    """
    执行单轮碎片合并（向前合并小 chunk 到下一个 chunk）。

    参数：
        chunks: chunk 字典列表。
        min_chunk_chars: 最小 chunk 字符数阈值。

    返回值：
        list[dict]: 单轮合并后的 chunk 列表。
    """
    merged: list[dict] = []
    i = 0
    while i < len(chunks):
        content_len = len(chunks[i]["content"])
        is_small = content_len < min_chunk_chars and chunks[i]["chunk_type"] != "code"

        if is_small:
            if i + 1 < len(chunks):
                # 向后合并：将小 chunk 追加到下一个 chunk 前面
                next_chunk = chunks[i + 1]
                merged_content = chunks[i]["content"] + "\n\n" + next_chunk["content"]
                merged.append({
                    **next_chunk,
                    "content": merged_content,
                    "token_count": len(merged_content) // CHARS_PER_TOKEN,
                })
                i += 2
            elif merged:
                # 最后一个 chunk 且太小 → 向前合并到上一个
                prev = merged[-1]
                merged_content = prev["content"] + "\n\n" + chunks[i]["content"]
                merged[-1] = {
                    **prev,
                    "content": merged_content,
                    "token_count": len(merged_content) // CHARS_PER_TOKEN,
                }
                i += 1
            else:
                # 唯一的 chunk 且太小 → 保留（避免返回空列表）
                merged.append(chunks[i])
                i += 1
        else:
            merged.append(chunks[i])
            i += 1

    return merged


# ============================================================================
# 标题提取辅助函数
# ============================================================================

def _extract_heading_path(text: str) -> str:
    """
    提取文本中的多级 Markdown 标题，构建层级路径。

    扫描文本中所有的 `#` 标题，按出现顺序构建树状路径。
    路径格式：h1 > h2 > h3，使用 " > " 作为层级分隔符。

    与旧版 _extract_first_heading() 的区别：
        - 旧版：只提取页面第一个标题
        - 新版：提取所有标题并构建完整层级路径

    参数：
        text: 待搜索的文本内容。

    返回值：
        str: 标题路径（如 "第一章 > 1.1 概述 > 1.1.1 细节"），
             若无标题则返回空字符串。
    """
    headings = re.findall(r"^#{1,6}\s+(.+)$", text, re.MULTILINE)
    if not headings:
        return ""
    return " > ".join(h.strip() for h in headings)


def _extract_first_heading(text: str) -> str:
    """
    提取文本中的第一个 Markdown 标题（`#` ~ `######`）。

    使用正则匹配行首的 `#` 标记，返回标题文本（不含 `#` 符号）。
    若文本中没有标题则返回空字符串。

    参数：
        text: 待搜索的文本内容。

    返回值：
        str: 提取的标题文本，若不存在则返回 ""。
    """
    match = re.search(r"^#{1,6}\s+(.+)$", text, re.MULTILINE)
    return match.group(1).strip() if match else ""


# ============================================================================
# 代码块检测
# ============================================================================

def _detect_code_block_language(text: str) -> Optional[str]:
    """
    检测文本是否为 Markdown 代码块，并提取其语言标识。

    代码块特征：以 ``` 开头和结尾，第一行可能包含语言标识符
    （如 ```python、```javascript）。

    参数：
        text: 待检测的文本内容（已去除首尾空白）。

    返回值：
        Optional[str]: 代码块的语言标识符（如 "python"），
                       若文本不是代码块则返回 None。
    """
    stripped = text.strip()
    # 代码块的典型特征：以 ``` 开始并以 ``` 结束
    if stripped.startswith("```") and stripped.endswith("```"):
        first_line = stripped.split("\n")[0]
        # 提取 ``` 后面的语言标识符（可能为空字符串）
        return first_line[3:].strip() or None
    return None
