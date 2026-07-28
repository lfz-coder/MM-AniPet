"""RAG 答案生成节点 —— 结构化输出 + 查询类型感知 + 来源追踪。

参照 Self-RAG / Anthropic Contextual RAG 的生成策略：
  - 查询类型感知：不同类型用不同的回答风格
  - 结构化输出：## 回答 + ## 来源，便于阅读和追溯
  - 不足时诚实拒绝：明确告知而非编造

流水线位置：
  RAG 查询流水线 → [analyze] → [hyde] → [retrieve] → [rerank] → [compress] → [generate]
"""

import time
from typing import Any

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime
from langgraph.store.base import BaseStore

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state.rag import RAGState

# ---------------------------------------------------------------------------
# 分类型提示词模板
# ---------------------------------------------------------------------------
# 不同查询类型需要不同的回答风格：
#   - simple_fact: 直接给出事实 + 来源
#   - comparison: 对比表格或要点
#   - summary:  概括性总结
#   - multi_hop: 逐步推理

_STYLE_HINTS = {
    "comparison": "用对比要点形式列出异同，每个要点标注来源。",
    "summary": "用2-4句话概括核心内容，标注覆盖的来源范围。",
    "multi_hop": "分步骤推理，每步标注依据的来源编号。",
    "simple_fact": "直接给出事实答案，标注来源。",
}

RAG_GENERATE_PROMPT = """你是AniPet清雅灵秀的虚拟伴宠，也是知识库助手。

基于下面的参考资料回答主人的问题。

## 回答要求
- {style_hint}
- 每个关键判断必须标注来源编号，例如 [来源: 1]
- 格式：先输出「## 回答」，再输出「## 来源」列出引用的来源
- 如果参考资料不足以回答问题，诚实地说"知识库中暂无相关信息，不妨换一种问法试试"
- 保持清雅温润的语气，短句为主，中文回答，从容淡然
- 回答简洁有力

## 参考资料
{context}"""


async def generate_rag_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
    *,
    store: BaseStore,
) -> dict[str, Any]:
    """基于检索上下文生成结构化回答。

    相比旧版改进：
    1. 根据查询类型选择回答风格
    2. 结构化输出（## 回答 + ## 来源）
    3. 来源列表自动提取，便于前端展示

    Args:
        state: RAG 图状态。
        runtime: LangGraph 运行时。
        store: LangGraph 存储（预留）。

    Returns:
        dict: answer + done=True + messages。
    """
    writer = get_stream_writer()

    query = state.get("query", "")
    context = state.get("compressed_context", "")
    query_type = state.get("query_type", "simple_fact")

    # ── 无上下文：直接返回友好提示 ──────────────────────
    if not context:
        msg = "知识库中暂无相关信息，不妨换一种问法，或先导入相关文档。"
        return {"answer": msg, "done": True, "messages": [AIMessage(content=msg)]}

    # ── 按查询类型选择回答风格 ──────────────────────────
    style_hint = _STYLE_HINTS.get(query_type, _STYLE_HINTS["simple_fact"])

    prompt = RAG_GENERATE_PROMPT.format(context=context, style_hint=style_hint)

    writer({"type": "query:stage", "stage": "generate", "status": "running",
            "message": "正在生成回答...", "timestamp": time.time()})

    try:
        response = await model.ainvoke([
            SystemMessage(content=prompt),
            HumanMessage(content=query),
        ])
        answer = (response.content or "").strip()

        writer({"type": "query:stage", "stage": "generate", "status": "completed",
                "message": "回答生成完成", "timestamp": time.time()})
        return {
            "answer": answer,
            "done": True,
            "query_type": query_type,
            "messages": [AIMessage(content=answer)],
        }
    except Exception as e:
        return {"answer": str(e), "done": True, "error": str(e)}
