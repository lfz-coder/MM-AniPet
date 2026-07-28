"""知识库检索工具 —— 供 task_graph 的 think→execute 循环调用。

将 RAG 流水线的检索+重排序+压缩三个阶段封装为独立函数，
让 task_graph 在执行多步骤任务时能够检索本地知识库中的文档内容。

与 rag_graph 的区别：
- rag_graph：完整的六阶段流水线（含 LLM 改写、HyDE、生成回答），面向纯问答
- 本工具：只做检索+精排+压缩，不生成回答，面向 task_graph 作为信息来源

使用场景示例：
- "查文档里的销售数据，然后生成报表" → task_graph 先调此工具检索，
  拿到上下文后再调 write_file 生成报表
- "根据知识库里的指南帮我配置环境" → task_graph 先用此工具查指南，
  再调 run_shell 执行配置命令
"""

from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer

from src.agent.rag.retriever import hybrid_retrieve
from src.agent.rag.reranker import rerank
from src.agent.rag.compressor import compress_context


class SearchKnowledgeBaseInput(BaseModel):
    """search_knowledge_base 工具的参数模型。"""
    query: str = Field(
        description="检索查询文本，应尽可能具体（如「2025年销售数据」而非「数据」）",
    )


@tool(args_schema=SearchKnowledgeBaseInput)
def search_knowledge_base(query: str) -> str:
    """搜索本地知识库，返回带来源标注的相关文档内容。

    用于查询用户之前导入的文档（PDF/Word/Markdown/TXT 等）。
    适用场景：需要从文档中查找信息来辅助完成任务时使用。
    返回结果包含 [来源 N: 文件名 页码] 格式的引用标注。

    这是 RAG 流水线的"只读"版本：执行混合检索（稠密+稀疏）、
    Cross-Encoder 重排序和上下文压缩，但不调用 LLM 生成回答。
    返回带来源标注的压缩上下文，供 task_graph 的 LLM 在决策时参考。

    参数：
        query: 检索查询文本，应尽可能具体（如"2025年销售数据"而非"数据"）。

    返回值：
        str: 格式化的检索结果，包含来源标注（如"[来源 1: report.pdf 第3页]"）。
             知识库为空或无相关结果时返回友好提示语。
             检索异常时返回错误信息。
    """
    if not query or not query.strip():
        return "[知识库检索] 查询为空，请提供具体的检索关键词。"

    try:
        # 阶段 1：混合检索（稠密语义 + 稀疏关键词），初召回 15 个候选
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "rag_search", "stage": "retrieving", "query": query[:100]})
        except Exception:
            pass
        chunks = hybrid_retrieve(query.strip(), top_k=15, filter_active=True)

        if not chunks:
            return (
                "知识库中没有找到与「{}」相关的内容。"
                "不妨换一种问法，或先用 /import 导入相关文档。").format(query.strip())

        # 阶段 2：Cross-Encoder 动态阈值重排序
        # score_threshold=0.5: 只保留分数 ≥ max×0.5 的chunk
        # min_k=3 兜底，max_k=12 上限
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "rag_search", "stage": "reranking", "candidates": len(chunks)})
        except Exception:
            pass
        reranked = rerank(
            query.strip(), chunks,
            top_k=8, max_k=12, min_k=3, score_threshold=0.5,
        )

        # 阶段 3：去重 + 截断 + 来源标注，压缩为上下文字符串（最多 4000 tokens）
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "rag_search", "stage": "compressing", "chunks": len(reranked)})
        except Exception:
            pass
        context = compress_context(reranked)

        if not context:
            try:
                writer = get_stream_writer()
                writer({"type": "tool_progress", "tool": "rag_search", "stage": "done", "result_len": 0})
            except Exception:
                pass
            return "知识库中找到了相关内容，但压缩后为空，请尝试缩小查询范围。"

        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "rag_search", "stage": "done", "result_len": len(context) if context else 0})
        except Exception:
            pass
        return context

    except Exception as e:
        # 检索异常：返回错误信息而非抛出，保证 task_graph 不崩溃
        return f"[知识库检索失败] {str(e)}"
