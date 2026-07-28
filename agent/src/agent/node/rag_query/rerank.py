"""重排序节点（rerank.py）
===============================
在 RAG 查询流水线中的角色定位：
  处于流水线的**第四阶段**（候选精排），位于混合检索之后、上下文压缩之前。
  对混合检索返回的15个候选文档块进行精细化重排序，
  使用 Cross-Encoder 模型逐一评估每个文档块与查询的深度语义相关性，
  通过动态分数阈值策略自动确定最优返回数量。

所属流水线阶段：
  RAG查询流水线 → [rewrite_query] → [hyde] → [retrieve] → [rerank] → [compress] → [generate_rag]

核心算法——Cross-Encoder 精排 + 动态分数阈值选择（v2）：

  Cross-Encoder vs Bi-Encoder：
    - Bi-Encoder（双塔模型）：查询与文档独立编码，速度快，适合大规模初排。
    - Cross-Encoder（交叉编码器）：(查询, 文档) 联合编码，精度高，适合小规模精排。

  动态分数阈值策略（替代固定 top-k）：
    1. Cross-Encoder 对所有候选打分
    2. 计算动态阈值 = max_score × score_threshold（默认 0.5）
    3. 选取所有分数 ≥ 阈值的 chunk
    4. 兜底：通过数不足 min_k（3）时取 top min_k
    5. 截断：通过数超过 max_k（12）时取 top max_k

  优势：
    - 高质量查询（多文档高度匹配）→ 自动返回更多结果，充分利用上下文窗口
    - 低质量查询（仅个别文档相关）→ 自动过滤弱相关结果，减少噪音
    - 避免固定 k 的两难：太小浪费窗口，太大引入噪音

降级策略：
  当 Cross-Encoder 重排序失败时（如模型未加载、推理异常等），
  回退为直接使用原始检索分数排序，取 min_k 作为兜底返回。
  虽然失去了精排带来的准确度提升，
  但保证了系统可用性（混合检索的初始排序本身已具有一定的相关性排序能力）。
"""

import time
from typing import Any

from langgraph.runtime import Runtime
from langgraph.config import get_stream_writer

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGState
from src.agent.rag.reranker import rerank


async def rerank_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """使用 Cross-Encoder 对检索结果进行重排序，精选 top-8 最相关文档块。

    设计理由：
      混合检索返回的候选集（15个文档块）的排序基于向量相似度和关键词匹配的融合分数，
      这个分数能够区分大致相关与不相关的文档，但对"高度相关"与"一般相关"的区分能力较弱。
      Cross-Encoder 将查询与文档拼接后通过完整的 Transformer 推理，
      能够捕捉深层的语义匹配信号，从而更准确地区分文档的相关性等级。

      截取 top-8 而非全部15个的原因：
      上下文窗口有限，提供给生成模型的文档块数量需要控制在合理范围内。
      8个文档块（每个约 500-1000 tokens）总计约 4000-8000 tokens，
      留出足够空间给系统提示和用户查询。

    参数：
      state (RAGState):
        当前 RAG 图状态，包含：
          - \"retrieved_chunks\" (list): 混合检索节点输出的候选文档块列表（最多15个）。
          - \"rewritten_query\" (str, 优先): 经查询改写后的查询文本，用于重排序评分。
          - \"query\" (str, 降级): 原始查询，当 rewritten_query 为空时使用。
      runtime (Runtime[ContextSchema]):
        LangGraph 运行时，携带应用上下文配置。

    返回值：
      dict[str, Any]:
        - \"reranked_chunks\" (list): 重排序后的文档块列表，按相关性降序排列，最多8个。
          每个元素结构与输入文档块相同，但 score 字段更新为 Cross-Encoder 得分。
          失败时返回原始候选集的前8个作为降级结果。
        - \"error\" (str, 可选): 重排序异常时的错误信息。

    边界情况处理：
      - 候选集为空 → 直接返回空列表，不做重排序。
      - Cross-Encoder 异常 → 降级为截取前8个候选文档块，保证下游可用。
    """
    chunks = state.get("retrieved_chunks", [])
    query = state.get("rewritten_query") or state.get("query", "")

    try:
        writer = get_stream_writer()
        writer({"type": "query:stage", "stage": "rerank", "status": "running", "message": f"正在重排序 {len(chunks)} 个候选...", "timestamp": time.time()})
    except Exception:
        pass

    # ----- 候选集为空：无需重排序，直接返回空列表 -----
    if not chunks:
        return {"reranked_chunks": []}

    try:
        # ----- 调用 Cross-Encoder 动态阈值重排序 -----
        # rerank() 使用动态分数阈值策略：
        #   - score_threshold=0.5: 只保留分数 ≥ max_score×0.5 的 chunk
        #   - min_k=3: 兜底最少返回 3 条
        #   - max_k=12: 高质量查询最多返回 12 条
        # 相比旧版固定 top_k=8，此策略自适应查询难度，
        # 既允许优质查询获取更多上下文，也过滤劣质查询的噪音。
        reranked = rerank(
            query, chunks,
            top_k=8,             # 保留向后兼容
            max_k=12,            # 动态上限：高质量查询可返回更多
            min_k=3,             # 兜底下限：保证最少返回量
            score_threshold=0.5, # 分数比率阈值（50% of max）
        )
        try:
            writer = get_stream_writer()
            writer({"type": "query:stage", "stage": "rerank", "status": "completed", "message": f"重排序完成: {len(reranked)} 个结果", "timestamp": time.time()})
        except Exception:
            pass
        return {"reranked_chunks": reranked}
    except Exception as e:
        # ----- 重排序失败降级：直接使用原始候选集的前 min_k 个 -----
        # 设计考量：
        #   混合检索（dense + sparse）本身返回的顺序已有一定的相关性排序能力。
        #   在 Cross-Encoder 不可用时，按原始顺序截取 min_k 个作为保守策略，
        #   确保下游节点能获得（虽然不是最精确的）候选文档。
        #   等效于退化为"不精排的 RAG 流水线"。
        return {"reranked_chunks": chunks[:3], "error": str(e)}
