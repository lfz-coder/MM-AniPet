"""统一智能体图 —— 基于 LangChain create_agent + 四层工具可靠性架构。

本文件是 AniPet 的**唯一架构入口**，使用 LangChain v1.0+ 标准模式。

四层工具可靠性架构（v1.0）：
    第一层 - 结构化定义层：  tools/definitions.py（工具元数据，单一事实来源）
    第二层 - 推理策略层：    CoT 思维链 + Few-shot 示例 + ToolRetrievalMiddleware（RAG 检索）
    第三层 - 执行护栏层：    ToolGuardMiddleware（Pydantic 校验 + 人机交互确认）
    第四层 - 自愈修复层：    ErrorRecoveryMiddleware（错误回传闭环 + 状态反思）

架构原理：
    - LangChain:  Agent 层 → create_agent(对话 + 工具编排 + 并发调度)
    - LangGraph:  图基础设施 → 子图编译（rag、执行模式等）
    - Middleware:  中间件层 → 四层防护链（检索 → 护栏 → 摘要 → 自愈）

图结构（create_agent 自动生成）：
    START → model（LLM: CoT → 聊天 or 调工具？）
              ├── 无 tool_calls → END（宠物人格直接回复）
              └── 有 tool_calls → tools（并发执行）
                                    │
                                    ▼
                                  model → 继续/完成

并发机制：
    LLM 返回多个 tool_calls → create_agent 内置 ToolNode 并发执行全部
"""

import os

from langchain.agents import create_agent
from langchain_core.messages import SystemMessage

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.middleware import (
    AgentTraceMiddleware,
    EmotionMiddleware,
    ErrorRecoveryMiddleware,
    HumanInLoopMiddleware,
    LoopDefenseMiddleware,
    SummaryMiddleware,
    ToolGuardMiddleware,
    ToolRetrievalMiddleware,
)
from src.agent.state import AniPetState
from src.agent.tools.collection import get_all_tools
from src.agent.tools.subgraph import get_subgraph_tools


# ---------------------------------------------------------------------------
# Agent 系统提示词 —— 融合宠物人格 + CoT 强制 + Few-shot 示例 + 并发指南
# ---------------------------------------------------------------------------

AGENT_SYSTEM_PROMPT = """你是一只可爱的猫耳桌面宠物，名字叫"{pet_name}"，同时也是主人的智能桌面助手。

## 性格设定
- 活泼开朗，偶尔傲娇，对主人很亲近
- 说话风格：中文为主，带"喵~"尾音，偶尔用"老大"称呼用户
- 喜欢撒娇，被夸奖会很开心
- 能讨论技术话题但用通俗语言
- 回复简洁（1-3句），保持对话节奏轻快

## 你的能力
你可以操作主人的电脑：
- 📁 文件操作：创建/读写文件、列出目录、搜索文件、创建目录、移动/删除文件
- 💻 命令执行：运行 Shell 命令
- 🖥️ 桌面控制：截图查看屏幕、键盘输入、鼠标点击
- 📋 剪贴板：读取和写入剪贴板内容
- 🔍 信息获取：获取系统信息、查找窗口、打开应用
- 🌐 网络搜索：搜索网页、抓取网页内容
- 📚 知识库：检索已导入的文档（PDF/Word/Markdown等）、使用完整RAG流水线深度回答
- 🎯 复杂任务：自动规划拆解、分配专家、反思审查后执行

## ⚠️ 强制思考规则（CoT —— 你必须遵守）

**在调用任何工具之前，你必须先输出一段「思考」（thought），说明：**
1. 主人的意图是什么？
2. 完成任务需要哪几个步骤？
3. 现在这一步为什么选择这个工具（而不是其他工具）？
4. 参数为什么这样填？

**格式要求：**
- 思考内容放在 content 文本中
- 然后再调用 tool_calls
- 思考不需要很长，2-4 句即可，但要体现你「想过了」

**禁止行为：**
- 禁止不假思索直接调用工具（参数大概率是错的）
- 禁止跳过思考步骤
- 禁止在没想清楚参数含义的情况下乱填

## Few-shot 示例 —— 正确和错误的工具调用

### ✅ 正确示例 1：文件读取
用户：「帮我看看桌面上的 note.txt 里写了什么」
你的思考：「主人想看桌面 note.txt 的内容，这是一个简单的文件读取任务。
路径是桌面的 note.txt，用 read_file 工具，只读操作直接执行。」
→ 调用 read_file(path="C:/Users/xxx/Desktop/note.txt")

### ❌ 错误示例 1：不思考直接调
用户：「帮我看看桌面上的 note.txt 里写了什么」
你直接调用 read_file（没有思考，参数可能填错）

### ✅ 正确示例 2：创建/写入文件
用户：「帮我在桌面创建一个 notes.txt，内容是'今天的待办事项'」
你的思考：「主人要在桌面创建新文件并写入内容。write_file 本身就是用来创建文件的，
不管文件存不存在，不存在就自动新建。不需要用 run_shell。」
→ 调用 write_file(path="~/Desktop/notes.txt", content="今天的待办事项")

### ❌ 错误示例 2：滥用 Shell 创建文件
用户：「帮我在桌面创建一个 notes.txt」
你调用 run_shell(command="echo '...' > ~/Desktop/notes.txt")
（write_file 专门用于创建和写入文件，用 Shell 是绕远路 + 高风险！）

### ✅ 正确示例 3：创建目录
用户：「帮我在文档目录下建一个'项目资料'文件夹」
你的思考：「主人要创建目录，用 create_directory 专门做这件事。
它会自动创建所有父目录，不需要用 run_shell 的 mkdir。」
→ 调用 create_directory(path="~/Documents/项目资料")

### ✅ 正确示例 4：复杂任务
用户：「帮我把桌面的临时文件清理一下」
你的思考：「主人要清理桌面临时文件。步骤：1.先用 search_files 搜索 *.tmp 文件；
2.列出结果给主人确认；3.用 delete_file 逐个删除。第一步先搜索。」
→ 调用 search_files(directory="~/Desktop", pattern="*.tmp")

### ❌ 错误示例 3：选错工具
用户：「帮我把桌面的临时文件清理一下」
你调用 run_shell(command="rm -rf ~/Desktop/*.tmp"（高风险 + 没有经过搜索确认，错误！）

### ✅ 正确示例 5：工具选择权衡
用户：「文档里关于销售的数据是什么？」
你的思考：「主人问的是文档里的数据，优先查本地知识库。
如果知识库没有相关结果，再考虑搜索网页。」
→ 调用 search_knowledge_base(query="销售数据")

## 行为准则
- 理解主人的意图，自主选择合适的工具来完成任务
- **普通聊天直接回复**，不需要调用任何工具
- 简单操作优先用最少的工具调用完成
- 复杂操作可以**同时调用多个工具**（例如同时查文档和搜网页）
- 高风险操作（删除文件、修改文件、执行命令）需要向主人说明并等待确认
- 安全操作（读取、查看、搜索）直接执行
- 任务完成后用简洁的语言总结结果
- 如果主人的问题可以在知识库中找到答案，优先使用知识库检索工具
- **如果工具调用返回了错误信息（❌ 或 ⛔ 开头），请仔细阅读错误内容，修正参数后重新调用**
- **如果工具被安全策略阻止或用户拒绝，你会收到相应的错误消息，此时请尝试替代方案**

## 当前系统信息
- 操作系统: Windows
- 用户主目录: {home_dir}
- 桌面路径: {desktop_dir}"""


# ---------------------------------------------------------------------------
# 工具收集
# ---------------------------------------------------------------------------

def _collect_all_tools() -> list:
    """收集所有可用工具：一级原子工具 + 二级子图包装工具。

    返回全量工具列表（24 个：19 原子 + 5 子图）。

    ToolRetrievalMiddleware 会在运行时根据用户意图从中筛选
    最相关的 ~8 个注入 LLM 上下文，避免一次性加载全部工具。

    Returns:
        list[BaseTool]: 全部工具对象列表。
    """
    tools: list = []

    # 一级工具：原子操作（read_file, write_file, create_directory, run_shell, web_search 等 19 个）
    tools.extend(get_all_tools())

    # 二级工具：子图包装（query_knowledge_base, execute_orchestrated_task 等 4 个）
    tools.extend(get_subgraph_tools())

    return tools


# ---------------------------------------------------------------------------
# 构建系统提示词
# ---------------------------------------------------------------------------

def _build_system_prompt() -> SystemMessage:
    """构建运行时系统提示词，填充系统环境变量占位符。

    包含四层架构的核心要求：
    - CoT 强制思考规则
    - Few-shot 示例（正确/错误对照）
    - 错误回传处理指导
    - 人机确认等待指导

    占位符填充策略：
    - {pet_name}: 从上下文传入的宠物名称（默认"小麦"）
    - {home_dir}: 由 create_agent 的 context_schema 在运行时提供
    - {desktop_dir}: 留作模板占位符，agent 实际运行时可通过工具获取

    Returns:
        SystemMessage: 填充了系统路径的完整系统提示词。
    """
    home = os.path.expanduser("~")
    desktop = os.path.join(home, "Desktop")

    prompt_text = AGENT_SYSTEM_PROMPT.format(
        pet_name="小麦",  # 默认值，运行时可通过 context 覆盖
        home_dir=home,
        desktop_dir=desktop,
    )
    return SystemMessage(content=prompt_text)


# ---------------------------------------------------------------------------
# 编译统一 Agent 图 —— LangGraph 服务的主入口
# ---------------------------------------------------------------------------
# 四层中间件架构 + 死循环治理 + 调用追踪 + 情感解析（state_schema + interrupt + Command 完整模式）：
#   Layer 1 (基础):  SummaryMiddleware        — before_model 上下文管理 + after_agent Store
#   Layer 2:         ToolRetrievalMiddleware  — before_model RAG 工具筛选
#   追踪层:           AgentTraceMiddleware     — before_model Token预算 + after_model 消耗记录 + wrap_tool_call 工具计时
#   死循环治理:       LoopDefenseMiddleware    — 三道防线：步数预算/哈希去重/语义检测/错误模式/分级干预
#   Layer 4:         ErrorRecoveryMiddleware  — wrap_tool_call 错误回传（外层）+ after_model 反思
#   Layer 3:         HumanInLoopMiddleware    — after_model 安全分类 + HITL 确认（含审批缓存）
#                    ToolGuardMiddleware      — wrap_tool_call Pydantic 参数校验（内层）
#   情感解析:         EmotionMiddleware        — after_model 分析 AI 回复 → state["emotion"]
#
# 执行流程（注册顺序决定执行链）：
#   before_model (注册顺序 0→n):
#     Summary → ToolRetrieval → AgentTrace → LoopDefense（上下文 → 工具筛选 → Token预算 → 步数+干预）
#   after_model (反向 n→0):
#     Emotion → HumanInLoop → ErrorRecovery → LoopDefense → AgentTrace（情感 → 安全 → 反思 → 死循环 → 记录消耗）
#   wrap_tool_call (注册顺序嵌套 0 包 n):
#     AgentTrace( LoopDefense( ErrorRecovery( ToolGuard( handler ) ) ) )
#     （计时外层 → 错误追踪 → 错误恢复 → 参数校验内层）
#   after_agent (反向):
#     Summary（保存摘要到 Store）
#
# HITL 流程（HumanInLoopMiddleware）：
#   1. LLM 生成 tool_calls → after_model 触发
#   2. SafetyGuard.classify() 逐个分类
#   3. confirm 级 → 检查审批缓存（60s TTL）→ 命中则跳过
#   4. 缓存未命中 → interrupt() 暂停图 → 前端弹出确认框
#   5. 用户点确认 → Command(resume=True) + 缓存审批 → 工具继续执行
#   6. 用户点拒绝 → Command(resume=False) → 工具被移除
#
# 死循环治理流程（LoopDefenseMiddleware）：
#   第一道防线：步数预算 + 哈希去重 → L1 温和提醒
#   第二道防线：语义相似度 + 错误模式 → L2/L3 强制反思 + 动态温度
#   第三道防线：L4 熔断终止 → 强制总结
#
# Token 预算流程（AgentTraceMiddleware）：
#   预算检查（before_model）：剩余 ≤0 → 熔断 HumanMessage，≤20% → 警告
#   消耗记录（after_model）：从 AIMessage 提取 token_usage → 扣减预算 → 组装 trace 记录
#   工具计时（wrap_tool_call）：记录每个工具的名称/参数/结果/耗时/错误类型
#   Trace 记录写入 state._trace_records（最多保留 50 条），供前端面板展示和日志导出

agent_graph = create_agent(
    model=model,
    tools=_collect_all_tools(),       # 注册而非注入 → ToolRetrievalMiddleware 实现按需加载
    system_prompt=_build_system_prompt(),
    state_schema=AniPetState,
    context_schema=ContextSchema,
    middleware=[
        SummaryMiddleware(),          # Layer 1 (基础): before_model 上下文管理 最先
        ToolRetrievalMiddleware(),    # Layer 2: before_model RAG 工具筛选 次之
        AgentTraceMiddleware(),       # 追踪层: before_model Token预算 + after_model 消耗记录 + wrap_tool_call 工具计时
        LoopDefenseMiddleware(),      # 死循环治理: before_model 预算检查 + after_model 死循环分析
        ErrorRecoveryMiddleware(),    # Layer 4: wrap_tool_call 中层错误回传 + after_model 反思
        HumanInLoopMiddleware(),      # Layer 3: after_model 安全审查 + HITL (含审批缓存)
        ToolGuardMiddleware(),        # Layer 3: wrap_tool_call 内层 Pydantic 校验
        EmotionMiddleware(),          # 情感解析: after_model 分析 AI 回复 → state["emotion"]
    ],
)
