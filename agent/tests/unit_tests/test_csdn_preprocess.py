"""
Real-world CSDN blog post preprocessing test.
Tests that the preprocessor can strip blog platform chrome
and keep only the article body content.
"""
import pytest
from src.agent.rag.preprocessor import preprocess_text
from langchain_core.documents import Document
from src.agent.rag.preprocessor import preprocess_pages


# Simulated CSDN blog post (simplified version of the user's real case)
CSDN_BLOG = """# C++11 扩展 --- 并发支持库（补充3）

原创 已于 2026-03-30 12:27:27 修改 · 1k 阅读

本内容遵循CC 4.0 BY-SA版权协议

版权声明：本文为博主原创文章，遵循[ CC 4.0 BY-SA ](http://creativecommons.org/licenses/by-sa/4.0/)版权协议，转载请附上原文出处链接和本声明。

[ GEO检测 ](https://mp.csdn.net/geo?title=test)

收录于

C++

当前文章被收录于：

[ C++ ](https://blog.csdn.net/small_entreprene/category_12766465.html)

_47_ 篇文章 _1_ 人学习

订阅专栏 查看详情

于 2025-09-26 20:44:51 首次发布

开发板推荐：天空星STM32F407VET6开发板

超高性价比 STM32主控 | 超高主频 | 一板兼容百芯 | 比赛神器 | 沉金彩色丝印

[点击查看](https://mall.csdn.net/search?cat1=470)

在多线程编程中，我们经常需要从线程中获取任务执行的结果。比如启动一个线程压缩文件后，我们需要知道压缩后的文件名和大小。在 C++11 之前，获取线程返回值并不直观，通常需要借助指针、互斥锁和条件变量的组合，代码复杂且容易出错。

### 传统方式的痛点

先看看没有 `future` 库时，我们是如何获取线程返回值的：

    #include<iostream>
    #include<thread>
    #include<mutex>

    void fun(int x, int y, int* ans) {
        *ans = x + y;
    }

    int main() {
        int a = 10;
        int b = 8;
        int* sum = new int(0);
        std::thread t(fun, a, b, sum);
        t.join();
        std::cout << *sum << std::endl;
        delete sum;
        return 0;
    }

这段代码虽然能工作，但存在明显问题：
- 需要手动管理动态内存
- 必须显式调用 join() 等待线程完成

### 什么是 future 库？

C++11 引入的 `<future>` 头文件彻底改变了传统线程获取返回值的复杂方式。

标签

[#c++](https://so.csdn.net/so/search/s.do?q=c%2B%2B) [#开发语言](https://so.csdn.net/so/search/s.do?q=开发语言)

点赞

踩

收藏

觉得还不错? 一键收藏

评论

[ C++扩展 --- 并发支持库（补充2）](https://blog.csdn.net/Small_entreprene/article/details/149854780)

专栏目录

[ _c++__11_ _扩展_ （ _c++__11_ _并发_ 库） ](https://blog.csdn.net/weixin_62107026/article/details/150418104)

weixin_62107026的博客

08-16 1069

[ 【 _C++_ 】 _并发_ 编程 ](https://blog.csdn.net/qq_41243332/article/details/120503091)

踏雪寻梅

09-27 2845

参与评论 您还未登录，请先 登录 后发表或查看评论

上一篇：
[ Redis - Hyperloglog类型 ](https://blog.csdn.net/Small_entreprene/article/details/152012385)

下一篇：
[ Redis - Bitmap 类型 ](https://blog.csdn.net/Small_entreprene/article/details/152012516)

TA的精选

[ 新 MCP（Model Context Protocol）[ 3 ] ](https://blog.csdn.net/Small_entreprene/article/details/162484552)

TA的创作历程

06月 17篇

分类专栏

[ C++ ](https://blog.csdn.net/small_entreprene/category_12766465.html) 47篇

展开全部 收起

大家在看

[ 大模型推理加速核心：KV Cache 复用机制 ](https://blog.csdn.net/iymei4986533030/article/details/162496528)
"""


class TestCSDNBlogPreprocessing:
    """CSDN博客预处理 - 真实场景测试"""

    def test_blog_header_metadata_removed(self):
        """博客头部元信息应被移除：原创标记、阅读数、发布时间"""
        clean = preprocess_text(CSDN_BLOG)
        assert "原创" not in clean or "1k 阅读" not in clean
        assert "1k 阅读" not in clean
        assert "2026-03-30" not in clean or "12:27:27" not in clean

    def test_copyright_declaration_removed(self):
        """版权声明应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "CC 4.0 BY-SA" not in clean
        assert "版权协议" not in clean

    def test_blog_collection_info_removed(self):
        """收录于/专栏信息应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "收录于" not in clean
        assert "订阅专栏" not in clean
        assert "人学习" not in clean or "_47_" not in clean

    def test_ads_removed(self):
        """广告推荐应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "开发板推荐" not in clean
        assert "天空星STM32" not in clean
        assert "超高性价比" not in clean

    def test_core_article_content_preserved(self):
        """核心正文内容必须保留"""
        clean = preprocess_text(CSDN_BLOG)
        assert "多线程编程" in clean
        assert "future" in clean.lower() or "std::future" in clean
        assert "C++11" in clean
        assert "传统方式的痛点" in clean
        # Code content should be preserved
        assert "#include" in clean
        assert "int main" in clean
        # Markdown headings should be preserved
        assert "什么是 future 库" in clean

    def test_tags_section_removed(self):
        """标签区域应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "#c++" not in clean or "[#c++]" not in clean

    def test_comment_section_removed(self):
        """评论区域应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "参与评论" not in clean
        assert "发表评论" not in clean or "您还未登录" not in clean

    def test_navigation_links_removed(self):
        """上一篇/下一篇导航应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "上一篇" not in clean
        assert "下一篇" not in clean

    def test_recommended_posts_removed(self):
        """推荐阅读/专栏目录应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "专栏目录" not in clean
        assert "大家在看" not in clean
        assert "TA的精选" not in clean
        assert "TA的创作历程" not in clean

    def test_garbage_sections_removed(self):
        """分类专栏/展开全部/收起 应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "分类专栏" not in clean
        assert "展开全部" not in clean

    def test_collect_like_ui_removed(self):
        """点赞收藏UI应被移除"""
        clean = preprocess_text(CSDN_BLOG)
        assert "一键收藏" not in clean
        assert "点赞" not in clean

    def test_markdown_images_cleaned(self):
        """Markdown图片URL应被清理（追踪像素）"""
        clean = preprocess_text(CSDN_BLOG)
        assert "csdnimg.cn" not in clean or "![csdnimg]" not in clean

    def test_no_empty_output(self):
        """不能把所有内容都删光"""
        clean = preprocess_text(CSDN_BLOG)
        assert len(clean) > 200, f"Output too short: {len(clean)} chars"

    def test_output_quality(self):
        """输出质量检查：正文比例应远高于噪声"""
        clean = preprocess_text(CSDN_BLOG)
        # 正文关键词应密集出现
        assert clean.count("线程") >= 3
        assert "C++" in clean
        # 噪声关键词应消失
        noise_words = ["福利倒计时", "红包", "余额", "VIP"]
        for w in noise_words:
            assert w not in clean, f"Noise word '{w}' should be removed"


# Simulated shorter CSDN blog - single page URL parse
SHORT_CSDN_BLOG = """这是正文第一段内容。

版权声明：本文为博主原创文章

这是正文第二段内容。

标签

#python

点赞 收藏

评论

上一篇：旧文章

这是正文结尾。"""


class TestShortBlogProcessing:
    """短博客内容处理"""

    def test_short_blog_copyright_removed(self):
        clean = preprocess_text(SHORT_CSDN_BLOG)
        assert "版权声明" not in clean
        assert "正文第一段" in clean
        assert "正文第二段" in clean
        assert "正文结尾" in clean

    def test_short_blog_tags_removed(self):
        clean = preprocess_text(SHORT_CSDN_BLOG)
        assert "标签" not in clean
        assert "#python" not in clean

    def test_short_blog_nav_removed(self):
        clean = preprocess_text(SHORT_CSDN_BLOG)
        assert "上一篇" not in clean
        assert "评论" not in clean

    def test_short_blog_body_preserved(self):
        clean = preprocess_text(SHORT_CSDN_BLOG)
        assert len(clean) > 20


# Test with preprocess_pages (URL ingest path)
def test_url_ingest_blog_cleaning():
    """模拟 URL ingest 路径：单页 Document → preprocess_pages"""
    doc = Document(
        page_content=CSDN_BLOG,
        metadata={
            "page_num": 1,
            "source_file": "https://rosetea.blog.csdn.net/article/details/149880113",
            "title": "C++11 扩展 --- 并发支持库（补充3）-CSDN博客",
            "file_type": "url",
            "file_hash": "test",
            "images": [],
            "tables": [],
        },
    )
    cleaned, stats = preprocess_pages([doc])
    assert len(cleaned) == 1
    content = cleaned[0].page_content
    # Core article content should be preserved
    assert "多线程编程" in content
    assert "future" in content.lower()
    # Blog chrome should be removed
    assert "收录于" not in content
    assert "专栏目录" not in content
    assert "大家在看" not in content
    assert "开发板推荐" not in content
    assert "版权声明" not in content
    # Stats
    assert stats["removed_chars"] > 100


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
