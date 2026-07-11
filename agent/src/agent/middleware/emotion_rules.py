"""情感关键词规则表 —— 数据与逻辑分离。

本文件只包含情感关键词的定义数据，供 EmotionMiddleware 导入使用。
如需自定义情感词典，编辑此文件或设置环境变量 ANIPET_EMOTION_RULES_PATH
指向自定义规则文件。

规则格式：
    EMOTION_RULES: list[tuple[EmotionType, list[str]]]
    按优先级从高到低排列，先匹配先胜出。
    关键词不区分大小写。
"""

from src.agent.state.agent import EmotionType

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
