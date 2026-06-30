"""HyDE假设文档嵌入节点（hyde.py）
=======================================
在 RAG 查询流水线中的角色定位：
  处于流水线的**第二阶段**（查询增强），位于查询改写之后、检索之前。
  通过 LLM 生成一段针对用户查询的"假设性回答"（Hypothetical Document），
  将此假回答的向量嵌入用于后续稠密检索，
  从而弥合短查询与长文档之间在向量空间中的语义鸿沟。

所属流水线阶段：
  RAG查询流水线 → [rewrite_query] → [hyde] → [retrieve] → [rerank] → [compress] → [generate_rag]

核心算法原理（HyDE, Gao et al. 2022）：
  用户查询通常是短文本（几词到一句话），而知识库文档是长文本（段落级别）。
  两者在嵌入空间中的距离往往较大，导致直接使用查询向量检索召回率低。
  HyDE 让 LLM 先生成一段假设回答（模仿文档风格的长文本），
  再将假设回答向量化并用于检索 ——
  因为假设回答与真实文档在风格和长度上更接近，
  其向量嵌入也更靠近目标文档所在的向量区域，从而提升召回率。

跳过策略（避免不必要的 LLM 调用）：
  - 查询过长（>100字符）：本身已接近文档长度，不需要假设回答来桥接。
  - 纯关键词查询（<20字符且无问号标记）：非自然语言问题，生成假设回答无意义。
  - 上游节点出错：此时查询可能无效，跳过 HyDE 直接降级到普通检索。
"""

from typing import Any

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.state.rag import RAGState

# ---------------------------------------------------------------------------
# HyDE 假设回答生成提示词模板
# ---------------------------------------------------------------------------
# 设计考量：
#   - 角色设定为"知识库助手"，模拟生成知识库文档风格的文字。
#   - 明确要求"不需要真实信息"，解除 LLM 的事实性约束，
#     使其能够自由生成一个"看起来像文档"的假设性文字。
#   - 限制长度 2-4句 / 100字以内，控制生成的嵌入质量（过短无效，过长稀释关键语义）。
#   - 占位符 {query} 由调用方在运行时注入用户查询。
HYDE_PROMPT = """你是一个知识库助手。请根据下面的问题，生成一段假设性的回答。

规则：
- 不需要真实信息，只需要生成一段看起来像文档内容的文字
- 包含关键术语和概念
- 2-4句话，100字以内
- 用中文回答

问题：{query}

假设回答："""


async def hyde_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """生成 HyDE 假设回答，用于桥接查询与文档的向量空间鸿沟。

    设计理由：
      短查询（如"什么是RAG"）与文档之间的向量距离通常较远，
      直接检索容易遗漏相关文档。
      通过生成一段假设性回答插入检索流程，
      能够显著提升稠密检索对短查询和抽象问题的召回率，
      同时不影响稀疏检索的精确匹配能力。

    参数：
      state (RAGState):
        当前 RAG 图状态，包含：
          - \"rewritten_query\" (str, 优先): 经查询改写节点处理后的查询。
          - \"query\" (str, 降级): 原始查询，当 rewritten_query 为空时使用。
      runtime (Runtime[ContextSchema]):
        LangGraph 运行时，携带应用上下文配置。

    返回值：
      dict[str, Any]:
        - \"hypothesis_answer\" (str): LLM 生成的假设性回答文本。
          HyDE 被跳过时返回空字符串。
          LLM 调用失败时也返回空字符串（HyDE 是可选的优化步骤）。

    分支条件与跳过逻辑：
      - query 为空 → 直接返回空假设回答。
      - query > 100字符 → 跳过 HyDE（查询本身已接近文档长度）。
      - query < 20字符且无问号标记 → 跳过 HyDE（纯关键词查询）。
      - 其余情况 → 调用 LLM 生成假设回答。
    """
    # ----- 获取查询：优先使用改写后的查询，其次使用原始查询 -----
    query = state.get("rewritten_query") or state.get("query", "")

    if not query:
        return {"hypothesis_answer": ""}

    # ----- 跳过条件一：查询过长 -----
    # 阈值选择理由：
    #   100字符约等于一段中等长度的中文段落。
    #   若用户查询本身已达此长度，其语义信息已足够丰富，
    #   向量化后可直接定位到目标文档区域，无需 HyDE 桥接。
    #   同时避免不必要的 LLM 调用，节省延迟和费用。
    if len(query) > 100:
        return {"hypothesis_answer": ""}

    # ----- 跳过条件二：纯关键词查询（非自然语言问题） -----
    # 阈值选择理由：
    #   20字符约等于4-5个中文词。
    #   如果查询短于此阈值且不包含任何疑问标记（什么/如何/怎么/为什么/哪里/谁/？/?），
    #   则可判定为用户输入了关键词而非自然语言问句。
    #   关键词查询已经适合直接检索，生成假设回答反而可能引入无关语义噪声。
    question_markers = ["什么", "如何", "怎么", "为什么", "哪里", "谁", "？", "?"]
    if len(query) < 20 and not any(m in query for m in question_markers):
        return {"hypothesis_answer": ""}

    try:
        # ----- 调用 LLM 生成假设回答 -----
        # 使用独立的 SystemMessage 强化"文档写作助手"角色意识。
        # HYDE_PROMPT 中的 {query} 占位符被用户查询替换，形成完整的假设生成指令。
        response = await model.ainvoke([
            SystemMessage(content="你是文档写作助手，生成假设性回答。"),
            HumanMessage(content=HYDE_PROMPT.format(query=query)),
        ])
        hypothesis = (response.content or "").strip()
        return {"hypothesis_answer": hypothesis}
    except Exception:
        # ----- HyDE 失败时的降级策略：返回空假设回答 -----
        # 设计考量：
        #   HyDE 是可选优化步骤，不是必须步骤。
        #   当 LLM 调用失败时，下游 retrieve 节点会自动降级为普通混合检索
        #   （检测到 hypothesis_answer 为空，使用标准 hybrid_retrieve 而非 hyde_hybrid_retrieve）。
        #   这样可以保证系统的可用性，不会因 HyDE 失败而阻塞整个 RAG 流程。
        return {"hypothesis_answer": ""}
