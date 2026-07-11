"""情感解析中间件（EmotionMiddleware）。

在 Agent 回复用户后自动分析回复内容的情感倾向，设置 state["emotion"] 字段。
前端读取该字段后选择匹配的宠物贴纸表情包。

钩子位置：
    after_model: 分析最新 AI 回复 → 设置 emotion 字段

情感类型（typing.Literal 约束）：
    joy       — 开心/大笑     love      — 爱心/喜欢
    praise    — 点赞/夸奖     surprise  — 惊讶
    thinking  — 思考/疑惑     sad       — 伤心/道歉
    angry     — 生气/警告     sleepy    — 困/懒
    greet     — 打招呼/welcome

设计原则：
    - 只在有新 AI 回复且不是纯工具调用时解析
    - 用轻量关键词匹配（零延迟），不做额外 LLM 调用
    - 无法判断时留空，前端 fallback 到前端关键词分析
"""

from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema
from src.agent.state import AniPetState
from src.agent.state.agent import EmotionType

# 情感关键词表 —— 从独立的数据文件中导入（数据与逻辑分离）
# 如需自定义，编辑 middleware/emotion_rules.py 即可
from src.agent.middleware.emotion_rules import EMOTION_RULES

# ---------------------------------------------------------------------------
# EmotionMiddleware
# ---------------------------------------------------------------------------


class EmotionMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """情感解析中间件 —— 分析 AI 回复 → 设置 emotion 字段。

    after_model: 拿到 LLM 最新回复，关键词匹配 → 写入 state["emotion"]。
    前端在 SSE end 事件中读 msg.emotion 或 state.emotion 来选贴纸。

    使用方式：
        from src.agent.middleware.emotion import EmotionMiddleware
        agent = create_agent(..., middleware=[..., EmotionMiddleware()])
    """

    state_schema = AniPetState

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 回复后：分析最新 AI 消息的情感，设置 emotion 字段。

        只在 Agent 直接回复用户时设置（跳过纯工具调用轮次）。
        如果该轮次已经设置了 emotion（例如前端传入），则不覆盖。

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: LangGraph 运行时上下文

        Returns:
            dict | None: 包含 emotion 字段的状态更新
        """
        # 已有 emotion → 不覆盖（可能是前端或上游设置的）
        if state.get("emotion"):
            return None

        messages = state.get("messages", [])
        if not messages:
            return None

        # 找最后一条 AI 消息
        last_ai = None
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                last_ai = msg
                break

        if last_ai is None:
            return None

        # 只处理有文本内容的回复（跳过纯工具调用）
        content = _get_text(last_ai)
        if not content or len(content) < 3:
            return None

        # 关键词匹配
        emotion = _analyze_emotion(content)
        if emotion is None:
            return None

        # Emit rich custom event for frontend trace panel
        try:
            get_stream_writer()({
                "type": "step",
                "phase": "emotion",
                "emotion": emotion,
            })
        except Exception:
            pass

        return {"emotion": emotion}


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------


def _get_text(msg: AIMessage) -> str:
    """安全提取消息文本。"""
    if hasattr(msg, "content"):
        content = msg.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return " ".join(
                block.get("text", "") if isinstance(block, dict) else str(block)
                for block in content
            )
    return str(msg)


def _analyze_emotion(text: str) -> EmotionType | None:
    """分析文本情感倾向，返回匹配的 EmotionType。

    按 EMOTION_RULES 顺序匹配，先匹配先胜出。
    关键词不区分大小写。

    Args:
        text: 待分析的文本

    Returns:
        EmotionType | None: 匹配的情感类型，无匹配时返回 None
    """
    lower = text.lower()

    for emotion, keywords in EMOTION_RULES:
        for kw in keywords:
            if kw.lower() in lower:
                return emotion

    return None
