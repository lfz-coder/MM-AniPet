"""技能系统 —— 基于标准 SKILL.md 的三层惰性加载。

本模块是 AniPet Skill 系统的唯一入口，所有 Skill 统一通过
SKILL.md 文件定义，零代码注册。

三层惰性加载架构：
  L1 - 元数据（name + description）
       → 会话初始化时加载，注入系统提示词 <available_skills> 区块
       → 每个技能约 100 token，开销极低，给模型提供「技能索引目录」
  L2 - 完整指令（SKILL.md 正文）
       → 模型推理判断任务匹配某技能 → 调用 use_skill 工具 → 惰性加载
       → 完整正文作为 tool_result 注入下一轮推理上下文
  L3 - 配套资源（scripts/、references/、assets/、examples/）
       → 技能执行过程中通过 read_file/run_shell 按需读取
       → 不进常驻上下文

Skill 文件格式（兼容 Claude Code / Superpowers 标准）：
  .agents/skills/<skill-name>/
  ├── SKILL.md                 # 【强制】YAML frontmatter + Markdown 正文
  ├── scripts/                 # ⭕可选：可执行脚本
  ├── references/              # ⭕可选：参考资料
  ├── assets/                  # ⭕可选：模板、静态资源
  └── examples/                # ⭕可选：示例输入输出

添加新 Skill 的方法：
  将 SKILL.md 放入 .agents/skills/<name>/ 目录即可，零代码。
"""

from src.agent.skills.loader import (
    SkillLoader,
    SkillMeta,
    SkillBody,
    get_skill_loader,
    reload_skills,
)

__all__ = [
    "SkillLoader",
    "SkillMeta",
    "SkillBody",
    "get_skill_loader",
    "reload_skills",
]
