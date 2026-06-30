"""技能系统 —— 可命名的、可复用的多步骤智能体工作流。

本模块定义了技能系统的核心数据结构和管理逻辑：

数据结构：
- SkillStep: 技能中的单个步骤，包含提示词模板、可用工具列表、最大轮次
- SkillDef:  完整的技能定义，包含名称、描述、关键词、步骤序列、版本号

管理功能：
- register():    将技能定义注册到全局注册表
- match_skill(): 通过关键词匹配找到与任务描述最匹配的技能

设计理念：
- 声明式定义：技能通过数据类声明，无需编写控制流代码
- 关键词匹配：通过关键词子串匹配自动选择合适的技能（首个匹配即返回）
- 步骤模板：提示词中使用 {task} 占位符注入用户的实际任务描述
- 工具约束：每个步骤指定可用工具集，限制该步骤内的工具选择范围

与执行模式的关系：
- 匹配到的技能通过 Chain 模式按步骤顺序依次执行
- 也可以使用 ReAct 模式在每个步骤内进行动态决策
- max_turns 控制每个步骤的最大思考轮次，防止单步执行时间过长
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SkillStep:
    """技能中的单个执行步骤。

    每个步骤定义了该步骤中智能体的行为和约束。

    Attributes:
        prompt: 步骤提示词模板，支持 {task} 占位符（会被替换为用户的实际任务描述）
        tools: 该步骤允许使用的工具名称列表（限制智能体的工具选择范围）
        max_turns: 该步骤的最大思考轮次（默认 3 轮，防止单步执行时间过长）
    """

    prompt: str
    tools: list[str]
    max_turns: int = 3


@dataclass
class SkillDef:
    """完整的技能定义。

    技能是预定义的多步骤工作流，封装了特定领域任务的最佳实践执行流程。

    Attributes:
        name: 技能唯一标识名（用于注册表索引）
        description: 人类可读的技能描述（用于日志和调试）
        keywords: 关键词列表，用于与用户任务描述进行匹配（大小写不敏感子串匹配）
        steps: 有序的 SkillStep 列表（按步骤顺序执行）
        version: 技能版本号（用于追踪技能演进和兼容性）
    """

    name: str
    description: str
    keywords: list[str]
    steps: list[SkillStep] = field(default_factory=list)
    version: str = "1.0"


# ---------------------------------------------------------------------------
# 全局技能注册表 —— 存储所有已注册技能的内存数据库
# ---------------------------------------------------------------------------
SKILL_REGISTRY: dict[str, SkillDef] = {}


def register(skill: SkillDef):
    """将技能定义注册到全局技能注册表。

    注册使用技能名称作为键，同名技能后注册的会覆盖先注册的。

    Args:
        skill: 要注册的 SkillDef 实例
    """
    SKILL_REGISTRY[skill.name] = skill


def match_skill(task: str) -> Optional[SkillDef]:
    """通过关键词匹配找到与任务描述最匹配的技能。

    匹配算法：遍历所有已注册技能的关键词列表，对每个关键词在
    任务描述中进行大小写不敏感的子串匹配。首个匹配成功的技能即返回。

    设计说明：
    - 使用简单的子串匹配（而非语义匹配），因为关键词是精心挑选的
    - 遍历顺序取决于字典迭代顺序（Python 3.7+ 保持插入顺序）
    - 无匹配时返回 None，调用方使用默认模式（通常是 ReAct）

    Args:
        task: 用户的任务描述字符串

    Returns:
        Optional[SkillDef]: 匹配到的技能定义，无匹配时返回 None
    """
    task_lower = task.lower()
    for skill in SKILL_REGISTRY.values():
        for kw in skill.keywords:
            if kw.lower() in task_lower:
                return skill
    return None
