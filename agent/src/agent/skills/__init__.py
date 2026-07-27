"""预定义智能体技能 —— 导入时自动注册到技能系统。

本包提供两套技能体系：

1. 传统关键词匹配技能（registry.py）
   - SkillDef + SkillStep 数据类
   - 通过关键词子串匹配选择技能
   - 技能通过代码定义（Python SkillDef 实例）
   - 当前已注册：file_cleanup（文件清理）

2. 标准 SKILL.md 惰性加载技能（loader.py）★ 推荐
   - 兼容 Claude Code / Superpowers 标准 Skill 格式
   - 三层惰性加载：L1 元数据 → L2 正文 → L3 配套资源
   - 从 .agents/skills/ 目录自动发现，无需代码注册
   - 通过 use_skill 工具触发 L2 加载
   - 当前已发现：13 个设计/前端/品牌类技能

技能生命周期（传统）：
1. 本模块导入时自动执行 register() 将技能注册到 SKILL_REGISTRY
2. 用户发出任务时，match_skill() 通过关键词匹配选择合适的技能
3. 匹配到的技能通过 Chain 模式或 ReAct 模式执行其步骤序列

技能生命周期（SKILL.md）：
1. 从网上下载 Skill → 放入 .agents/skills/<name>/SKILL.md
2. Agent 启动时 SkillLoader 自动扫描并提取 L1 元数据
3. L1 元数据注入系统提示词 → 模型判断匹配 → 调用 use_skill 工具
4. use_skill 触发 L2 惰性加载 → 完整指令注入下一轮推理上下文
5. 执行中通过 read_file/run_shell 按需读取 L3 配套资源

添加新技能的方法：
1. 传统方式：在 skills/__init__.py 中定义 SkillDef 实例 + 调用 register()
2. 推荐方式：将 SKILL.md 放入 .agents/skills/<name>/ 目录（零代码）
"""

from src.agent.skills.registry import register, SkillDef, SkillStep
from src.agent.skills.loader import (
    SkillLoader,
    SkillMeta,
    SkillBody,
    get_skill_loader,
    reload_skills,
)

# ---------------------------------------------------------------------------
# 文件清理技能
# ---------------------------------------------------------------------------
# 扫描用户目录中的临时文件（.tmp, .log, .cache）和超过 30 天的旧文件，
# 展示清理清单并请求确认后逐个删除，最后汇总清理结果。
FILE_CLEANUP = SkillDef(
    name="file_cleanup",
    description="扫描并清理指定目录中的临时文件和旧文件",
    keywords=["清理", "临时文件", "删除", "释放空间", "clean", "tmp", "cache"],
    steps=[
        # 步骤 1：扫描发现 —— 列出所有临时文件和旧文件
        SkillStep(
            prompt="扫描目录，找出所有临时文件(.tmp, .log, .cache)和修改时间超过30天的旧文件。"
            "列出文件清单和总大小。用户任务: {task}",
            tools=["list_directory", "search_files", "get_system_info"],
            max_turns=2,
        ),
        # 步骤 2：确认清理 —— 展示清单并逐个删除
        SkillStep(
            prompt="向主人展示要删除的文件清单，说明每个文件和释放的空间，"
            "请求确认后逐个删除。删除前读出文件前100字符作为最后确认。",
            tools=["delete_file", "read_file", "list_directory"],
            max_turns=5,
        ),
        # 步骤 3：结果汇总 —— 报告清理统计
        SkillStep(
            prompt="汇总清理结果：删除了多少个文件，释放了多少磁盘空间。"
            "检查目标目录当前状态。",
            tools=["get_system_info", "list_directory"],
            max_turns=2,
        ),
    ],
)

# 注册文件清理技能到全局技能注册表
register(FILE_CLEANUP)
