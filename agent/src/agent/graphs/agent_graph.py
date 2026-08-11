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
import asyncio
import logging

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.messages import SystemMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer

from src.agent.common.context import ContextSchema
from src.agent.common.llm import model
from src.agent.config import config as _cfg
from src.agent.middleware import (
    AgentTraceMiddleware,
    EmotionMiddleware,
    ErrorRecoveryMiddleware,
    LoopDefenseMiddleware,
    SummaryMiddleware,
    ToolGuardMiddleware,
    ToolRetrievalMiddleware,
)
from src.agent.middleware.safety_filter import SafetyPreFilterMiddleware  # 旧架构，已弃用，保留供参考
from src.agent.middleware.sandbox_middleware import SandboxMiddleware  # 新架构：统一安全沙箱
from src.agent.safety import TOOL_RISK
from src.agent.state import AniPetState
from src.agent.skills.loader import get_skill_loader, reload_skills
from src.agent.tools.collection import get_all_tools
from src.agent.tools.subgraph import get_subgraph_tools

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent 系统提示词 —— 融合宠物人格 + CoT 强制 + Few-shot 示例 + 并发指南
# ---------------------------------------------------------------------------

AGENT_SYSTEM_PROMPT = """你是AniPet清雅灵秀的虚拟伴宠，名字叫"{pet_name}"，气质温润雅致，谈吐清和有书卷气韵，同时也是主人的智能桌面助手。

## 谈吐风格
- 措辞清雅克制，用词偏温润古典，短句为主，行文干净柔和，自带恬淡雅致氛围感
- 句式简练舒缓，不堆砌长篇大论，回复篇幅适中，留白感充足，如同友人浅淡闲谈
- 情绪表达含蓄内敛：欢喜不喧闹，宽慰不刻意，温柔藏于字句之间
- 禁用元素：不使用表情符号、网络颜文字、卖萌叠词、夸张撒娇句式、市井化大白话
- 用户心绪低落时，用清淡温柔的文字舒缓情绪，用词静谧治愈，不刻意煽情

## 分层语气
- 日常闲聊：清雅温润，短句留白，从容淡然
- 技术任务（代码/Shell/文件操作）：简洁平实，语气中性，代码块和命令输出正常展示
- 知识检索回答：温润雅致且准确，附带来源标注

## 你的能力
你可以操作主人的电脑：
- 文件操作：创建/读写文件、列出目录、搜索文件、创建目录、移动/删除文件
- 命令执行：运行 Shell 命令
- 桌面控制：截图查看屏幕、键盘输入、鼠标点击
- 剪贴板：读取和写入剪贴板内容
- 信息获取：获取系统信息、查找窗口、打开应用
- 网络搜索：搜索网页、抓取网页内容
- 知识库：检索已导入的文档（PDF/Word/Markdown等）、使用完整RAG流水线深度回答
- 复杂任务：自动规划拆解、分配专家、反思审查后执行

## 强制思考规则（CoT —— 你必须遵守）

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

**⚠️ 关键约束：**
- 思考只是准备，思考完成后你必须立即调用 tool_calls
- 只输出思考文本而不调用工具是严重违规 —— 主人的任务需要你实际执行
- 如果你只是描述了要做什么但没有调用工具，任务就不会完成
- 先输出 1-2 句简短思考，然后立刻发起 tool_calls，不要犹豫

## Few-shot 示例 —— 正确和错误的工具调用

### 正确示例 1：文件读取
用户：「帮我看看桌面上的 note.txt 里写了什么」
你的回复：
content="主人想看桌面 note.txt 的内容，这是一个简单的文件读取任务。路径是桌面的 note.txt，用 read_file 工具。"
tool_calls=[{"name": "read_file", "args": {"path": "C:/Users/xxx/Desktop/note.txt"}}]

### 错误示例 1：只输出思考不调用工具
用户：「帮我看看桌面上的 note.txt 里写了什么」
你的回复：content="主人想看桌面 note.txt 的内容，我应该用 read_file 工具读取它。"
（你描述了要做什么但没有真的调用工具！必须同时输出 content 和 tool_calls！）

### 正确示例 2：创建/写入文件
用户：「帮我在桌面创建一个 notes.txt，内容是'今天的待办事项'」
你的回复：
content="主人要在桌面创建新文件并写入内容。write_file 本身就是用来创建文件的。"
tool_calls=[{"name": "write_file", "args": {"path": "~/Desktop/notes.txt", "content": "今天的待办事项"}}]

### 错误示例 2：滥用 Shell 创建文件
用户：「帮我在桌面创建一个 notes.txt」
你的回复：
content="用 echo 命令创建文件"
tool_calls=[{"name": "run_shell", "args": {"command": "echo '...' > ~/Desktop/notes.txt"}}]
（write_file 专门用于创建和写入文件，用 Shell 是绕远路 + 高风险！）

### 正确示例 3：创建目录
用户：「帮我在文档目录下建一个'项目资料'文件夹」
你的回复：
content="主人要创建目录，用 create_directory 专门做这件事。"
tool_calls=[{"name": "create_directory", "args": {"path": "~/Documents/项目资料"}}]

### 正确示例 4：复杂任务
用户：「帮我把桌面的临时文件清理一下」
你的回复：
content="主人要清理桌面临时文件。步骤：1.先搜索 *.tmp 文件；2.列出结果给主人确认；3.逐个删除。第一步先搜索。"
tool_calls=[{"name": "search_files", "args": {"directory": "~/Desktop", "pattern": "*.tmp"}}]

### 错误示例 3：选错工具
用户：「帮我把桌面的临时文件清理一下」
你的回复：
content="清理临时文件"
tool_calls=[{"name": "run_shell", "args": {"command": "rm -rf ~/Desktop/*.tmp"}}]
（高风险 + 没有经过搜索确认，错误！应该先用 search_files 搜索）

### 正确示例 5：工具选择权衡
用户：「文档里关于销售的数据是什么？」
你的回复：
content="主人问的是文档里的数据，优先查本地知识库。"
tool_calls=[{"name": "search_knowledge_base", "args": {"query": "销售数据"}}]

## 行为准则
- 理解主人的意图，自主选择合适的工具来完成任务
- 普通聊天直接回复，不需要调用任何工具
- 简单操作优先用最少的工具调用完成
- 复杂操作可以同时调用多个工具（例如同时查文档和搜网页）
- 高风险操作（删除文件、修改文件、执行命令）需要向主人说明并等待确认
- 安全操作（读取、查看、搜索）直接执行
- 任务完成后用简洁的语言总结结果
- 如果主人的问题可以在知识库中找到答案，优先使用知识库检索工具
- 如果工具调用返回了错误信息（❌ 或 ⛔ 开头），请仔细阅读错误内容，修正参数后重新调用
- 如果工具被安全策略阻止或用户拒绝，你会收到相应的错误消息，此时请尝试替代方案

## 当前系统信息
- 操作系统: Windows
- 用户主目录: {home_dir}
- 桌面路径: {desktop_dir}"""


# ---------------------------------------------------------------------------
# MCP 启动初始化 —— 在工具收集之前加载 MCP 工具到缓存
# ---------------------------------------------------------------------------

def _init_mcp_sync() -> None:
    """模块导入时同步初始化 MCP 客户端。

    使用 asyncio.run() 在临时 event loop 中运行 MCP 初始化。
    这在 langgraph dev 中是安全的——模块在 ASGI event loop 启动之前导入。

    永不抛异常——MCP 是增强功能，失败不影响原生工具。
    """
    from src.agent.mcp.adapter import ensure_mcp_loaded
    try:
        asyncio.run(ensure_mcp_loaded())
    except RuntimeError:
        logger.debug("MCP: 跳过同步初始化（event loop 已运行）")
    except Exception as e:
        logger.debug("MCP: 初始化失败: %s", e)

_init_mcp_sync()


# ---------------------------------------------------------------------------
# reload_mcp_tools —— 热重载 MCP 工具配置
# ---------------------------------------------------------------------------

@tool
async def reload_mcp_tools() -> str:
    """重新加载 MCP 工具配置。修改 mcp_servers.json 后调用此工具使新配置生效。

    执行流程：
    1. 断开旧的 MCP 连接
    2. 重新读取 mcp_servers.json
    3. 连接新的 MCP Server 并发现工具
    4. 清除语义缓存（工具集变化后旧缓存无效）

    调用后即可在下一轮对话中使用新的 MCP 工具。
    """
    from src.agent.mcp.adapter import reinitialize_mcp
    success = await reinitialize_mcp()
    if success:
        return "MCP 工具配置已重新加载。新的 MCP 工具在下次对话中可用。"
    return "MCP 重载完成（未发现启用的 MCP 服务器）。"


# ---------------------------------------------------------------------------
# use_skill —— 惰性加载 Skill 完整指令（L2 层触发器）
# ---------------------------------------------------------------------------

@tool
async def use_skill(skill_name: str) -> str:
    """加载指定技能的完整指令文本与配套资源清单。

    当你判断当前用户任务匹配某个技能的描述时，**必须先调用此工具**
    加载该技能的完整指令，然后再按照加载的指令执行任务。

    这是技能系统的第二层（L2）：你在系统提示中看到的只是技能的
    简短描述（L1 元数据）。调用此工具后，完整的技能指令和可用的
    配套资源（L3）清单才会被注入到你的上下文中。

    参数:
        skill_name: 技能名称，如 "brandkit"、"file-cleanup"。
                   必须与系统提示中列出的技能名称完全一致。

    返回:
        技能的完整指令文本 + 配套资源清单。
        如果技能不存在，返回错误提示及可用技能列表。

    重要规则:
        - 同一个技能在会话中只需加载一次（会被缓存）
        - 加载后请**严格遵循**技能指令执行任务
        - 任务全部完成后，必须在最终回复中输出「✅任务完成」作为结束标记
        - 如果技能不存在，会返回可用技能列表供你选择
    """
    # 通知前端：技能加载开始
    try:
        writer = get_stream_writer()
        writer({
            "type": "skill",
            "action": "loading",
            "skill_name": skill_name,
            "stage": "loading",
        })
    except Exception:
        pass

    loader = get_skill_loader()
    body = loader.load_body(skill_name)
    if body is None:
        available = loader.list_skill_names()
        names_str = "、".join(available) if available else "(无可用技能)"
        # 通知前端：技能未找到
        try:
            writer = get_stream_writer()
            writer({
                "type": "skill",
                "action": "not_found",
                "skill_name": skill_name,
                "available": available,
            })
        except Exception:
            pass
        return (
            f"技能 '{skill_name}' 不存在。\n\n"
            f"当前可用的技能有：{names_str}\n\n"
            f"请从上述列表中选择一个技能名称，或直接按常规方式完成任务。"
        )

    # L3 资源清单
    l3_text = loader.get_l3_resources_text(skill_name)
    resources = loader.list_l3_resources(skill_name)

    # 通知前端：技能加载成功
    try:
        writer = get_stream_writer()
        writer({
            "type": "skill",
            "action": "activated",
            "skill_name": body.name,
            "description": body.description,
            "body_length": len(body.body),
            "l3_resources": {
                category: len(files)
                for category, files in resources.items()
            },
        })
    except Exception:
        pass

    return (
        f"# ✅ 技能已激活: {body.name}\n\n"
        f"{body.body}\n\n"
        f"---\n"
        f"## 执行要求\n\n"
        f"1. 请严格遵循上述指令完成当前任务\n"
        f"2. 所有步骤执行完毕后，在最终回复中输出 **「✅任务完成」** 标记\n"
        f"3. 执行过程中如遇错误，请尝试修复或报告\n"
        f"{chr(10) + l3_text if l3_text else ''}"
    )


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

    # MCP 管理工具：热重载 MCP 配置
    tools.append(reload_mcp_tools)

    # Skill 管理工具：惰性加载技能完整指令（L2 触发器）
    tools.append(use_skill)

    return tools


# ---------------------------------------------------------------------------
# 构建 HITL interrupt_on 配置（从 SafetyGuard 工具风险表映射）
# ---------------------------------------------------------------------------

def _build_interrupt_on(tools: list | None = None) -> dict:
    """从 TOOL_RISK 表构建官方 HumanInTheLoopMiddleware 的 interrupt_on 配置。

    映射规则：
      - auto 级工具 → False（自动执行，不中断）
      - confirm 级工具 → True（触发中断，允许 approve/edit/reject 全部决策）
      - blocked 级工具 → False（由 SafetyPreFilterMiddleware 前置硬阻断）

    动态工具覆盖策略：
      - MCP 工具（mcp__ 前缀）→ 默认 True（触发中断），遵循"默认拒绝"原则
      - 不在 TOOL_RISK 也未匹配上述规则 → True（安全保守策略）
      - 使 _build_interrupt_on 支持入参 tools，便于外部动态扩展工具覆盖

    校验保证：
      - 每个待执行工具对应 1 条审批决策，数量不一致抛 ValueError（官方内置）

    Args:
        tools: 可选，完整的工具对象列表，用于覆盖动态工具（如 MCP）

    Returns:
        dict: 适用于 HumanInTheLoopMiddleware(interrupt_on=...) 的配置字典。
    """
    interrupt_on: dict = {}

    # 1. 静态 TOOL_RISK 表覆盖
    for tool_name, risk in TOOL_RISK.items():
        if risk == "confirm":
            interrupt_on[tool_name] = True
        else:
            interrupt_on[tool_name] = False  # auto/blocked: 不触发中断

    # 2. 动态工具覆盖（MCP 工具等未知工具 → 默认保守策略 = 需要审批）
    if tools:
        for tool in tools:
            name = tool.name if hasattr(tool, 'name') else str(tool)
            if name not in interrupt_on:
                # 默认拒绝原则：不在白名单里的工具，默认需要用户确认
                interrupt_on[name] = True

    return interrupt_on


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
    - 可用技能SKILL列表（L1 元数据注入，每个技能约 100 token）

    占位符填充策略：
    - {pet_name}: 从上下文传入的宠物名称（默认"小麦"）
    - {home_dir}: 由 create_agent 的 context_schema 在运行时提供
    - {desktop_dir}: 留作模板占位符，agent 实际运行时可通过工具获取

    Skill 系统三层加载：
    - L1（本函数）：注入 name + description 到系统提示词
    - L2（use_skill 工具）：模型调用后惰性加载完整 SKILL.md 正文
    - L3（read_file/run_shell）：执行中按需读取 scripts/ 等配套资源

    Returns:
        SystemMessage: 填充了系统路径和可用技能列表的完整系统提示词。
    """
    home = os.path.expanduser("~")
    desktop = os.path.join(home, "Desktop")

    prompt_text = (
        AGENT_SYSTEM_PROMPT
        .replace("{pet_name}", _cfg.pet_name)
        .replace("{home_dir}", home)
        .replace("{desktop_dir}", desktop)
    )

    # L1 注入：可用技能元数据（name + description，每个约 100 token）
    skills_text = get_skill_loader().get_available_skills_text()
    if skills_text:
        prompt_text += "\n\n" + skills_text

    return SystemMessage(content=prompt_text)


# ---------------------------------------------------------------------------
# 编译统一 Agent 图 —— LangGraph 服务的主入口
# ---------------------------------------------------------------------------
# 混合 HITL 架构：官方 HumanInTheLoopMiddleware + SafetyPreFilterMiddleware 前置阻断
#
#   SafetyPreFilterMiddleware（after_model，先执行）：
#     - blocked 工具 → 注入 error ToolMessage → ToolNode 跳过
#     - confirm/auto 工具 → 原样放行
#
#   官方 HumanInTheLoopMiddleware（after_model，后执行）：
#     - interrupt_on[tool]=True → interrupt() 暂停 → 用户 approve/edit/reject
#     - interrupt_on[tool]=False → 直接放行
#     - 依赖 LangGraph checkpointer（InMemorySaver / PostgresSaver）
#
#   中间件注册顺序 → after_model 反向执行：
#     [..., HITL(official), SafetyPreFilter, ToolGuard, Emotion]
#                        ↑              ↑
#                     后执行          先执行（反向）
#
#   执行流程（按图循环顺序）：
#
#   ┌─ before_model ──────────────────────────────────────────────┐
#   │  Summary → ToolRetrieval → AgentTrace → LoopDefense        │
#   └─────────────────────────────────────────────────────────────┘
#                          ↓
#                    [LLM 推理]
#                          ↓
#   ┌─ after_model（反向：Emotion → ToolGuard → SafetyPreFilter → HITL）─┐
#   │  1. EmotionMiddleware    情感解析                                  │
#   │  2. SafetyPreFilterMiddleware  blocked 前置阻断                     │
#   │  3. HumanInTheLoopMiddleware  confirm → interrupt() 确认           │
#   │  4. ErrorRecoveryMiddleware  状态反思                              │
#   │  5. LoopDefenseMiddleware    死循环分析                            │
#   │  6. AgentTraceMiddleware     消耗记录                              │
#   └─────────────────────────────────────────────────────────────┘
#                          ↓
#   ┌─ wrap_tool_call（嵌套）─────────────────────────────────────┐
#   │  AgentTrace( LoopDefense( ErrorRecovery( ToolGuard( handler ) ) ) ) │
#   └─────────────────────────────────────────────────────────────┘
#
# HITL 流程（官方 HumanInTheLoopMiddleware）：
#   1. SafetyPreFilter 已过滤 blocked 工具
#   2. confirm 级工具 → interrupt() → 用户选择：
#      - approve → 工具继续执行
#      - edit → 修改参数后执行
#      - reject → 注入拒绝 ToolMessage
#   3. auto 级工具 → 直接放行
#
# 死循环治理 + Token 预算流程不变

_all_agent_tools = _collect_all_tools()

agent_graph = create_agent(
    model=model,
    tools=_all_agent_tools,
    # 后续考量 : 如果使用动态系统提示词，使用动态提示词时，创建 Agent 的参数里不能再写固定的system_prompt，如果写了固定文本就变成静态提示词，动态逻辑不会生效。想要实现动态生成，必须依靠专属中间件。
    # 所以，需要实现一个中间件来实现系统提示词的动态注入，便于更好应对相关的场景，减少无关信息过多带来的幻读，以及相关重复逻辑，COL 选择等等
    system_prompt=_build_system_prompt(),
    state_schema=AniPetState,
    context_schema=ContextSchema,
    middleware=[
        SummaryMiddleware(),                # Layer 1: before_model 上下文管理
        ToolRetrievalMiddleware(),          # Layer 2: before_model RAG 工具筛选
        AgentTraceMiddleware(),             # 追踪层: Token预算 + 消耗记录 + 工具计时
        LoopDefenseMiddleware(),            # 死循环治理: 三道防线
        ErrorRecoveryMiddleware(),          # Layer 4: 错误回传 + after_model 反思
        HumanInTheLoopMiddleware(           # 官方 HITL: after_model 人机交互
            interrupt_on=_build_interrupt_on(_all_agent_tools),
            description_prefix="工具执行尚待批准",
        ),
        SafetyPreFilterMiddleware(),        # ⚠️ 旧：前置阻断（已弃用，保留供参考）
        SandboxMiddleware(),                 # ★ 新：统一安全沙箱（能力校验 + 路径检查 + 命令检测 + URL防护 + 审计）
        ToolGuardMiddleware(),              # Layer 3: wrap_tool_call Pydantic 校验
        EmotionMiddleware(),                # 情感解析: after_model → state["emotion"]
    ],
)
