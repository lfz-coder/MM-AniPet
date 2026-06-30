"""预定义智能体技能 —— 导入时自动注册到技能系统。

技能（Skill）是预定义的多步骤智能体工作流，为常见任务提供
开箱即用的执行方案。每个技能包含：
- 名称和描述：标识技能的用途
- 关键词列表：用于与用户任务描述进行匹配
- 步骤序列：每个步骤包含提示词模板、可用工具和最大轮次

当前已注册的技能：
- file_cleanup（文件清理）：扫描并清理指定目录中的临时文件和旧文件

技能生命周期：
1. 本模块导入时自动执行 register() 将技能注册到 SKILL_REGISTRY
2. 用户发出任务时，match_skill() 通过关键词匹配选择合适的技能
3. 匹配到的技能通过 Chain 模式或 ReAct 模式执行其步骤序列

添加新技能的方法：
1. 在 skills/__init__.py 中定义 SkillDef 实例
2. 调用 register() 注册
3. 无需修改其他模块
"""

from src.agent.skills.registry import register, SkillDef, SkillStep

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
