"""网络操作工具 —— 网页搜索和内容抓取。

本模块提供智能体的互联网访问能力：
- web_search:  通过 DuckDuckGo 匿名搜索（前 5 条结果）
- web_fetch:   抓取网页并提取纯文本内容

安全说明：
- 两个工具的风险等级均为 "confirm"，需要用户确认
- web_search 使用 DuckDuckGo 匿名搜索 API，不依赖任何 API 密钥
- web_fetch 有 15 秒超时限制，结果截断至 5000 字符
"""

import asyncio
import re

import httpx
from duckduckgo_search import DDGS
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer


# ---------------------------------------------------------------------------
# Pydantic 输入模型
# ---------------------------------------------------------------------------


class WebSearchInput(BaseModel):
    """web_search 工具的参数模型。"""
    query: str = Field(description="搜索查询字符串")


class WebFetchInput(BaseModel):
    """web_fetch 工具的参数模型。"""
    url: str = Field(description="目标网页的完整 URL，必须包含 http:// 或 https://")


# ---------------------------------------------------------------------------
# @tool 装饰的工具函数
# ---------------------------------------------------------------------------


@tool(args_schema=WebSearchInput)
async def web_search(query: str) -> str:
    """联网搜索（需要用户确认），通过 DuckDuckGo 返回前 5 条结果。

    使用 duckduckgo_search 库进行匿名搜索，无需 API 密钥。
    每条结果包含：序号、标题、URL、正文摘要（200 字符）。

    搜索过程通过 asyncio.to_thread 卸载到线程池，
    确保不阻塞 ASGI 事件循环。

    Args:
        query: 搜索查询字符串

    Returns:
        str: 格式化的搜索结果文本，搜索失败或无结果时返回错误/提示信息
    """
    def _search():
        """在线程池中执行的同步搜索操作。"""
        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=5))

    try:
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "web_search", "stage": "searching", "query": query[:100]})
        except Exception:
            pass
        results = await asyncio.to_thread(_search)
    except Exception as e:
        return f"❌ 搜索失败: {e}"

    if not results:
        return "未找到搜索结果，试试换个关键词。"

    lines = []
    for i, r in enumerate(results, 1):
        lines.append(
            f"{i}. {r['title']}\n"
            f"   {r['href']}\n"
            f"   {r['body'][:200]}"  # 截断正文至 200 字符
        )
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "web_search", "stage": "done", "result_count": len(results)})
    except Exception:
        pass
    return "\n\n".join(lines)


@tool(args_schema=WebFetchInput)
async def web_fetch(url: str) -> str:
    """获取网页内容并提取纯文本（需要用户确认）。

    使用 httpx.AsyncClient 进行非阻塞 HTTP 请求，避免在 ASGI 事件循环中
    阻塞其他并发请求。处理流程：
    1. URL 安全校验（SSRF 防护：拒绝私有 IP、云 metadata 端点）
    2. 发送 HTTP GET 请求（User-Agent: Mozilla/5.0，15 秒超时，不跟随重定向）
    3. 去除 <script> 和 <style> 标签及其内容
    4. 去除所有 HTML 标签
    5. 压缩多余空白字符
    6. 截断至 5000 字符

    Args:
        url: 目标网页的完整 URL（必须包含 http:// 或 https://）

    Returns:
        str: 提取的纯文本内容（最多 5000 字符），失败时返回错误信息
    """
    # SSRF 防护：URL 安全校验
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "web_fetch", "stage": "validating", "url": url[:100]})
    except Exception:
        pass
    from src.agent.sandbox.net_sandbox import net_sandbox
    url_result = net_sandbox.validate_url(url)
    if not url_result.ok:
        return f"⛔ URL 安全校验未通过: {url_result.message}"

    safe_url = url_result.sanitized_url
    try:
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "web_fetch", "stage": "fetching", "url": safe_url[:100]})
        except Exception:
            pass
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(
                safe_url, headers={"User-Agent": "Mozilla/5.0"},
            )
            html = resp.text
        # 去除 <script> 标签及其内容（含内联脚本）
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "web_fetch", "stage": "extracting"})
        except Exception:
            pass
        text = re.sub(
            r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE
        )
        # 去除 <style> 标签及其内容（含内联样式）
        text = re.sub(
            r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE
        )
        # 去除所有 HTML 标签
        text = re.sub(r"<[^>]+>", " ", text)
        # 压缩连续空白字符为单个空格
        text = re.sub(r"\s+", " ", text).strip()
        # 截断过长内容
        result = text[:5000] if len(text) > 5000 else text
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "web_fetch", "stage": "done", "result_len": len(result)})
        except Exception:
            pass
        return result
    except httpx.HTTPError as e:
        return f"❌ 获取网页失败: {e}"
