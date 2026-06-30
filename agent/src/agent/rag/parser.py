"""
多格式文档解析器 —— LangChain Loader 优先 + 自定义双引擎兜底。

本模块是 RAG 流水线的入口层，负责将各类异构文档统一解析为
LangChain Document 列表。采用 Plan C 混合架构：
    - 有成熟 LangChain Loader 的格式 → 直接复用（零重复造轮子）
    - 需要增强能力的格式 → 自定义解析器（双引擎/OCR/表格）

支持的格式及解析策略：
    MD/TXT      → LangChain TextLoader（自动检测编码，零额外依赖）
    HTML        → LangChain BSHTMLLoader（BeautifulSoup 解析，需 bs4）
                   降级 → 原始文本读取
    PDF         → 自定义双引擎：PyMuPDF（文本提取）+ pdfplumber（表格提取）
                   + PaddleOCR/Tesseract（扫描页 OCR 回退）
    DOCX        → 自定义 XML 解析（lxml 元素遍历提取段落 + 表格）
    Image       → OCR 文字提取（PaddleOCR / Tesseract）
    URL         → HTTP 请求 + html2text（HTML→Markdown 转换）

设计考量：
    1. 所有外部依赖采用懒加载策略（在具体解析函数中导入），避免 RAG 可选
       依赖未安装时阻塞模块导入。
    2. PDF 解析采用双引擎策略：PyMuPDF 负责文本层提取，pdfplumber 专门
       处理表格。两者互补，因为 PyMuPDF 对表格的提取效果不如 pdfplumber。
    3. 扫描版 PDF（纯图片页面）通过 OCR 回退机制处理：当页面提取文本少于
       50 字符时，将页面渲染为图像后调用 OCR 模块。
    4. 所有文档计算 MD5 文件哈希用于去重检测和增量导入。
    5. LangChain Loader 不可用时（langchain_community 未安装），自动降级
       到原始文本读取（UTF-8/GBK 自动检测编码）。
"""

import hashlib
import re
from pathlib import Path

from langchain_core.documents import Document


# ============================================================================
# 公共解析接口
# ============================================================================

def parse_file(file_path: str) -> dict:
    """
    解析本地文件，根据文件扩展名自动分派到对应的解析器。

    支持的文件扩展名：
        .pdf           → _parse_pdf
        .docx / .doc   → _parse_docx
        .md            → _parse_markdown
        .txt           → _parse_text
        .png/.jpg/.jpeg/.bmp/.tiff/.tif/.webp → _parse_image

    参数：
        file_path: 本地文件的绝对或相对路径。

    返回值：
        dict: 结构化解析结果，包含以下键：
            - title     (str): 文档标题（取文件名，不含扩展名）
            - file_type (str): 文件类型标识
            - file_hash (str): 文件内容的 MD5 哈希值（前16位）
            - documents (list[Document]): LangChain Document 列表。粒度因格式而异：
                PDF → 每页一个 Document；MD/TXT/HTML/DOCX/URL/Image → 整个文件一个 Document。
                - page_content (str): 文本内容
                - metadata (dict):
                    - page_num  (int): PDF 页码（从1开始）；非 PDF 固定为 1
                    - source_file (str): 原始文件路径
                    - title      (str): 文档标题
                    - file_type  (str): 文件类型
                    - file_hash  (str): 文件哈希
                    - images     (list): 图片边界框信息列表
                    - tables     (list): 表格数据（二维列表）

    异常：
        FileNotFoundError: 文件不存在时抛出。
        ValueError: 不支持的文件类型时抛出。
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    suffix = path.suffix.lower()
    content = path.read_bytes()  # 以二进制方式读取，兼容所有格式

    # ---- 根据扩展名分派解析器 ----
    # 策略：LangChain Loader 优先（MD/TXT/HTML），自定义解析器兜底（PDF/DOCX/URL/Image）
    if suffix == ".pdf":
        result = _parse_pdf(content, str(path))
    elif suffix in (".docx", ".doc"):
        result = _parse_docx(content, str(path))
    elif suffix == ".md":
        result = _parse_with_langchain_loader(content, str(path), "md")
    elif suffix == ".txt":
        result = _parse_with_langchain_loader(content, str(path), "txt")
    elif suffix in (".html", ".htm"):
        result = _parse_with_langchain_loader(content, str(path), "html")
    elif suffix in (".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp"):
        result = _parse_image(content, str(path))
    else:
        raise ValueError(f"Unsupported file type: {suffix}")

    # ---- 统一输出：确保 documents 字段存在 ----
    if "documents" in result:
        # LangChain Loader 直出 → 直接使用
        return result
    else:
        # 自定义解析器 → 通过 _pages_to_documents 转换
        documents = _pages_to_documents(result["pages"], result["title"],
                                         result["file_type"], result["file_hash"],
                                         source_file=str(path))
        return {
            "title": result["title"],
            "file_type": result["file_type"],
            "file_hash": result["file_hash"],
            "documents": documents,
        }


async def parse_url(url: str) -> dict:
    """
    异步抓取网页并解析为结构化内容。

    优先使用 LangChain WebBaseLoader（BeautifulSoup 解析 HTML），
    不可用时降级到 httpx + html2text 自定义实现。

    参数：
        url: 目标网页的完整 URL 地址。

    返回值：
        dict: 结构化解析结果，与 parse_file() 格式一致。
              网页内容被映射为单页文档（page_num=1）。
    """
    file_hash = hashlib.md5(url.encode()).hexdigest()[:16]

    # ---- 优先：LangChain WebBaseLoader ----
    try:
        documents = await _load_url_with_langchain(url)
        title = url
        return {
            "title": title,
            "file_type": "url",
            "file_hash": file_hash,
            "documents": documents,
        }
    except Exception:
        pass  # 降级到自定义实现

    # ---- 降级：httpx + html2text 自定义实现 ----
    return await _load_url_fallback(url, file_hash)


async def _load_url_with_langchain(url: str) -> list[Document]:
    """
    使用 LangChain WebBaseLoader 加载网页。

    WebBaseLoader 内部使用 requests + BeautifulSoup 解析 HTML，
    自动提取正文内容，去除导航/广告/脚本等噪声。

    参数：
        url: 目标网页 URL。

    返回值：
        list[Document]: LangChain Document 列表。
    """
    from langchain_community.document_loaders import WebBaseLoader

    loader = WebBaseLoader(
        web_paths=[url],
        header_template={"User-Agent": "AniPet-KB/1.0"},
    )
    docs = loader.load()

    # 标准化 metadata
    enriched: list[Document] = []
    for i, doc in enumerate(docs):
        content = doc.page_content.strip()
        if not content:
            continue
        enriched.append(Document(
            page_content=content,
            metadata={
                "page_num": i + 1,
                "source_file": url,
                "title": doc.metadata.get("title", url),
                "file_type": "url",
                "file_hash": "",
                "images": [],
                "tables": [],
            },
        ))

    return enriched if enriched else []


async def _load_url_fallback(url: str, file_hash: str) -> dict:
    """
    LangChain WebBaseLoader 不可用时的降级方案：
    httpx 异步抓取 + html2text 转换 HTML → Markdown。

    参数：
        url: 目标网页 URL。
        file_hash: 预计算的 URL 哈希值。

    返回值：
        dict: {"title", "file_type", "file_hash", "documents"}
    """
    import httpx
    from html2text import HTML2Text

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        response = await client.get(url, headers={"User-Agent": "AniPet-KB/1.0"})
        response.raise_for_status()

    html = response.text

    converter = HTML2Text()
    converter.ignore_images = False
    converter.ignore_links = False
    converter.body_width = 0
    markdown = converter.handle(html)

    title = _extract_title_from_html(html) or url
    file_hash = hashlib.md5(html.encode()).hexdigest()[:16]

    documents = _pages_to_documents(
        pages=[{"page_num": 1, "text": markdown, "images": [], "tables": []}],
        title=title,
        file_type="url",
        file_hash=file_hash,
        source_file=url,
    )

    return {
        "title": title,
        "file_type": "url",
        "file_hash": file_hash,
        "documents": documents,
    }


# ============================================================================
# PDF 解析器（双引擎：PyMuPDF + pdfplumber + OCR回退）
# ============================================================================

def _parse_pdf(content: bytes, file_path: str) -> dict:
    """
    解析 PDF 文档，综合使用 PyMuPDF、pdfplumber 和 OCR 三种策略。

    解析流程：
        1. PyMuPDF 逐页提取文本；若页面文本不足50字符，渲染为图像后 OCR
        2. PyMuPDF 提取图像边界框信息
        3. pdfplumber 独立提取表格数据，按页码合并到对应页面

    设计理由：
        - PyMuPDF（fitz）对文本层提取速度快、效果好
        - pdfplumber 对表格的识别远优于 PyMuPDF，但速度较慢
        - OCR 回退解决了扫描版 PDF 无法提取文本的问题
        - 50字符阈值基于经验：正常文本页通常超过100字符，
          低于50字符的页面极可能是纯图片/扫描页

    参数：
        content: PDF 文件的二进制内容。
        file_path: 原始文件路径（用于标题提取）。

    返回值：
        dict: 标准的解析结果字典。
    """
    # 导入PyMuPDF，用于快速提取PDF文本、渲染页面图片
    import fitz
    # 导入pdfplumber，专门用来提取PDF表格
    import pdfplumber
    # 导入项目封装的OCR函数：传入图片二进制，返回识别文字
    from src.agent.rag.ocr import extract_text_from_image

    # 1. 对PDF原始二进制content计算MD5，取前16位作为文件唯一指纹，用于缓存、去重
    file_hash = hashlib.md5(content).hexdigest()[:16]
    # 2. 取PDF文件名（不带后缀）作为文档标题兜底
    title = Path(file_path).stem
    # 3. 定义列表，存放每页解析结果，每个元素是一页的字典
    pages: list[dict] = []

    # ====================== 阶段1：PyMuPDF 提取文本、图片、扫描页OCR兜底 ======================
    # 从二进制字节流打开PDF，不用本地磁盘文件
    doc = fitz.open(stream=content, filetype="pdf")
    # 遍历所有页面，i是从0开始的索引
    for i, page in enumerate(doc):
        # 提取当前页原生文本，为空则赋值空字符串
        text = page.get_text("text") or ""

        # 核心阈值判断：去除首尾空白后字符不足50 → 判断为扫描/图片PDF，走OCR
        if len(text.strip()) < 50:
            # 把当前PDF页面渲染成200DPI高清图片，DPI越高OCR识别越准
            pix = page.get_pixmap(dpi=200)
            # pix对象转为PNG图片二进制字节
            page_image_bytes = pix.tobytes("png")
            # 调用OCR函数识别图片里的文字
            ocr_text = extract_text_from_image(page_image_bytes)
            # 如果OCR识别出内容，用OCR文字覆盖原来极少的原生文本
            if ocr_text:
                text = ocr_text

        # 获取页面内所有图片信息，只保留每张图的坐标框bbox，存入列表
        images = [{"bbox": img.get("bbox", [])} for img in page.get_image_info()]
        # 把当前页解析结果存入pages数组，tables先初始化为空列表，后续pdfplumber填充
        pages.append({
            "page_num": i + 1,  # 页码从1开始展示给用户
            "text": text.strip(),  # 清理首尾空白的页面正文
            "images": images,  # 当前页所有图片坐标
            "tables": [],  # 表格先置空，第二阶段补充
        })
    # 关闭PyMuPDF文档，释放内存资源
    doc.close()

    # ====================== 阶段2：pdfplumber 单独提取表格，回填到对应页面 ======================
    # try包裹防止表格解析崩溃，不影响整体PDF文本结果
    try:
        import io
        # 把PDF二进制包装成内存字节流，交给pdfplumber打开
        pdf = pdfplumber.open(io.BytesIO(content))
        # 遍历pdfplumber读取的每一页
        for i, page in enumerate(pdf.pages):
            # 提取本页所有表格，返回二维数组列表
            tables = page.extract_tables()
            # 存在表格，且当前页码索引在pages范围内（防止页数不一致越界）
            if tables and i < len(pages):
                # 遍历每张表格
                for t in tables:
                    if t:  # 过滤全空无效表格
                        # 将表格数据追加到对应页码的tables字段中
                        pages[i]["tables"].append(t)
        # 关闭pdfplumber文档
        pdf.close()
    except Exception:
        # pdfplumber报错（损坏PDF、加密、解析异常）直接忽略，主流程文本结果保留
        pass

    # 返回统一标准化解析结果，上层RAG直接读取使用
    return {
        "title": title,  # PDF文件名作为标题
        "file_type": "pdf",  # 标记文档类型为pdf，方便上层统一处理url/pdf/word
        "file_hash": file_hash,  # 文件MD5指纹，用于缓存、查重、更新判断
        "pages": pages  # 所有页面完整数据：文本、图片、表格、页码
    }


# ============================================================================
# Word 文档解析器（基于 XML 元素遍历）
# ============================================================================

def _parse_docx(content: bytes, file_path: str) -> dict:
    """
    解析 Word (DOCX) 文档，提取段落文本和表格数据。

    DOCX 本质是 ZIP 压缩的 XML 文件集合。本函数使用 python-docx 库
    获取文档对象，然后直接遍历底层 XML 元素树，以区分段落和表格。

    XML 命名空间说明：
        Word 文档使用 http://schemas.openxmlformats.org/wordprocessingml/2006/main
        命名空间（以下简称为 w 命名空间）。关键标签：
        - w:p    → 段落
        - w:tbl  → 表格
        - w:t    → 文本内容
        - w:pPr/w:pStyle → 段落样式（用于识别标题）

    标题处理：
        检测段落样式名称是否包含 "Heading"，如果是则记录当前标题路径，
        后续段落会标注所属标题，有助于分块时保留文档结构信息。

    参数：
        content: DOCX 文件的二进制内容。
        file_path: 原始文件路径。

    返回值：
        dict: 标准的解析结果字典。Word 文档视为单页文档。
    """
    import io
    import docx
    file_hash = hashlib.md5(content).hexdigest()[:16]
    title = Path(file_path).stem

    # Word 命名空间常量
    W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    doc = docx.Document(io.BytesIO(content))
    paragraphs: list[str] = []
    current_heading = ""      # 当前所属的最近标题
    tables_list: list[list] = []

    for element in doc.element.body:
        # 解析 XML 标签名（去除命名空间前缀）
        tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag

        if tag == "p":
            # --- 段落处理 ---
            # 遍历段落内所有 w:t 元素拼接文本
            texts = []
            for t in element.iter(f"{W_NS}t"):
                if t.text:
                    texts.append(t.text)
            text = "".join(texts).strip()
            if not text:
                continue  # 跳过空段落

            # 检查段落样式是否为标题
            pPr = element.find(f"{W_NS}pPr")
            is_heading = False
            if pPr is not None:
                pStyle = pPr.find(f"{W_NS}pStyle")
                if pStyle is not None:
                    style_val = pStyle.get(f"{W_NS}val", "")
                    is_heading = "Heading" in style_val or "heading" in style_val.lower()

            if is_heading:
                current_heading = text  # 更新当前标题路径
            # 非标题段落附加其所属的标题信息
            paragraphs.append(
                f"[{current_heading}] {text}" if current_heading and not is_heading else text
            )

        elif tag == "tbl":
            # --- 表格处理 ---
            table_data: list[list[str]] = []
            for row in element.findall(f".//{W_NS}tr"):
                cells = []
                for cell in row.findall(f".//{W_NS}tc"):
                    # 拼接单元格内所有 w:t 文本
                    cell_text = "".join(
                        t.text or "" for t in cell.findall(f".//{W_NS}t")
                    )
                    cells.append(cell_text)
                table_data.append(cells)
            if table_data:
                tables_list.append(table_data)

    full_text = "\n\n".join(paragraphs)
    return {
        "title": title, "file_type": "docx", "file_hash": file_hash,
        "pages": [{"page_num": 1, "text": full_text, "images": [], "tables": tables_list}],
    }


# ============================================================================
# LangChain Loader 统一接口 —— MD / TXT / HTML
# ============================================================================
# 对于 LangChain 已有成熟 Loader 的格式，直接复用而非重复造轮子。
# 若 langchain_community 未安装，自动降级到原始文本读取（容错解码）。
#
# 格式分派：
#   .md / .markdown → UnstructuredMarkdownLoader（mode="single"）
#                     保留 Markdown 格式，供 LLM 理解文档结构
#   .txt            → TextLoader（自动检测编码）
#   .html / .htm    → UnstructuredHTMLLoader
#                     提取纯文本，去除标签噪声
# ============================================================================

def _parse_with_langchain_loader(
    content: bytes, file_path: str, file_type: str,
) -> dict:
    """
    使用 LangChain 文档加载器解析 Markdown / TXT / HTML 文件，
    直接产出 LangChain Document 列表。

    优势（对比旧版手动解析）：
        - UnstructuredMarkdownLoader：自动处理 Markdown 的 Title/NarrativeText 结构
        - TextLoader：自动检测文件编码（UTF-8/GBK/Latin-1）
        - UnstructuredHTMLLoader：自动剥离 HTML 标签，提取纯文本
        - 统一输出 List[Document]，无需 _pages_to_documents 二次转换

    降级策略：
        若 langchain_community 未安装或加载失败，回退到原始文本读取，
        保证在任何环境下都能正常运作。

    参数：
        content: 文件的二进制内容。
        file_path: 原始文件路径。
        file_type: 文件类型标识（"md" / "txt" / "html"）。

    返回值：
        dict: {"title", "file_type", "file_hash", "documents": List[Document]}
    """
    file_hash = hashlib.md5(content).hexdigest()[:16]
    title = Path(file_path).stem

    try:
        documents = _load_with_langchain(content, file_path, file_type, title)
    except Exception:
        # LangChain Loader 失败 → 降级到原始文本读取
        documents = _load_fallback_text(content, file_path, file_type, title)

    return {
        "title": title,
        "file_type": file_type,
        "file_hash": file_hash,
        "documents": documents,
    }


def _load_with_langchain(
    content: bytes, file_path: str, file_type: str, title: str,
) -> list[Document]:
    """
    调用 LangChain Loader 加载文档。

    选择轻量级加载器，避免引入 unstructured 等重量依赖：
        - MD/TXT → TextLoader（自动检测编码，零额外依赖）
        - HTML    → BSHTMLLoader（BeautifulSoup 解析，bs4 需单独安装）

    参数：
        content: 文件二进制内容。
        file_path: 文件路径（Loader 需要文件路径，非内容）。
        file_type: 文件类型。
        title: 文档标题。

    返回值：
        list[Document]: LangChain Document 列表。
    """
    if file_type in ("md", "txt"):
        from langchain_community.document_loaders import TextLoader
        # TextLoader 自动检测编码（UTF-8/GBK 等），输出单个 Document
        loader = TextLoader(file_path, autodetect_encoding=True)
        docs = loader.load()

    elif file_type == "html":
        from langchain_community.document_loaders import BSHTMLLoader
        # BSHTMLLoader 使用 BeautifulSoup 提取正文，比 UnstructuredHTMLLoader 轻量
        loader = BSHTMLLoader(file_path)
        docs = loader.load()

    else:
        raise ValueError(f"Unknown file_type for LangChain loader: {file_type}")

    # 注入标准化 metadata（覆盖 Loader 自带的 metadata，保持与自定义解析器一致）
    enriched: list[Document] = []
    for i, doc in enumerate(docs):
        content_text = doc.page_content.strip()
        if not content_text:
            continue
        enriched.append(Document(
            page_content=content_text,
            metadata={
                "page_num": i + 1,
                "source_file": file_path,
                "title": title,
                "file_type": file_type,
                "file_hash": "",  # 由上游统一注入
                "images": [],
                "tables": [],
            },
        ))

    return enriched if enriched else _load_fallback_text(content, file_path, file_type, title)


def _load_fallback_text(
    content: bytes, file_path: str, file_type: str, title: str,
) -> list[Document]:
    """
    LangChain Loader 不可用时的降级方案：直接解码文本内容。

    支持 UTF-8 和 GBK 两种编码的自动尝试。

    参数：
        content: 文件二进制内容。
        file_path: 文件路径。
        file_type: 文件类型。
        title: 文档标题。

    返回值：
        list[Document]: 降级后的 Document 列表。
    """
    # 尝试 UTF-8，失败则尝试 GBK，最后用 replace 容错
    for encoding in ("utf-8", "gbk"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = content.decode("utf-8", errors="replace")

    if not text.strip():
        return []

    return [Document(
        page_content=text.strip(),
        metadata={
            "page_num": 1,
            "source_file": file_path,
            "title": title,
            "file_type": file_type,
            "file_hash": "",
            "images": [],
            "tables": [],
        },
    )]


# ============================================================================
# 辅助工具函数
# ============================================================================

def _extract_title_from_html(html: str) -> str:
    """
    从 HTML 的 <title> 标签中提取网页标题。

    使用正则表达式匹配 <title>...</title> 内容，
    支持大小写不敏感和多行匹配。

    参数：
        html: 完整的 HTML 文档字符串。

    返回值：
        str: 提取的标题文本（限200字符），若无 <title> 标签则返回空字符串。
    """
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    return match.group(1).strip()[:200] if match else ""


# ============================================================================
# 图片解析器（OCR提取）
# ============================================================================

def _parse_image(content: bytes, file_path: str, extract_text_from_image=None) -> dict:
    """
    解析图片文件，通过 OCR 提取其中文字。

    将 OCR 提取的文字作为单页文档内容。若 OCR 无法提取任何文字，
    则以占位文本标记（如 "[图片: 文件名]"），确保片段不为空。

    参数：
        content: 图片文件的二进制内容（PNG/JPEG/BMP/TIFF/WebP）。
        file_path: 原始文件路径。

    返回值：
        dict: 标准的解析结果字典。
    """
    from src.agent.rag.ocr import extract_text_from_image

    file_hash = hashlib.md5(content).hexdigest()[:16]
    title = Path(file_path).stem

    ocr_text = extract_text_from_image(content)
    # OCR 失败时使用占位文本，确保下游处理不报错
    text = ocr_text if ocr_text else f"[图片: {title}]"

    return {
        "title": title, "file_type": "image", "file_hash": file_hash,
        "pages": [{"page_num": 1, "text": text, "images": [], "tables": []}],
    }


# ============================================================================
# 格式转换工具：内部 pages → LangChain Document
# ============================================================================

def _pages_to_documents(
    pages: list[dict],
    title: str,
    file_type: str,
    file_hash: str,
    source_file: str,
) -> list[Document]:
    """
    将内部解析产出的页面字典列表转换为 LangChain Document 列表。

    （混合架构）的关键桥接函数：
        - 解析层保留自定义多引擎能力（PyMuPDF + pdfplumber + OCR）
        - 数据载体统一为 LangChain Document，便于接入 TextSplitter / Retriever 等生态

    映射规则：
        page["text"]          → Document.page_content
        page 其他字段 + 文档元信息 → Document.metadata

    参数：
        pages: 内部解析器产出的页面列表。
        title: 文档标题。
        file_type: 文件类型标识（pdf / docx / md / txt / image / url）。
        file_hash: 文件 MD5 哈希值。
        source_file: 源文件路径或 URL。

    返回值：
        list[Document]: LangChain Document 对象列表。
    """
    documents: list[Document] = []
    for page in pages:
        metadata = {
            "page_num": page.get("page_num", 1),
            "source_file": source_file,
            "title": title,
            "file_type": file_type,
            "file_hash": file_hash,
            "images": page.get("images", []),
            "tables": page.get("tables", []),
        }
        documents.append(Document(
            page_content=page.get("text", ""),
            metadata=metadata,
        ))
    return documents
