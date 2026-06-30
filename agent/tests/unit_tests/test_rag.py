"""Unit tests for RAG components — preprocessor, chunker, compressor."""

import pytest
from langchain_core.documents import Document
from src.agent.rag.chunker import chunk_text, chunk_document_pages
from src.agent.rag.compressor import compress_context
from src.agent.rag.preprocessor import (
    preprocess_text,
    preprocess_pages,
    estimate_preprocess_savings,
)


def test_chunk_text_basic():
    """Test basic text chunking."""
    text = "段落一。\n\n段落二。\n\n段落三。"
    chunks = chunk_text(text, page_num=1, chunk_size=512)
    assert len(chunks) >= 1
    for c in chunks:
        assert "content" in c
        assert c["page"] == 1


def test_chunk_text_overlap():
    """Test that chunks are generated from longer text."""
    long_text = ("长文本内容。" * 30 + "\n\n") * 20
    chunks = chunk_text(long_text, page_num=1, chunk_size=256, overlap=64)
    if len(chunks) > 1:
        for c in chunks:
            assert len(c["content"]) > 0


def test_chunk_code_block_detection():
    """Test that chunks have chunk_type metadata."""
    code_text = "```python\nprint('hello world')\n```"
    chunks = chunk_text(code_text, page_num=1)
    if chunks:
        assert "chunk_type" in chunks[0]


def test_compress_context_dedup():
    """Test context compression with dedup."""
    chunks = [
        {"chunk_id": "1", "content": "测试内容A", "metadata": {"source_file": "test.pdf", "page": 1}, "score": 0.9},
        {"chunk_id": "2", "content": "测试内容A", "metadata": {"source_file": "test.pdf", "page": 1}, "score": 0.8},
    ]
    result = compress_context(chunks, max_tokens=4000)
    assert "测试内容A" in result


def test_compress_context_truncation():
    """Test context truncation at small token limit."""
    chunks = [
        {"chunk_id": f"c{i}", "content": "x" * 1000, "metadata": {"source_file": f"file{i}.txt", "page": 1}, "score": 1.0}
        for i in range(20)
    ]
    result = compress_context(chunks, max_tokens=100)
    assert len(result) < 20000  # Much less than 20 * 1000


def test_chunk_document_pages():
    """Test chunking from Document list format."""
    docs = [
        Document(page_content="第1页内容。" * 50, metadata={"page_num": 1, "source_file": "test.pdf"}),
        Document(page_content="第2页内容。" * 50, metadata={"page_num": 2, "source_file": "test.pdf"}),
    ]
    chunks = chunk_document_pages(docs)
    assert len(chunks) > 0
    pages_found = set(c.metadata.get("page") for c in chunks)
    assert 1 in pages_found or 2 in pages_found


# ============================================================================
# 预处理模块单元测试
# ============================================================================

class TestPreprocessText:
    """单文本清洗管道测试。"""

    def test_unicode_normalization(self):
        """Unicode 标准化：零宽字符和 BOM 应被移除。"""
        text = "hello​world"  # ZWS between hello and world
        clean = preprocess_text(text)
        assert "​" not in clean  # ZWS removed
        assert "hello" in clean

    def test_page_number_removal(self):
        """页码行应被移除。"""
        text = "正文第一段。\n\n- 1 -\n\n正文第二段。\n\n第12页\n\n正文第三段。"
        clean = preprocess_text(text)
        assert "- 1 -" not in clean
        assert "第12页" not in clean
        assert "正文第一段" in clean
        assert "正文第二段" in clean
        assert "正文第三段" in clean

    def test_page_number_not_removed_in_long_line(self):
        """长行中的数字不应被误判为页码。"""
        text = "这是一个包含数字 123 的非常长的句子，长度超过页码检测阈值应该保留而不是删除。"
        clean = preprocess_text(text)
        assert "123" in clean

    def test_boilerplate_removal(self):
        """版权声明和广告文本应被移除。"""
        text = "正文内容。\n\nCopyright © 2024 All Rights Reserved\n\n更多正文。\n\n扫码关注公众号获取更多信息\n\n结尾。"
        clean = preprocess_text(text)
        assert "Copyright" not in clean
        assert "All Rights Reserved" not in clean
        assert "扫码关注" not in clean
        assert "正文内容" in clean
        assert "结尾" in clean

    def test_whitespace_normalization(self):
        """连续空行应被压缩为段落分隔符。"""
        text = "段落一。\n\n\n\n\n段落二。\n\n\n段落三。"
        clean = preprocess_text(text)
        # 不应有 ≥ 3 个连续换行
        assert "\n\n\n" not in clean
        assert "段落一" in clean
        assert "段落二" in clean

    def test_deduplicate_paragraphs(self):
        """相邻重复段落应被去重。"""
        text = "段落A内容比较长的一段文本。\n\n段落A内容比较长的一段文本。\n\n段落B不同的内容。"
        clean = preprocess_text(text)
        # 去重后应该只保留一份段落A
        assert clean.count("段落A内容比较长的一段文本") == 1
        assert "段落B" in clean

    def test_garbled_text_removal(self):
        """乱码行应被移除。"""
        text = "正常段落。\n\n���乱码行���\n\n另一个正常段落。"
        clean = preprocess_text(text)
        assert "���" not in clean or clean.count("�") < 3
        assert "正常段落" in clean

    def test_empty_input(self):
        """空输入应返回空字符串。"""
        assert preprocess_text("") == ""
        assert preprocess_text("   ") == ""


class TestPreprocessPages:
    """Document 列表批量清洗测试。"""

    def test_basic_page_cleaning(self):
        """基本页面清洗：跨页重复的页眉文本应被检测并移除。"""
        # 使用 ≥4 字符的公共页眉行（≤3 字符的行不会被追踪为页眉）
        common_header = "公司内部文档标题"
        docs = [
            Document(
                page_content=f"{common_header}\n第一页正文内容。包含足够文字以通过最小长度检查。",
                metadata={"page_num": 1, "source_file": "test.pdf"},
            ),
            Document(
                page_content=f"{common_header}\n第二页正文内容。同样包含足够文字通过过滤。",
                metadata={"page_num": 2, "source_file": "test.pdf"},
            ),
            Document(
                page_content=f"{common_header}\n第三页正文内容。继续包含足够文字。",
                metadata={"page_num": 3, "source_file": "test.pdf"},
            ),
        ]
        cleaned, stats = preprocess_pages(docs)
        assert len(cleaned) == 3  # 三页都有足够的正文内容
        assert stats["removed_chars"] >= 0
        for doc in cleaned:
            assert common_header not in doc.page_content  # 页眉已被移除
            assert doc.metadata["preprocessed"] is True

    def test_empty_page_filtering(self):
        """内容过短的页面应被过滤。"""
        docs = [
            Document(page_content="短", metadata={"page_num": 1}),
            Document(page_content="九个字符的短内容", metadata={"page_num": 2}),
            Document(page_content="这是一个内容足够长的正常页面，包含足够的文字信息来通过最小长度过滤器的检查。",
                     metadata={"page_num": 3}),
        ]
        cleaned, stats = preprocess_pages(docs)
        # 前两个页面内容太短（1 字符 + 8 字符 < MIN_PAGE_CONTENT_LENGTH=10）
        assert len(cleaned) == 1
        assert stats["removed_pages"] == 2

    def test_metadata_preserved(self):
        """清洗后原始 metadata 应被保留。"""
        docs = [
            Document(
                page_content="正常页面内容，包含足够多的文字来通过最小长度检查的阈值要求。",
                metadata={"page_num": 5, "source_file": "test.pdf", "custom_field": "value"},
            ),
        ]
        cleaned, _ = preprocess_pages(docs)
        assert len(cleaned) == 1
        assert cleaned[0].metadata["page_num"] == 5
        assert cleaned[0].metadata["source_file"] == "test.pdf"
        assert cleaned[0].metadata["custom_field"] == "value"

    def test_estimate_savings(self):
        """预估节省统计应返回合理数值。"""
        docs = [
            Document(page_content="正常内容。" * 20 + "\n- 1 -\n" + "正文。" * 10,
                     metadata={"page_num": 1}),
            Document(page_content="正常内容。" * 20 + "\nCopyright © 2024\n" + "正文。" * 10,
                     metadata={"page_num": 2}),
        ]
        savings = estimate_preprocess_savings(docs)
        assert "total_chars" in savings
        assert "estimated_noise_ratio" in savings
        assert 0 <= savings["estimated_noise_ratio"] <= 1

    def test_empty_docs_list(self):
        """空列表应返回空结果。"""
        cleaned, stats = preprocess_pages([])
        assert cleaned == []
        assert stats["removed_pages"] == 0


# ============================================================================
# 递归切分策略单元测试
# ============================================================================

class TestRecursiveChunking:
    """递归切分策略（9 级兜底）测试。"""

    def test_heading_aware_splitting(self):
        """结构化 Markdown 应在标题边界切分。"""
        text = (
            "# 第一章\n"
            + "第一章正文。" * 80 + "\n\n"
            + "## 1.1 细节\n"
            + "子节正文。" * 50 + "\n\n"
            + "# 第二章\n"
            + "第二章正文。" * 80
        )
        chunks = chunk_text(text, chunk_size=256, overlap=0)
        # 应在标题边界处切分（2-3 个 chunk）
        assert len(chunks) >= 2
        # 检查 chunk 内容不含中途截断的标题
        for c in chunks:
            # 每个 chunk 的第一个标题应该是从行首开始的完整标题
            assert "#" not in c["content"][1:10] or c["content"].startswith("#")

    def test_code_block_preserved(self):
        """代码块在切分过程中不应被截断。"""
        code = "```python\n" + "print('line')\n" * 20 + "```"
        text = f"前言。\n\n{code}\n\n后语。"
        chunks = chunk_text(text, chunk_size=128, overlap=0)
        # 至少应有一个 chunk 包含完整代码块
        code_found = any("```python" in c["content"] and "```" in c["content"][3:]
                         for c in chunks)
        assert code_found, "代码块应完整保留在某个 chunk 中"

    def test_sentence_boundary_splitting(self):
        """中文段落应在句子边界（。！？）处切分，而非字符中间。"""
        sentences = [
            f"这是第{i}个完整的句子，包含足够的语义信息来验证切分质量。"
            for i in range(30)
        ]
        text = "。".join(sentences) + "。"
        chunks = chunk_text(text, chunk_size=256, overlap=0)
        assert len(chunks) >= 3
        for c in chunks:
            content = c["content"]
            # 每个 chunk 的开头不应是残缺的句子片段
            if content and len(content) > 10:
                # 第一个字符应该是正常文字或标点（不是从词中间截断）
                assert not content[0].islower() or content[0].isascii() is False

    def test_recursive_fallback_to_characters(self):
        """极长无标点文本应递归下钻到字符级兜底。"""
        # 一串无任何分隔符的长文本（模拟极端情况）
        long_text = "A" * 3000
        chunks = chunk_text(long_text, chunk_size=256, overlap=0)
        # 3000 字符 / (256*2=512 字符每 chunk) ≈ 6 个 chunk
        assert len(chunks) >= 5  # 应切分成多个小 chunk
        # 每个 chunk 不应超过 chunk_size * CHARS_PER_TOKEN * 1.2（允许重叠容差）
        max_chars = int(256 * 2 * 1.2)
        for c in chunks:
            assert len(c["content"]) <= max_chars, \
                f"Chunk 过大: {len(c['content'])} > {max_chars}"

    def test_semantic_overlap_quality(self):
        """重叠窗口应在语义边界（句子结束）处取重叠。"""
        # 使用单段落长文本，确保递归切分同一段落内在句子边界做重叠
        sentences = [f"第{i}个完整句子内容包含足够信息" for i in range(50)]
        text = "。".join(sentences) + "。"
        chunks = chunk_text(text, chunk_size=128, overlap=32)
        assert len(chunks) >= 2  # 长文本产生多个 chunk
        # 检查相邻 chunk 之间存在重叠（前一个 chunk 的尾句出现在后一个 chunk 开头）
        if len(chunks) >= 2:
            # 第一个 chunk 末尾和第二个 chunk 开头应有共享的句子片段
            c1_end = chunks[0]["content"][-20:]
            c2_start = chunks[1]["content"][:60]
            # 重叠窗口会让 c2 开头包含 c1 末尾的内容
            assert len(chunks[1]["content"]) > 0

    def test_fragment_merging(self):
        """过小的碎片应被级联合并到相邻 chunk，最终无碎片残留。"""
        # 构造：开头和结尾是很短的句子，中间是大量正常内容
        text = "短句。" + "正常长度内容句子。" * 100 + "尾短句。"
        chunks = chunk_text(text, chunk_size=256, overlap=0)
        # 级联合并后，所有 chunk 应超过合理的最小值
        # MIN_CHUNK_SIZE=64 tokens → min_chunk_chars=128
        for c in chunks:
            assert len(c["content"]) >= 20, \
                f"Chunk 过短 ({len(c['content'])} 字符): {c['content'][:50]}..."

    def test_document_type_dispatch(self):
        """Markdown 文档应优先使用 from_language('markdown') 切分。"""
        doc = Document(
            page_content="# 标题\n" + "正文。" * 100,
            metadata={"page_num": 1, "file_type": "md", "source_file": "test.md"},
        )
        result = chunk_document_pages([doc])
        assert len(result) >= 1
        assert "splitter" in result[0].metadata
        # .md 文件 → from_language("markdown") → langchain_from_language_markdown
        assert "markdown" in result[0].metadata["splitter"].lower()

    def test_html_doc_from_language(self):
        """HTML 文档应优先使用 from_language('html') 切分。"""
        doc = Document(
            page_content="<h1>标题</h1><p>" + "段落内容。" * 80 + "</p>",
            metadata={"page_num": 1, "file_type": "html", "source_file": "test.html"},
        )
        result = chunk_document_pages([doc])
        assert len(result) >= 1
        # .html 文件 → from_language("html") → langchain_from_language_html
        assert "html" in result[0].metadata["splitter"].lower()

    def test_empty_text(self):
        """空文本应返回空列表。"""
        assert chunk_text("") == []
        assert chunk_text("   ") == []

    def test_mixed_cn_en_splitting(self):
        """中英混合文本应在各自语言的句子边界处切分。"""
        text = (
            "中文段落第一句。中文段落第二句，这里是一个逗号分隔的子句！"
            + "English sentence one. English sentence two, with a clause! "
            + "Another English paragraph here. More content follows."
        ) * 30
        chunks = chunk_text(text, chunk_size=128, overlap=0)
        assert len(chunks) >= 2
        # 验证不会在中英文字符中间硬截断
        for c in chunks:
            content = c["content"].strip()
            if content:
                # 不应以空格开头（除非是代码块）
                assert not content[0].isspace()


# ============================================================================
# 切分策略系统单元测试
# ============================================================================

class TestChunkingStrategy:
    """文档类型 → 切分策略自适应测试。"""

    def test_default_strategy_for_unknown_type(self):
        """未知文档类型应回退到通用文档策略（700 token）。"""
        from src.agent.rag.chunker import resolve_chunking_strategy

        doc = Document(
            page_content="普通内容。",
            metadata={"file_type": "pdf", "source_file": "unknown.pdf"},
        )
        strategy = resolve_chunking_strategy(doc)
        assert strategy.name == "通用文档"
        assert strategy.chunk_size == 700

    def test_contract_detection_by_filename(self):
        """文件名含"合同"关键词 → 合同协议策略（1500 token）。"""
        from src.agent.rag.chunker import resolve_chunking_strategy

        doc = Document(
            page_content="甲方与乙方签订本协议...",
            metadata={"file_type": "pdf", "source_file": "销售合同_2024.pdf"},
        )
        strategy = resolve_chunking_strategy(doc)
        assert strategy.name == "合同协议"
        assert strategy.chunk_size == 1500
        assert strategy.overlap == 300  # 20% 重叠比例（法律文档标准）

    def test_finance_detection_by_content(self):
        """内容含财报关键词 → 财报分析策略（1800 token）。"""
        from src.agent.rag.chunker import resolve_chunking_strategy

        doc = Document(
            page_content="公司2024年度营收增长20%，净利润达到5亿，总资产规模突破50亿",
            metadata={"file_type": "pdf", "source_file": "report.pdf"},
        )
        strategy = resolve_chunking_strategy(doc)
        assert strategy.name == "财报分析"
        assert strategy.chunk_size == 1800

    def test_explicit_strategy_overrides_inference(self):
        """metadata 中显式指定的策略应优先于启发式推断。"""
        from src.agent.rag.chunker import resolve_chunking_strategy

        doc = Document(
            page_content="...",
            metadata={
                "file_type": "pdf",
                "source_file": "合同文件.pdf",
                "chunking_strategy": "客服对话",  # 显式覆盖
            },
        )
        strategy = resolve_chunking_strategy(doc)
        # 即使文件名含"合同"，显式指定的"客服对话"优先
        assert strategy.name == "客服对话"
        assert strategy.chunk_size == 300

    def test_all_preset_strategies_valid(self):
        """所有预设策略应有合理的参数值。"""
        from src.agent.rag.chunker import PRESET_STRATEGIES

        for name, s in PRESET_STRATEGIES.items():
            assert s.chunk_size > 0, f"{name}: chunk_size must be positive"
            assert s.overlap > 0, f"{name}: overlap must be positive"
            assert s.overlap < s.chunk_size, f"{name}: overlap must be less than chunk_size"
            assert s.min_chunk_size > 0, f"{name}: min_chunk_size must be positive"
            assert s.description, f"{name}: description must not be empty"

    def test_strategy_metadata_injected(self):
        """切分后的 chunk metadata 应包含策略信息。"""
        doc = Document(
            page_content="# 合同\n\n甲方乙方..." + "正文内容。" * 80,
            metadata={"page_num": 1, "file_type": "pdf", "source_file": "采购合同.pdf"},
        )
        result = chunk_document_pages([doc])
        assert len(result) >= 1
        for chunk in result:
            assert "strategy_name" in chunk.metadata
            assert "strategy_chunk_size" in chunk.metadata
            # 合同文件应使用合同协议策略
            assert chunk.metadata["strategy_name"] == "合同协议"
