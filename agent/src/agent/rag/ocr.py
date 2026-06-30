"""
OCR（光学字符识别）模块 —— 从图片中提取文字的多后端架构。

本模块为 RAG 流水线提供图像文字提取能力，主要服务于：
    - PDF 扫描页的文字提取（当 PyMuPDF 无法提取文本时自动回退）
    - 纯图片文件的文字提取（.png/.jpg/.bmp/.tiff/.webp）

支持三种后端，按优先级排列：
    1. PaddleOCR —— 离线中文 OCR 引擎，中文识别准确率最高
    2. Tesseract (pytesseract) —— 轻量级开源 OCR，英文效果好
    3. None（优雅降级）—— 无可用 OCR 时返回空字符串

架构设计原则：
    - 懒加载（Lazy Import）：所有 OCR 库均在调用时导入，模块本身
      不依赖任何 OCR 包。这确保了在未安装 OCR 依赖的环境中，
      其他 RAG 模块仍可正常导入和运行。
    - 自动回退（Auto Fallback）：backend="auto" 模式下依次尝试
      PaddleOCR → Tesseract，找到第一个可用的后端即停止。
    - 优雅降级（Graceful Degradation）：所有后端均不可用时返回
      空字符串，不抛出异常，由上游调用者处理空结果。

环境依赖安装：
    PaddleOCR:  pip install paddleocr paddlepaddle
    Tesseract:  pip install pytesseract pillow
                还需安装系统级 Tesseract 引擎和中文语言包
"""

from typing import Optional


# ============================================================================
# 主 OCR 接口
# ============================================================================

def extract_text_from_image(
    image_bytes: bytes,
    backend: str = "auto",
    lang: str = "ch",
) -> str:
    """
    从图片字节数据中提取文字，自动选择最佳可用 OCR 后端。

    参数 backend 控制后端选择策略：
        - "auto"  : 依次尝试 paddle → tesseract，使用第一个成功的结果
        - "paddle" : 仅使用 PaddleOCR（中文效果最佳）
        - "tesseract": 仅使用 Tesseract（英文效果好，模型体积小）
        - "none"   : 跳过 OCR，直接返回空字符串（用于调试或降级）

    参数 lang 控制识别语言：
        - "ch" : 中文（PaddleOCR: ch, Tesseract: chi_sim+eng）
        - "en" : 英文（PaddleOCR: en, Tesseract: eng）

    参数：
        image_bytes: 图片的原始字节数据（PNG/JPEG/BMP 等格式均可）。
        backend: OCR 后端选择策略，可选 "auto" / "paddle" / "tesseract" / "none"。
        lang: 目标识别语言代码，可选 "ch" / "en"。

    返回值：
        str: 从图片中提取的文字文本。若 OCR 不可用或识别失败，
             返回空字符串 ""（调用方负责处理空结果）。
    """
    if backend == "none":
        return ""

    if backend == "auto":
        # 自动模式：优先 PaddleOCR（中文准确率最高），失败则回退 Tesseract
        for be in ("paddle", "tesseract"):
            text = extract_text_from_image(image_bytes, backend=be, lang=lang)
            if text:
                return text
        return ""  # 所有后端均失败

    if backend == "paddle":
        return _ocr_paddle(image_bytes, lang)
    elif backend == "tesseract":
        return _ocr_tesseract(image_bytes, lang)
    else:
        return ""  # 未知后端名称，安全回退


# ============================================================================
# PaddleOCR 后端
# ============================================================================

def _ocr_paddle(image_bytes: bytes, lang: str) -> str:
    """
    使用 PaddleOCR 引擎进行文字识别。

    PaddleOCR 是百度开源的 OCR 引擎，在中文文字识别（包括竖排文字、
    手写体、复杂排版）方面表现优异。支持离线运行，无需网络连接。

    工作流程：
        1. 延迟导入 PaddleOCR（首次调用时触发模型下载和初始化）
        2. 将语言代码映射为 PaddleOCR 的语言参数（ch/en）
        3. 调用 ocr.ocr() 获取结构化识别结果
        4. 从结果中提取文本行并拼接为多行字符串

    PaddleOCR 输出格式：
        result[0] 是一个列表，每个元素为 [bbox, (text, confidence)]
        - bbox: 文本框的四个顶点坐标 [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]
        - text: 识别的文字内容
        - confidence: 置信度分数

    参数：
        image_bytes: 图片的原始字节数据。
        lang: 识别语言代码（"ch" 或 "en"）。

    返回值：
        str: 识别的文字文本（多行以换行符分隔）。导入失败或识别异常时返回 ""。
    """
    try:
        from paddleocr import PaddleOCR
    except ImportError:
        return ""  # PaddleOCR 未安装，静默降级

    try:
        # 语言代码映射：PaddleOCR 使用 "ch" 和 "en" 作为语言参数
        lang_map = {"ch": "ch", "en": "en"}
        ocr_lang = lang_map.get(lang, "ch")  # 未知语言默认按中文处理

        # 初始化 PaddleOCR（show_log=False 关闭调试日志，减少控制台输出）
        ocr = PaddleOCR(lang=ocr_lang, show_log=False)
        result = ocr.ocr(image_bytes)

        # 检查结果有效性
        if not result or not result[0]:
            return ""

        # 提取所有文本行内容
        lines: list[str] = []
        for line_info in result[0]:
            if line_info and len(line_info) >= 2:
                # line_info[1] 是 (text, confidence) 元组
                text = line_info[1][0] if line_info[1] else ""
                if text:
                    lines.append(text)

        return "\n".join(lines)

    except Exception:
        # PaddleOCR 运行时错误（模型损坏、显存不足等），静默降级
        return ""


# ============================================================================
# Tesseract 后端
# ============================================================================

def _ocr_tesseract(image_bytes: bytes, lang: str) -> str:
    """
    使用 Tesseract 引擎（通过 pytesseract 封装）进行文字识别。

    Tesseract 是 Google 维护的开源 OCR 引擎，历史悠久，社区成熟。
    在英文识别上表现优秀，中文识别效果略逊于 PaddleOCR 但安装更轻量。

    系统要求：
        需要安装系统级 Tesseract 引擎，并在 PATH 中可用。
        - Windows: https://github.com/UB-Mannheim/tesseract/wiki
        - Linux:   sudo apt install tesseract-ocr tesseract-ocr-chi-sim
        - macOS:   brew install tesseract tesseract-lang

    语言配置：
        - "ch" → chi_sim+eng（中文简体 + 英文组合，覆盖中英文混合场景）
        - "en" → eng（仅英文）

    参数：
        image_bytes: 图片的原始字节数据。
        lang: 识别语言代码（"ch" 或 "en"）。

    返回值：
        str: 识别的文字文本。导入失败或识别异常时返回 ""。
    """
    try:
        import pytesseract
        from PIL import Image
        import io
    except ImportError:
        return ""  # pytesseract 或 PIL 未安装，静默降级

    try:
        # Tesseract 语言代码映射
        lang_map = {"ch": "chi_sim+eng", "en": "eng"}
        tesseract_lang = lang_map.get(lang, "chi_sim+eng")

        # 将字节数据转换为 PIL Image 对象
        image = Image.open(io.BytesIO(image_bytes))
        # 调用 Tesseract 进行 OCR 识别
        text = pytesseract.image_to_string(image, lang=tesseract_lang)
        return text.strip()

    except Exception:
        # Tesseract 运行时错误（引擎未安装、语言包缺失等），静默降级
        return ""
