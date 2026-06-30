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

# ---------------------------------------------------------------------------
# 情感关键词表 —— 按优先级排列，先匹配先胜出
# ---------------------------------------------------------------------------

EMOTION_RULES: list[tuple[EmotionType, list[str]]] = [
    ("love", [
        "爱你", "喜欢", "love", "❤", "心", "heart", "亲吻", "kiss",
        "抱抱", "hug", "想你", "miss you", "么么", "mwah", "宝贝",
        "亲爱的", "darling", "sweetie",
    ]),
    ("joy", [
        "哈哈", "笑", "开心", "有趣", "好玩", "haha", "lol", "fun",
        "太棒", "nice", "wonderful", "耶", "yay", "恭喜", "congrats",
        "庆祝", "celebrate", "好极了", "excellent", "棒极了",
    ]),
    ("praise", [
        "厉害", "优秀", "赞", "棒", "good", "well done", "excellent",
        "完美", "perfect", "amazing", "awesome", "感谢", "thanks",
        "thank you", "做得好", "正确", "correct", "真棒", "great job",
        "干得好", "bravo",
    ]),
    ("surprise", [
        "哇", "天哪", "居然", "惊讶", "震惊", "wow", "omg", "surprise",
        "shock", "意外", "没想到", "不可思议", "unbelievable",
        "真的吗", "really", "不会吧",
    ]),
    ("thinking", [
        "思考", "想想", "考虑", "think", "hmm", "嗯", "唔", "可能",
        "也许", "maybe", "perhaps", "不确定", "not sure", "让我",
        "let me", "查", "search", "look", "让我想想", "让我看看",
    ]),
    ("sad", [
        "抱歉", "对不起", "sorry", "遗憾", "可惜", "sad", "伤心",
        "哭", "cry", "难过", "失败", "fail", "不能", "cannot",
        "无法", "unable", "错误", "error", "不好", "bad", " alas",
        "unfortunately", "遗憾的是",
    ]),
    ("angry", [
        "生气", "愤怒", "警告", "危险", "angry", "warning", "danger",
        "不要", "禁止", "stop", "不行", "no", "小心", "careful",
        "严重", "serious", "太过分了", "outrageous",
    ]),
    ("sleepy", [
        "困", "累", "休息", "sleep", "tired", "晚安", "good night",
        "睡觉", "night", "拜拜", "bye", "再见", "下次", "later",
        "好困", "好累",
    ]),
    ("greet", [
        "你好", "欢迎", "hello", "hi", "hey", "welcome", "早上好",
        "下午好", "good morning", "good afternoon", "开始", "start",
        "今天", "today", "嗨", "好久不见",
    ]),
]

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
