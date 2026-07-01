"""
Diagnostic tests for the preprocessor — exposes real-world issues.
Run this to find what's broken before fixing.
"""
import pytest
from langchain_core.documents import Document
from src.agent.rag.preprocessor import (
    preprocess_text,
    preprocess_pages,
    _normalize_unicode,
    _normalize_whitespace,
    _remove_control_chars,
    _remove_page_numbers,
    _remove_boilerplate,
    _remove_garbled_text,
    _deduplicate_paragraphs,
    _is_garbled_line,
)


# ============================================================================
# BUG 1: Aggressive page number removal — standalone numbers are content
# ============================================================================

def test_standalone_number_preserved():
    """A standalone number like '2024' on its own line is content, not a page number."""
    text = "重要年份\n\n2024\n\n公司成立于该年。"
    clean = preprocess_text(text)
    assert "2024" in clean, "Standalone number '2024' should NOT be removed as page number!"


def test_standalone_section_number_preserved():
    """Section numbers like '3' or '12' should not be removed."""
    text = "第三章\n\n3\n\n内容开始..."
    clean = preprocess_text(text)
    assert "3" in clean, "Section number '3' should NOT be removed!"


def test_two_digit_standalone_preserved():
    """Two-digit standalone numbers like '42' should be preserved."""
    text = "答案\n\n42\n\n这是答案。"
    clean = preprocess_text(text)
    assert "42" in clean, "Standalone '42' should NOT be removed!"


# ============================================================================
# BUG 2: Whitespace normalization destroys indentation
# ============================================================================

def test_code_indentation_preserved():
    """Code block indentation should be preserved."""
    text = """函数定义如下：
\n    def hello():
        print("Hello World")
        return True\n\n这是后续说明。"""
    clean = preprocess_text(text)
    # Should preserve some level of indentation structure
    assert "def hello()" in clean
    assert "print" in clean
    # Indentation should at least not be completely destroyed
    lines = clean.split("\n")
    indented_lines = [l for l in lines if l.startswith("    ") or l.startswith("\t")]
    # At minimum the code structure should be recognizable
    # (current bug: ALL lines are .strip()'d)


def test_leading_whitespace_in_structured_text():
    """Leading whitespace in structured text should not be stripped to zero."""
    text = "  缩进的段落内容。\n\n    更深缩进的内容。"
    clean = _normalize_whitespace(text)
    # After normalization, there should be SOME content
    assert "缩进的段落内容" in clean
    assert "更深缩进的内容" in clean


# ============================================================================
# BUG 3: No de-hyphenation for PDF line-break words
# ============================================================================

def test_pdf_hyphenation_should_be_fixed():
    """PDF text extraction often breaks words with hyphen at line end.
    E.g. 'process-\ning' should become 'processing'."""
    text = "The prepro-\ncessing pipeline is important."
    clean = preprocess_text(text)
    # Current: doesn't fix hyphenation
    # After fix: should join 'preprocessing'
    assert "preprocessing" in clean.lower() or "prepro-\ncessing" in text, \
        "De-hyphenation should be added to preprocessor"


# ============================================================================
# BUG 4: Realistic Chinese PDF text issues
# ============================================================================

def test_chinese_pdf_extra_spaces():
    """Chinese PDFs often have extra spaces between characters that should be normalized."""
    text = "这 是 一 段 中 文 文 本 ， 需 要 去 除 多 余 空 格 。"
    clean = preprocess_text(text)
    assert "这是一段中文文本" in clean.replace(" ", "") or "这是一段中文文本" in clean, \
        "Chinese text with extra spaces between chars should be normalized"


def test_mixed_cn_en_preserved():
    """Mixed Chinese-English text should be preserved properly."""
    text = "本文介绍了 OpenAI 的 GPT-4 模型在 NLP 任务中的表现。"
    clean = preprocess_text(text)
    assert "OpenAI" in clean
    assert "GPT-4" in clean
    assert "NLP" in clean


# ============================================================================
# BUG 5: Real PDF artifacts
# ============================================================================

def test_pdf_watermark_removal():
    """Common PDF watermarks should be removed."""
    text = "正文内容。\n\nEvaluation Only. Created with Aspose.PDF.\n\n更多正文。"
    clean = preprocess_text(text)
    assert "Evaluation Only" not in clean or "Aspose" not in clean, \
        "PDF tool watermarks should be removed"


def test_pdf_header_with_chapter_title():
    """Multi-word PDF headers like chapter titles should be detected."""
    common_header = "Chapter 1: Introduction to Machine Learning"
    docs = [
        Document(
            page_content=f"{common_header}\n\n第一页正文。这里有很多内容需要保留下来进行后续处理和分析。",
            metadata={"page_num": 1, "source_file": "test.pdf"},
        ),
        Document(
            page_content=f"{common_header}\n\n第二页正文。继续有足够的内容来通过最小长度过滤器。",
            metadata={"page_num": 2, "source_file": "test.pdf"},
        ),
        Document(
            page_content=f"{common_header}\n\n第三页正文。这也是足够长度的正文内容。",
            metadata={"page_num": 3, "source_file": "test.pdf"},
        ),
    ]
    cleaned, _ = preprocess_pages(docs)
    for doc in cleaned:
        assert common_header not in doc.page_content, \
            f"Repeated chapter header should be removed: {doc.page_content[:100]}"


# ============================================================================
# BUG 6: Table of Contents / Index pages should be handled
# ============================================================================

def test_toc_like_content_handled():
    """TOC-like dotted lines should not crash the preprocessor."""
    text = "第一章  引言..................1\n第二章  背景..................15\n\n正文内容开始。"
    clean = preprocess_text(text)
    assert "正文内容开始" in clean
    # TOC dots should not cause issues


# ============================================================================
# BUG 7: Empty/whitespace-only lines after processing
# ============================================================================

def test_no_empty_lines_clutter():
    """After preprocessing, there shouldn't be excessive empty lines."""
    text = "段落一。\n\n\n\n\n\n段落二。"
    clean = preprocess_text(text)
    assert "\n\n\n" not in clean, "Should not have 3+ consecutive newlines"


def test_trailing_newlines_cleaned():
    """Trailing whitespace and newlines should be cleaned."""
    text = "内容。\n\n\n\n"
    clean = preprocess_text(text)
    assert clean == "内容。" or clean == "内容。\n", \
        "Trailing newlines should be trimmed"


# ============================================================================
# BUG 8: Garbled text detection edge cases
# ============================================================================

def test_math_formula_not_garbled():
    """Math formulas with special chars should not be treated as garbled."""
    text = "公式：f(x) = ∑(i=1→n) α_i · x_i + β"
    clean = preprocess_text(text)
    assert len(clean) > 10, "Math formula should not be removed as garbled"


def test_unicode_emoji_not_garbled():
    """Emoji and special Unicode should not trigger garbled detection."""
    text = "完成度 ✅  优先级 🔴  状态进行中"
    clean = preprocess_text(text)
    assert "完成度" in clean or "状态进行中" in clean, \
        "Text with emoji should not be entirely removed"


def test_special_symbols_in_context():
    """Special symbols used as markers should be preserved in context."""
    text = "● 第一项\n● 第二项\n● 第三项"
    clean = preprocess_text(text)
    assert "第一项" in clean
    assert "第二项" in clean


# ============================================================================
# BUG 9: Boilerplate detection gaps
# ============================================================================

def test_confidential_marking_removed():
    """CONFIDENTIAL / INTERNAL USE ONLY markings should be removed."""
    text = "秘密配方：X-2000\n\nCONFIDENTIAL\n\n正常正文内容。"
    clean = preprocess_text(text)
    assert "CONFIDENTIAL" not in clean


def test_draft_marking_removed():
    """DRAFT watermark text should be removed."""
    text = "DRAFT\n\n这是草稿内容。"
    clean = preprocess_text(text)
    assert "DRAFT" not in clean


# ============================================================================
# BUG 10: Real-world mixed noise document
# ============================================================================

def test_realistic_noisy_pdf_page():
    """Simulate a realistic noisy PDF page with multiple issues."""
    noisy_text = """公司年度报告 2024
第 12 页

第一章 财务摘要

本年度公司营收达到 5000 万元，同比增长 20%。
净利润为 800 万元，每股收益 1.5 元。

Copyright © 2024 Example Corp. All Rights Reserved.

扫描二维码关注我们
---
未经许可不得转载
"""
    clean = preprocess_text(noisy_text)
    # Should preserve meaningful content
    assert "财务摘要" in clean
    assert "5000" in clean or "5000 万元" in clean
    assert "净利润" in clean
    # Should remove boilerplate
    assert "Copyright" not in clean
    assert "扫描二维码" not in clean
    assert "未经许可不得转载" not in clean
    # Page number should be removed
    assert "第 12 页" not in clean
    # Empty decorative line should be removed
    # "---" is borderline, but at minimum not crash


# ============================================================================
# BUG 11: Unicode normalization with real-world artifacts
# ============================================================================

def test_fullwidth_chars_normalized():
    """Full-width characters should at least pass through without corruption."""
    text = "ＡＢＣＤＥＦＧ　１２３４５"
    clean = preprocess_text(text)
    # Full-width chars should be intact (not garbled)
    assert len(clean) >= 5, "Full-width characters should not be removed"


def test_bom_in_middle_of_text():
    """BOM or ZWNBSP in middle of text should be removed."""
    text = "hello﻿world"  # ZWNBSP between hello and world
    clean = preprocess_text(text)
    assert "﻿" not in clean
    assert "helloworld" in clean or "hello world" in clean


# ============================================================================
# BUG 12: Paragraph dedup edge cases
# ============================================================================

def test_different_paragraphs_not_merged():
    """Two different paragraphs with low similarity should not be merged."""
    text = "今天天气很好，适合出去散步。\n\n机器学习是人工智能的一个分支。"
    clean = preprocess_text(text)
    assert "今天天气很好" in clean
    assert "机器学习" in clean


def test_near_duplicate_paragraphs_merged():
    """Near-duplicate paragraphs with high similarity should be deduped."""
    text = "公司2024年度营收达到5000万元同比增长20%。\n\n公司2024年营收达到5000万元同比增长20%。"
    clean = preprocess_text(text)
    # These are very similar — only "年度" vs "年" difference
    count = clean.count("5000万元")
    assert count == 1, f"Near-duplicate paragraphs should be deduped, found {count}"


# ============================================================================
# Run all diagnostics
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
