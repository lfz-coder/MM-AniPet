"""工具定义注册中心 —— 工具元数据的单一事实来源（Single Source of Truth）。

本模块是四层工具可靠性架构的**第一层：结构化定义层**的核心。
为每个工具集中定义以下元数据：

字段说明：
    name: 工具唯一标识名（与 @tool 对象的 .name 保持一致）
    category: 工具分类 —— files / shell / desktop / system / web / rag / subgraph
    risk: 风险等级 —— auto（自动执行）/ confirm（需确认）/ blocked（禁止）
    description: 工具功能描述（写给 LLM 的说明书，像 prompt 一样优化）
    usage_scenario: 使用场景说明（什么场景用这个工具，什么场景用那个）
    guardrail: 边界条件（什么时候不该用，参数约束，副作用警告）

设计理念：
    - 分离"定义"和"实现"：定义写在这里，实现在各 tools/*.py 中
    - 驱动下游：definitions → schemas 生成 → RAG 检索索引 → 安全策略
    - 新增工具的入口：先在 TOOL_DEFINITIONS 注册，再写 @tool 实现
"""

from typing import TypedDict


class ToolDefinition(TypedDict, total=False):
    """单个工具的完整元数据定义。

    total=False 表示所有字段均为可选，实际注册时应尽量填写全部字段。
    """
    name: str
    category: str
    risk: str
    description: str
    usage_scenario: str
    guardrail: str


# ==========================================================================
# 工具定义全集 —— 单一事实来源
# ==========================================================================
# 所有 25 个工具（19 原子 + 5 子图）的完整定义。
# 新增工具时，先在这里添加定义，再在各 tools/*.py 中实现 @tool 函数。

TOOL_DEFINITIONS: list[ToolDefinition] = [
    # ======================================================================
    # 知识库检索类（rag）
    # ======================================================================
    {
        "name": "search_knowledge_base",
        "category": "rag",
        "risk": "auto",
        "description": (
            "搜索本地知识库，返回带来源标注的相关文档内容。"
            "用于查询用户之前导入的文档（PDF/Word/Markdown/TXT 等）。"
            "执行混合检索（稠密语义 + 稀疏关键词）→ Cross-Encoder 重排序 → 上下文压缩，"
            "但不调用 LLM 生成回答。返回带 [来源 N: 文件名] 标注的压缩上下文。"
        ),
        "usage_scenario": (
            "适用：需要从已导入文档中查找信息来辅助完成任务，如「查文档里的销售数据然后生成报表」。"
            "不适用：需要 LLM 理解文档后生成完整答案 → 请用 query_knowledge_base（完整 RAG 流水线）。"
        ),
        "guardrail": (
            "query 参数应尽可能具体（如「2025年销售数据」而非「数据」），否则检索效果差。"
            "知识库为空时返回友好提示，不会报错。"
        ),
    },
    # ======================================================================
    # 文件操作类（files）
    # ======================================================================
    {
        "name": "read_file",
        "category": "files",
        "risk": "auto",
        "description": (
            "读取文件的完整文本内容（UTF-8 编码）。"
            "自动展开 ~ 用户目录简写，解析为绝对路径。"
            "限制：最大读取 50MB，超过会报错。"
        ),
        "usage_scenario": (
            "适用：查看文件内容、读取配置文件、检查日志。"
            "不适用：读取目录（请用 list_directory）、搜索文件（请用 search_files）。"
        ),
        "guardrail": (
            "只读操作，无副作用，安全等级 auto。"
            "路径受 SafetyGuard 黑名单保护（系统目录、.ssh 等敏感路径被阻止）。"
            "文件超过 50MB 会返回错误，不要尝试读取大文件。"
        ),
    },
    {
        "name": "write_file",
        "category": "files",
        "risk": "confirm",
        "description": (
            "**创建新文件或覆盖写入已有文件**（UTF-8 编码）。"
            "核心能力：新建文件 + 覆盖写入，两者都支持！"
            "自动创建目标路径的父目录（mkdir -p 行为）。"
            "文件不存在时自动新建，文件已存在时内容被完全替换。"
            "**不要因为文件还没创建就去用 run_shell！本工具就是用来创建和写入文件的。**"
        ),
        "usage_scenario": (
            "适用：创建新文件、保存生成的内容、写入配置文件、覆盖更新已有文件。"
            "典型用法：write_file(path='~/Desktop/note.txt', content='...') —— 文件不存在就新建，存在就更新。"
            "不适用：追加内容到文件末尾（无此功能，需先 read_file 拼接再 write_file）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "路径受 SafetyGuard 黑名单保护。"
            "会覆盖已有文件，不会备份原内容。向重要文件写入前建议先 read_file 确认内容。"
            "目标路径如果是已存在的目录会报错（不能把内容写入目录）。"
        ),
    },
    {
        "name": "create_directory",
        "category": "files",
        "risk": "confirm",
        "description": (
            "创建目录（含所有必需的父目录），行为等价于 `mkdir -p`。"
            "目录已存在时不报错，父目录不存在时自动逐级创建。"
        ),
        "usage_scenario": (
            "适用：新建文件夹整理文件、为 write_file 准备目录结构、创建项目目录。"
            "典型用法：create_directory(path='~/Desktop/新项目/src') —— 自动创建 新项目 和 src 两级目录。"
            "不适用：创建文件（请用 write_file），查看目录（请用 list_directory）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "路径受 SafetyGuard 黑名单保护。"
            "路径已存在且是目录时不会报错，直接返回成功。"
            "路径已存在且是文件时会报错。"
        ),
    },
    {
        "name": "list_directory",
        "category": "files",
        "risk": "auto",
        "description": (
            "列出目录中的文件和子目录。"
            "支持非递归（仅直接子项）和递归（所有子目录内容）两种模式。"
            "结果按字母排序。"
        ),
        "usage_scenario": (
            "适用：查看目录结构、浏览文件夹内容、检查文件是否存在。"
            "不适用：按文件名模式搜索（请用 search_files）、按内容关键词搜索（请用 search_files 的 content 参数）。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "递归模式下可能产生大量输出，建议先用非递归模式了解目录结构。"
        ),
    },
    {
        "name": "search_files",
        "category": "files",
        "risk": "auto",
        "description": (
            "按 glob 文件名模式或文件内容关键词搜索文件。"
            "支持两种搜索模式：pattern（glob 模式，如 *.py、**/*.md）和 content（内容关键词，大小写不敏感）。"
            "可同时使用两种模式（交集过滤）。"
        ),
        "usage_scenario": (
            "适用：查找特定类型的文件、搜索包含某个关键词的文件。"
            "高效用法：目录范围尽量精确，避免在根目录或大范围目录下搜索。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "content 模式会读取每个文件的内容进行关键词匹配，大量文件时可能较慢。"
            "优先用 pattern 缩小范围，再用 content 过滤。"
        ),
    },
    {
        "name": "move_file",
        "category": "files",
        "risk": "confirm",
        "description": (
            "移动或重命名文件。自动创建目标路径的父目录。"
            "相当于剪切+粘贴操作。重命名时 source 和 destination 在同一目录即可。"
        ),
        "usage_scenario": (
            "适用：整理文件、重命名文件、移动文件到其他目录。"
            "不适用：复制文件（不支持，可用 read_file + write_file 组合实现）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "会覆盖目标位置的同名文件（不警告）。"
            "源文件必须是文件（不能是目录），源文件不存在会报错。"
        ),
    },
    {
        "name": "delete_file",
        "category": "files",
        "risk": "confirm",
        "description": (
            "永久删除文件（不会进入回收站，不可逆）。"
            "只支持删除文件，不支持删除目录。"
        ),
        "usage_scenario": (
            "适用：清理临时文件、删除不需要的文件。"
            "不适用：删除目录（不支持，需用 run_shell 的 rmdir 或 rm -rf）。"
            "警告：此操作不可逆，务必在执行前向用户说明将要删除的文件。"
        ),
        "guardrail": (
            "高风险写操作，风险等级 confirm，需用户确认。"
            "永久删除，不进入回收站。"
            "路径受 SafetyGuard 黑名单保护。"
            "删除前应向用户明确列出将要删除的文件。"
            "如果是目录会报错（防止误删整个文件夹）。"
        ),
    },
    # ======================================================================
    # Shell 命令执行类（shell）
    # ======================================================================
    {
        "name": "run_shell",
        "category": "shell",
        "risk": "confirm",
        "description": (
            "在子进程中执行 Shell 命令。30 秒超时，输出包含 stdout 和 stderr。"
            "默认工作目录为用户主目录 ~。"
            "异步执行，不阻塞桌面动画。"
        ),
        "usage_scenario": (
            "适用：需要命令行工具才能完成的操作（如安装软件包、运行脚本、使用 git）。"
            "不适用：文件读写 → 优先用 read_file/write_file（更安全，有路径保护）；"
            "创建目录 → 优先用 create_directory；仅查看目录 → 优先用 list_directory。"
            "原则：能用专用工具就不要用 Shell，专用工具有更好的路径展开和安全保护。"
        ),
        "guardrail": (
            "高风险操作，风险等级 confirm，需用户确认。"
            "受 SafetyGuard 危险命令模式保护（如 rm -rf /、shutdown 等被拦截）。"
            "30 秒超时后强制终止，不适合长时间运行的任务。"
            "执行前应向用户说明命令内容和预期效果。"
        ),
    },
    # ======================================================================
    # 桌面自动化类（desktop）
    # ======================================================================
    {
        "name": "screenshot",
        "category": "desktop",
        "risk": "auto",
        "description": (
            "截取屏幕截图，返回 Base64 编码的 PNG 字符串。"
            "支持全屏截图（full）和活动窗口截图（active_window）两种模式。"
        ),
        "usage_scenario": (
            "适用：需要查看当前屏幕状态来辅助决策（如「看看桌面上有什么」）。"
            "不适用：需要持续监控屏幕变化（每次调用只截一张图）。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "返回的 Base64 字符串较大（全屏约 1-3MB Base64），可能占用较多 Token。"
            "建议仅在确实需要查看屏幕时使用。"
        ),
    },
    {
        "name": "keyboard_type",
        "category": "desktop",
        "risk": "confirm",
        "description": (
            "模拟键盘输入文字。逐字符输入，间隔 20ms 模拟人类打字速度。"
            "PyAutoGUI FAILSAFE 已启用（鼠标移到屏幕左上角可紧急中断）。"
        ),
        "usage_scenario": (
            "适用：需要在特定输入框中输入文字（如填写表单、在编辑器中输入代码）。"
            "不适用：需要特殊按键组合（如 Ctrl+C，请用 run_shell 或其他方式）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "输入前应确保焦点在目标窗口，否则文字可能输入到错误位置。"
            "不支持中文输入法兼容性（PyAutoGUI 限制），中文内容可能无法正确输入。"
        ),
    },
    {
        "name": "mouse_click",
        "category": "desktop",
        "risk": "confirm",
        "description": (
            "在指定屏幕坐标模拟鼠标点击。支持左键、右键、中键。"
        ),
        "usage_scenario": (
            "适用：需要点击 UI 元素（如按钮、菜单）。"
            "不适用：拖拽操作（不支持）。"
            "建议配合 screenshot 使用：先截图查看屏幕，确定坐标后再点击。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "坐标依赖屏幕分辨率，不同机器坐标不同。"
            "盲目点击可能触发意外操作，建议配合 screenshot 确认位置。"
        ),
    },
    # ======================================================================
    # 系统操作类（system）
    # ======================================================================
    {
        "name": "get_system_info",
        "category": "system",
        "risk": "auto",
        "description": (
            "获取系统运行状态信息，支持按类型筛选：CPU 使用率、内存使用率、磁盘分区信息、进程数。"
        ),
        "usage_scenario": (
            "适用：用户询问系统状态（如「电脑卡不卡」、「还剩多少空间」）。"
            "不适用：需要详细的进程列表（仅返回进程总数，不返回进程详情）。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "CPU 使用率采样间隔 0.5 秒，结果可能略有偏差。"
        ),
    },
    {
        "name": "read_clipboard",
        "category": "system",
        "risk": "auto",
        "description": (
            "读取系统剪贴板中的文本内容。剪贴板为空或非文本内容时返回空字符串。"
        ),
        "usage_scenario": (
            "适用：需要读取用户复制的内容进行处理（如「帮我翻译剪贴板里的内容」）。"
            "不适用：读取文件（请用 read_file）、读取图片剪贴板（仅支持文本）。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "仅支持文本内容，图片/文件剪贴板内容无法读取。"
            "剪贴板可能包含敏感信息（如密码），处理时需注意隐私。"
        ),
    },
    {
        "name": "write_clipboard",
        "category": "system",
        "risk": "confirm",
        "description": (
            "将文本写入系统剪贴板。操作完成后用户可用 Ctrl+V 粘贴。"
        ),
        "usage_scenario": (
            "适用：生成内容后方便用户粘贴使用（如生成的代码、翻译结果）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "会覆盖剪贴板中的原有内容（不可恢复）。"
        ),
    },
    {
        "name": "open_application",
        "category": "system",
        "risk": "confirm",
        "description": (
            "启动应用程序（非阻塞，不等待其结束）。支持应用名或可执行文件路径。"
        ),
        "usage_scenario": (
            "适用：用户要求打开某个软件（如「打开记事本」、「打开浏览器」）。"
            "不适用：需要等待应用完成后再继续操作（非阻塞，无法检测应用是否已关闭）。"
        ),
        "guardrail": (
            "写操作，风险等级 confirm，需用户确认。"
            "应用名需要在系统 PATH 中或提供完整路径。"
        ),
    },
    {
        "name": "find_window",
        "category": "system",
        "risk": "auto",
        "description": (
            "按窗口标题子串搜索匹配的窗口，返回匹配窗口的标题列表（最多 10 个）。"
        ),
        "usage_scenario": (
            "适用：需要确认某个应用是否已打开、查找特定窗口。"
            "不适用：需要操作窗口内容（仅查找标题，不能读写窗口内容）。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。"
            "标题匹配是子串匹配，可能返回不相关的窗口。"
        ),
    },
    # ======================================================================
    # 网络操作类（web）
    # ======================================================================
    {
        "name": "web_search",
        "category": "web",
        "risk": "confirm",
        "description": (
            "通过 DuckDuckGo 匿名搜索网页，返回前 5 条结果。"
            "每条结果包含：序号、标题、URL、正文摘要（200 字符）。无需 API 密钥。"
        ),
        "usage_scenario": (
            "适用：需要最新信息（知识库没有的）、验证事实、查找技术文档和教程。"
            "不适用：需要获取网页详细内容（请配合 web_fetch 使用）。"
            "注意：和 search_knowledge_base 的区别——knowledge_base 搜本地文档，web_search 搜互联网。"
        ),
        "guardrail": (
            "联网操作，风险等级 confirm，需用户确认（涉及隐私和外传数据）。"
            "使用 DuckDuckGo 匿名搜索，不追踪用户。"
            "搜索结果是公开网页信息，可能不准确或过时。"
        ),
    },
    {
        "name": "web_fetch",
        "category": "web",
        "risk": "confirm",
        "description": (
            "抓取指定 URL 的网页内容，提取纯文本（去除 HTML 标签、script、style）。"
            "结果最多 5000 字符。15 秒超时。"
        ),
        "usage_scenario": (
            "适用：需要阅读网页详细内容（如「帮我看看这篇文章说了什么」）。"
            "不适用：需要登录的网页、JavaScript 渲染的 SPA 页面（无法执行 JS）。"
            "建议：先用 web_search 找到目标 URL，再用 web_fetch 获取详细内容。"
        ),
        "guardrail": (
            "联网操作，风险等级 confirm，需用户确认。"
            "15 秒超时，大网页可能无法完整抓取。"
            "无法处理需要登录/Cookie 的页面。"
            "结果已截断至 5000 字符，长文章可能不完整。"
        ),
    },
    # ======================================================================
    # 子图包装工具（subgraph）
    # ======================================================================
    {
        "name": "query_knowledge_base",
        "category": "subgraph",
        "risk": "auto",
        "description": (
            "使用完整 RAG 流水线查询本地知识库并生成带引用的回答。"
            "流水线：查询重写 → HyDE 假设文档 → 混合检索 → 重排序 → 压缩 → LLM 生成回答。"
            "返回带引用来源的完整回答。"
        ),
        "usage_scenario": (
            "适用：用户问「文档里说了什么」、「根据之前导入的资料回答XX」——需要 LLM 理解文档后生成答案。"
            "与 search_knowledge_base 的区别：本工具是「完整流水线 + LLM 回答」，"
            "search_knowledge_base 是「仅检索 + 返回原文」。"
            "当任务中需要从文档中获取信息并生成回答时，优先用本工具。"
        ),
        "guardrail": (
            "query 越具体效果越好。"
            "知识库为空时返回友好提示。"
            "内部包含 LLM 调用，耗时比 search_knowledge_base 长。"
        ),
    },
    {
        "name": "ingest_documents",
        "category": "subgraph",
        "risk": "confirm",
        "description": (
            "将文档摄入本地知识库。支持 PDF/Word/Markdown/TXT/图片等本地文件和远程 URL。"
            "流水线（8 阶段）：解析 → 预处理去噪 → 语义分块 → 语义重叠 → 元数据增强 → 后置校验 → 向量嵌入 → Redis + PostgreSQL 双写存储。"
            "返回摄入统计信息（文件数、语义块数、token 数）。"
        ),
        "usage_scenario": (
            "适用：用户说「帮我把这个 PDF 导入知识库」、「把桌面的文档加入知识库」。"
            "与 search_knowledge_base / query_knowledge_base 的关系：必须先摄入文档，后续才能检索。"
            "不适用：需要查询已导入的文档（请用 query_knowledge_base 或 search_knowledge_base）。"
        ),
        "guardrail": (
            "摄入是写操作（写入 Redis + PostgreSQL），风险等级 confirm，需用户确认。"
            "支持批量导入，单个路径失败不影响其他路径。"
            "通过文件哈希去重，重复摄入同一文档不会产生冗余数据。"
        ),
    },
    {
        "name": "execute_orchestrated_task",
        "category": "subgraph",
        "risk": "confirm",
        "description": (
            "执行复杂的多步骤任务：自动规划 → 拆解子任务（最多 5 个）→ 依次执行 → 综合汇总结果。"
        ),
        "usage_scenario": (
            "适用：需要多步骤协调的复杂操作，任务之间有依赖关系（如「搭建开发环境」、「清理系统垃圾并生成报告」）。"
            "不适用：单一操作（直接调用原子工具更高效）。"
        ),
        "guardrail": (
            "子任务拆解由 LLM 完成，拆解质量取决于任务描述的清晰度。"
            "执行时间较长（包含多轮 LLM 调用和工具执行）。"
        ),
    },
    {
        "name": "execute_supervised_task",
        "category": "subgraph",
        "risk": "confirm",
        "description": (
            "执行跨领域复合任务：自动分析任务 → 分配给合适的专家角色（coder/analyst/tester/ops）→ 综合结果。"
        ),
        "usage_scenario": (
            "适用：跨领域任务（既要写代码又要分析数据）、需要不同视角的综合项目。"
            "不适用：单一领域任务（用 execute_orchestrated_task 或原子工具更高效）。"
        ),
        "guardrail": (
            "专家角色的能力受限于其系统提示词定义。"
            "当前支持 4 个专家：coder（编程）、analyst（分析）、tester（测试）、ops（运维）。"
        ),
    },
    {
        "name": "execute_reflective_task",
        "category": "subgraph",
        "risk": "confirm",
        "description": (
            "执行需要质量审查的任务：执行 → 自我审查（正确性/安全性/完整性/风格四维度）→ 必要时修正。"
            "最多反思 2 次，防止无限修正循环。"
        ),
        "usage_scenario": (
            "适用：代码编写和修复、文档撰写、配置生成——任何对输出质量有较高要求的任务。"
            "不适用：简单的只读查询（如「现在几点」），审查开销 > 收益。"
        ),
        "guardrail": (
            "反思由 LLM 自我审查完成，可能遗漏深层逻辑问题。"
            "最多 2 次迭代，超过后强制返回当前结果（不保证 100% 正确）。"
        ),
    },
    {
        "name": "reload_mcp_tools",
        "category": "system",
        "risk": "confirm",
        "description": "重新加载MCP服务器配置，使修改后的 mcp_servers.json 生效。断开旧连接，读取新配置，连接新MCP Server并发现工具。",
        "usage_scenario": "用户修改了 mcp_servers.json 配置后需要使新配置生效；添加了新的MCP服务器需要加载其工具",
        "guardrail": "调用后MCP工具集更新，但不会中断当前对话。仅适用MCP Server配置变更场景，不应用作其他用途。",
        "example": "reload_mcp_tools()",
        "keywords": ["MCP", "重载", "重新加载", "工具更新", "配置刷新"],
    },
    # ======================================================================
    # Skill 系统（skills）
    # ======================================================================
    {
        "name": "use_skill",
        "category": "system",
        "risk": "auto",
        "description": (
            "加载指定技能的完整指令文本与配套资源清单（L2 惰性加载触发器）。"
            "模型在系统提示中看到的是技能的简短描述（L1 元数据），"
            "判断任务匹配某技能后，必须调用此工具加载完整指令，再按指令执行。"
        ),
        "usage_scenario": (
            "适用：模型判断当前任务匹配某可用技能时，先调用此工具加载技能完整指令。"
            "不适用：任务不涉及任何已注册技能时无需调用。"
        ),
        "guardrail": (
            "只读操作，安全等级 auto。仅加载文本指令，不执行任何副作用操作。"
            "同一个技能在会话中只需加载一次（会被缓存）。"
        ),
    },
]


# ==========================================================================
# 便捷查询函数
# ==========================================================================

def get_definition_by_name(name: str) -> ToolDefinition | None:
    """按工具名查找完整定义。

    Args:
        name: 工具名称（如 "read_file"）

    Returns:
        ToolDefinition | None: 工具元数据字典，未找到时返回 None
    """
    for d in TOOL_DEFINITIONS:
        if d.get("name") == name:
            return d
    return None


def get_definitions_by_category(category: str) -> list[ToolDefinition]:
    """按分类筛选工具定义。

    Args:
        category: 工具分类（files/shell/desktop/system/web/rag/subgraph）

    Returns:
        list[ToolDefinition]: 匹配分类的工具定义列表
    """
    return [d for d in TOOL_DEFINITIONS if d.get("category") == category]


def get_tool_risk_map() -> dict[str, str]:
    """从 TOOL_DEFINITIONS 生成工具名 → 风险等级的映射。

    替代 safety.py 中硬编码的 TOOL_RISK 表，确保风险等级的唯一真相源
    是 TOOL_DEFINITIONS。新增工具只需在 TOOL_DEFINITIONS 中注册，
    风险等级自动同步到所有下游消费者。

    Returns:
        dict[str, str]: 工具名 → 风险等级（"auto" / "confirm" / "blocked"）
    """
    return {d["name"]: d["risk"] for d in TOOL_DEFINITIONS if "name" in d and "risk" in d}


def get_tool_descriptions_for_embedding() -> list[dict[str, str]]:
    """生成用于向量检索的工具文本表示。

    为每个工具生成一段综合描述文本（name + description + usage_scenario + guardrail + category），
    用于 BGE-M3 向量化后在 ToolRetrievalMiddleware 中进行语义检索。

    Returns:
        list[dict]: 包含 name 和 text 的列表，text 是向量化所用的综合文本
    """
    results: list[dict[str, str]] = []
    for d in TOOL_DEFINITIONS:
        text_parts = [
            f"工具名: {d.get('name', '')}",
            f"分类: {d.get('category', '')}",
            f"功能: {d.get('description', '')}",
            f"使用场景: {d.get('usage_scenario', '')}",
            f"边界条件: {d.get('guardrail', '')}",
        ]
        results.append({
            "name": d.get("name", ""),
            "text": "\n".join(text_parts),
        })

    # MCP 动态工具描述（从 MCP adapter 缓存读取，不可用时返回空列表）
    try:
        from src.agent.mcp.adapter import get_mcp_tools
        for t in get_mcp_tools():
            desc = t.description or f"MCP 外部工具: {t.name}"
            results.append({
                "name": t.name,
                "text": f"工具名: {t.name}\n分类: mcp\n功能: {desc}",
            })
    except Exception:
        pass  # MCP 是可选增强，不可用时不影响原生工具索引

    return results
