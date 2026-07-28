"""查询分析节点 —— 分类 + 拆解 + 关键词提取。

参照 Google Query Understanding / LlamaIndex QueryTransform 的策略，
在单次 LLM 调用中完成三项任务：
  1. 查询分类：判定问题类型，指导后续检索和生成策略
  2. 子查询拆解：复合问题拆为独立子查询（多路召回 + 结果合并）
  3. 关键词提取：提取精确关键词供稀疏检索使用

流水线位置：
  RAG 查询流水线 → [analyze] → [hyde] → [retrieve] → [rerank] → [compress] → [generate]
"""

import json
import logging
import time
from typing import Any

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state.rag import RAGState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 查询分析提示词 —— 一行完成分类 + 拆解 + 关键词提取
# ---------------------------------------------------------------------------
# 设计参照 Google Query Understanding 的三段式：
#   - 意图分类（决定后续路由）
#   - 实体/关键词抽取（增强稀疏检索）
#   - 查询改写/拆解（增强稠密检索）
#
# 输出 JSON 格式以便程序化消费，同时保留 rewritten_query 向后兼容。

ANALYZE_PROMPT = """你是查询分析专家。分析用户的文档查询，输出 JSON：

{{
  "type": "simple_fact | comparison | summary | multi_hop",
  "sub_queries": ["拆解后的子查询1", "子查询2"],
  "keywords": ["关键", "词", "列表"],
  "step_back": "更抽象的上层问题",
  "rewritten": "改写后的主查询"
}}

规则：
- type:
  simple_fact=查具体事实/数字 → 精准检索
  comparison=对比多个事物 → 多路检索后合并
  summary=要求总结概括 → 广泛召回
  multi_hop=需要多步推理 → 拆解子查询链
- sub_queries: 复合问题拆为 1-3 个独立子查询，简单问题就 1 个
- keywords: 3-8 个用于 BM25 稀疏检索的精确关键词（专有名词、术语、数字）
- step_back: 比原问题高一层抽象，用于扩大召回面。
  如"2024年DeepSeek-V2的架构创新" → "大语言模型架构演进"
- rewritten: 消解指代、补全上下文后的完整查询

用户查询: {user_query}

只输出 JSON，不要解释。"""


async def rewrite_query_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """查询分析：分类类型、拆解复合问题、提取关键词。

    将原 rewrite_query 升级为完整的查询分析节点。
    单次 LLM 调用完成分类 + 拆解 + 关键词提取，
    输出结构化的分析结果供下游节点按需取用。

    Args:
        state: RAG 图状态，需含 query 或 messages。
        runtime: LangGraph 运行时。

    Returns:
        dict: rewritten_query(向后兼容) + query_type + sub_queries
              + keywords + step_back_question
    """
    writer = get_stream_writer()
    writer({"type": "query:stage", "stage": "rewrite", "status": "running",
            "message": "正在分析查询意图...", "timestamp": time.time()})

    query = state.get("query", "")
    if not query:
        messages = state.get("messages", [])
        if messages:
            last = messages[-1]
            query = last.content if hasattr(last, "content") else str(last)

    if not query:
        return {
            "rewritten_query": "",
            "query_type": "simple_fact",
            "sub_queries": [],
            "keywords": [],
            "step_back_question": "",
            "error": "No query provided",
        }

    # ── 快速通道：极短查询（≤5字）直接当关键词处理 ──
    if len(query) <= 5:
        return {
            "rewritten_query": query,
            "query_type": "simple_fact",
            "sub_queries": [query],
            "keywords": [query],
            "step_back_question": "",
        }

    try:
        response = await model.ainvoke([
            SystemMessage(content="你是查询分析专家，只输出 JSON。"),
            HumanMessage(content=ANALYZE_PROMPT.format(user_query=query)),
        ])
        raw = (response.content or "").strip()

        # 提取 JSON（LLM 可能在前后加 ```json ... ```）
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1]
            if raw.endswith("```"):
                raw = raw[:-3]
        result = json.loads(raw)

    except (json.JSONDecodeError, Exception) as e:
        logger.warning(f"查询分析 JSON 解析失败，降级为简单透传: {e}")
        return {
            "rewritten_query": query,
            "query_type": "simple_fact",
            "sub_queries": [query],
            "keywords": [query],
            "step_back_question": "",
        }

    writer({"type": "query:stage", "stage": "rewrite", "status": "completed",
            "message": "查询分析完成", "timestamp": time.time()})
    return {
        "rewritten_query": result.get("rewritten", query),
        "query_type": result.get("type", "simple_fact"),
        "sub_queries": result.get("sub_queries", [query]),
        "keywords": result.get("keywords", []),
        "step_back_question": result.get("step_back", ""),
    }
