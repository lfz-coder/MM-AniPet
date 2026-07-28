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

动态按需触发策略（减少不必要的 LLM 调用）：
  ┌─────────────────────────────────────────────────────────────┐
  │ 触发 HyDE（语义桥接收益大）：                                 │
  │   - 短查询（<20字符）且非纯编码 → 语义信息不足，HyDE 桥接     │
  │   - 纯关键词查询（无完整主谓结构）→ 需要扩展为文档风格文本    │
  │                                                             │
  │ 跳过 HyDE（直接检索更高效）：                                 │
  │   - 长完整问句（≥20字符且有疑问结构）→ 语义已足够丰富         │
  │   - 纯编码/编号查询（设备编号、订单号、纯数字）→ 精确匹配     │
  │   - 上游节点出错 → 降级到普通检索                            │
  └─────────────────────────────────────────────────────────────┘

设计权衡：
  优先减少 LLM 调用次数，仅在 HyDE 能明显提升召回率的场景触发。
  长问句本身与文档的向量距离已经较近，HyDE 的边际收益低；
  短关键词缺乏上下文，HyDE 可显著扩展语义覆盖面。
"""

import re
import time
from typing import Any

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime
from langgraph.config import get_stream_writer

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


# ---------------------------------------------------------------------------
# 动态 HyDE 触发判断
# ---------------------------------------------------------------------------

# 纯编码/编号模式：设备编号、订单号、纯数字/字母编码
# 示例：EQ-2024-001, 20240315001, SN12345678, A01-B02-C03
_PURE_CODE_PATTERN = re.compile(
    r"^[\d\s\-_/.:]+$"           # 纯数字/符号
    r"|^[A-Za-z]+[\-_]\d+$"      # 字母-数字 编号
    r"|^[\d]+[\-_][A-Za-z\d]+$"  # 数字-字母 编号
    r"|^[A-Z]{2,}\d{4,}$"       # 大写字母前缀 + 数字后缀
    r"|^\d{6,}$"                 # 纯长数字（6位以上）
)

# 完整疑问结构：包含疑问词且长度足够表达完整语义
_QUESTION_MARKERS = ["什么", "如何", "怎么", "为什么", "哪里", "谁", "？", "?"]

# 触发 HyDE 的最大查询长度（短查询收益最大）
_HYDE_MAX_TRIGGER_LEN = 20

# 跳过 HyDE 的最小完整问句长度（超过此长度且有疑问结构 → 语义已足够）
_HYDE_SKIP_LONG_QUESTION_LEN = 20


def _is_pure_code(query: str) -> bool:
    """检测查询是否为纯编码/编号（设备ID、订单号等）。

    纯编码查询适合直接精确匹配，HyDE 生成假设文档会引入噪声。

    Args:
        query: 用户查询文本。

    Returns:
        bool: 是否为纯编码模式。
    """
    stripped = query.strip()
    if not stripped:
        return False
    return bool(_PURE_CODE_PATTERN.match(stripped))


def _has_question_structure(query: str) -> bool:
    """检测查询是否包含完整疑问结构（有疑问标记+足够长度）。

    Args:
        query: 用户查询文本。

    Returns:
        bool: 是否包含疑问结构。
    """
    return any(m in query for m in _QUESTION_MARKERS)


def _should_hyde(query: str) -> bool:
    """判断是否应为该查询触发 HyDE 假设文档生成。

    决策逻辑（按优先级）：
      1. 纯编码/编号 → 跳过（精确匹配更优，HyDE 引入噪声）
      2. 长完整问句（≥20字符 + 疑问结构）→ 跳过（语义已足够丰富）
      3. 短查询（<20字符）→ 触发（语义信息不足，HyDE 桥接收益大）
      4. 中等长度无结构查询 → 触发（需要扩展语义覆盖）

    Args:
        query: 用户查询文本（已改写或原始）。

    Returns:
        bool: True 表示应触发 HyDE 生成。
    """
    if not query or not query.strip():
        return False

    # 规则 1：纯编码/编号 → 跳过
    if _is_pure_code(query):
        return False

    # 规则 2：长完整问句（≥20字符 + 有疑问结构）→ 跳过
    if len(query) >= _HYDE_SKIP_LONG_QUESTION_LEN and _has_question_structure(query):
        return False

    # 规则 3：短查询（<20字符）→ 触发 HyDE
    # 短查询语义信息不足，向量与文档距离远，HyDE 桥接收益最大
    if len(query) < _HYDE_MAX_TRIGGER_LEN:
        return True

    # 规则 4：中等长度查询（≥20字符，无完整疑问结构）→ 触发
    # 偏关键词/短语风格，仍需要 HyDE 扩展语义
    return True


# ---------------------------------------------------------------------------
# HyDE 节点主函数
# ---------------------------------------------------------------------------


async def hyde_node(
    state: RAGState,
    runtime: Runtime[ContextSchema],
) -> dict[str, Any]:
    """生成 HyDE 假设回答，用于桥接查询与文档的向量空间鸿沟。

    设计理由：
      短查询（如"设备故障"）与文档之间的向量距离通常较远，
      直接检索容易遗漏相关文档。
      通过生成一段假设性回答插入检索流程，
      能够显著提升稠密检索对短查询和抽象问题的召回率，
      同时不影响稀疏检索的精确匹配能力。

    动态触发策略：
      仅对短查询/关键词查询触发 HyDE，
      长完整问句和纯编码查询直接跳过，
      大幅减少 LLM 调用次数，平衡效果与成本。

    参数：
      state (RAGState):
        当前 RAG 图状态，包含：
          - "rewritten_query" (str, 优先): 经查询改写节点处理后的查询。
          - "query" (str, 降级): 原始查询，当 rewritten_query 为空时使用。
      runtime (Runtime[ContextSchema]):
        LangGraph 运行时，携带应用上下文配置。

    返回值：
      dict[str, Any]:
        - "hypothesis_answer" (str): LLM 生成的假设性回答文本。
          HyDE 被跳过时返回空字符串。
          LLM 调用失败时也返回空字符串（HyDE 是可选的优化步骤）。

    分支条件与跳过逻辑：
      - query 为空 → 直接返回空假设回答。
      - 纯编码/编号 → 跳过 HyDE（精确匹配更高效）。
      - 长完整问句 → 跳过 HyDE（语义已足够丰富）。
      - 短查询/关键词 → 触发 HyDE（语义桥接收益最大）。
    """
    # ----- 获取查询：优先使用改写后的查询，其次使用原始查询 -----
    query = state.get("rewritten_query") or state.get("query", "")

    try:
        writer = get_stream_writer()
        writer({"type": "query:stage", "stage": "hyde", "status": "running", "message": "正在生成搜索假设...", "timestamp": time.time()})
    except Exception:
        pass

    if not query:
        return {"hypothesis_answer": ""}

    # ----- 动态判断是否触发 HyDE -----
    if not _should_hyde(query):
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
        try:
            writer = get_stream_writer()
            writer({"type": "query:stage", "stage": "hyde", "status": "completed", "message": "假设生成完成", "timestamp": time.time()})
        except Exception:
            pass
        return {"hypothesis_answer": hypothesis}
    except Exception:
        # ----- HyDE 失败时的降级策略：返回空假设回答 -----
        # 设计考量：
        #   HyDE 是可选优化步骤，不是必须步骤。
        #   当 LLM 调用失败时，下游 retrieve 节点会自动降级为普通混合检索
        #   （检测到 hypothesis_answer 为空，使用标准 hybrid_retrieve 而非 hyde_hybrid_retrieve）。
        #   这样可以保证系统的可用性，不会因 HyDE 失败而阻塞整个 RAG 流程。
        return {"hypothesis_answer": ""}
