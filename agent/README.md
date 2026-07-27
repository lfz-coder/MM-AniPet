# AniPet Agent v1.2

基于 LangChain `create_agent` + LangGraph 的桌面 AI 宠物助手——一只可以聊天、操控电脑、检索知识的猫耳娘。

> **外层架构文档**: [../README.md](../README.md) — 全栈架构图 + 全链路通信流程 + 代码路径索引

---

## 目录

1. [架构总览](#1-架构总览)
2. [快速开始](#2-快速开始)
3. [设计决策](#3-设计决策)
4. [工具体系](#4-工具体系)
5. [全流程详解一：统一 Agent 入口 — 从输入到输出](#5-全流程详解一统一-agent-入口--从输入到输出)
6. [全流程详解二：中间件执行链的 5 个阶段](#6-全流程详解二中间件执行链的-5-个阶段)
7. [全流程详解三：RAG 查询 — 6 节点增强流水线](#7-全流程详解三rag-查询--6-节点增强流水线)
8. [全流程详解四：RAG 摄入 — 8 节点处理流水线](#8-全流程详解四rag-摄入--8-节点处理流水线)
9. [全流程详解五：安全沙箱 — 三级防护体系](#9-全流程详解五安全沙箱--三级防护体系)
10. [全流程详解六：死循环治理 + 自愈修复](#10-全流程详解六死循环治理--自愈修复)
11. [全流程详解七：HITL 人机审批](#11-全流程详解七hitl-人机审批)
12. [全流程详解八：执行模式子图](#12-全流程详解八执行模式子图)
13. [关键模块](#13-关键模块)
14. [项目结构](#14-项目结构)
15. [持久化](#15-持久化)
16. [配置](#16-配置)
17. [技术栈](#17-技术栈)

---

## 1. 架构总览

```
用户输入 (来自前端 SSE)
  │
  ▼
┌────────────────────────────────────────────────────────────────┐
│  agent（统一入口 — create_agent）                                │
│                                                                  │
│  System Prompt（猫娘人格 + CoT 强制 + Few-shot 示例）             │
│       │                                                          │
│       ▼                                                          │
│  Middleware Chain（10 个中间件，before/after/wrap 三类钩子）       │
│       │                                                          │
│       ▼                                                          │
│  model ── 无 tool_calls ──▶ 猫娘直接回复（闲聊）→ END            │
│    │                                                             │
│    └── 有 tool_calls ──▶ 安全审查 → tools（并发执行）             │
│                              │                                   │
│       ┌──────────────────────┼──────────────────────┐           │
│       ▼                      ▼                       ▼           │
│  原子工具 (19个)        子图工具 (5个)         MCP 工具 (动态)     │
│  read_file,             query_knowledge_,    mcp__*             │
│  write_file,            ingest_documents,                       │
│  create_directory,      execute_orch_,                          │
│  run_shell,             execute_super_,                         │
│  screenshot...          execute_reflect_                        │
│                              │                                   │
│                              ▼                                   │
│                          model → 继续/完成                       │
└────────────────────────────────────────────────────────────────┘
```

**核心思路**：一张统一 Agent 图 + 24 个工具。LLM 自己判断该聊天还是调工具，简单任务调原子工具（快），复杂任务调子图工具（能力强）。

---

## 2. 快速开始

### 环境要求

- Python >= 3.10
- Windows（桌面自动化依赖 `pyautogui`、`psutil`）
- Redis Stack（RAG 稠密检索）
- PostgreSQL + pgvector（RAG 持久化）

### 1. 安装

```bash
cd agent
pip install -e ".[dev]"
```

### 2. 配置

复制 `.env.example` 为 `.env`，填入 API Key：

```env
DEEPSEEK_API_KEY=sk-your-key
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DATABASE_URL=postgresql://user:pass@localhost:5432/anipet
REDIS_URL=redis://localhost:6379
HF_ENDPOINT=https://hf-mirror.com
LANGSMITH_API_KEY=lsv2_xxx    # 可选，用于 tracing
```

### 3. 启动

```bash
langgraph dev
```

自动打开 LangGraph Studio（`http://localhost:2024`），可在可视化界面中测试所有图。

### 4. API 调用

```bash
# 所有请求统一走 agent 入口
curl -X POST http://localhost:2024/runs/stream \
  -H "Content-Type: application/json" \
  -d '{
    "assistant_id": "agent",
    "input": {
      "messages": [{"role": "user", "content": "你好喵~"}]
    }
  }'

# 复杂任务——Agent 自动调工具
curl -X POST http://localhost:2024/runs/stream \
  -H "Content-Type: application/json" \
  -d '{
    "assistant_id": "agent",
    "input": {
      "messages": [{"role": "user", "content": "帮我把桌面的临时文件清理一下"}]
    }
  }'

# 知识库查询
curl -X POST http://localhost:2024/runs/stream \
  -H "Content-Type: application/json" \
  -d '{
    "assistant_id": "agent",
    "input": {
      "messages": [{"role": "user", "content": "项目文档里的部署步骤是什么？"}]
    }
  }'

# 直接测 RAG 查询子图
curl -X POST http://localhost:2024/runs/stream \
  -H "Content-Type: application/json" \
  -d '{
    "assistant_id": "rag_agent",
    "input": {
      "messages": [{"role": "user", "content": "数据库连接配置在哪？"}]
    }
  }'

# 导入文档到知识库
curl -X POST http://localhost:2024/runs/stream \
  -H "Content-Type: application/json" \
  -d '{
    "assistant_id": "rag_ingest_agent",
    "input": {
      "source_paths": ["C:/Users/me/Documents/project_spec.pdf"]
    }
  }'
```

### 5. 运行测试

```bash
PYTHONPATH="src" pytest tests/ -v
```

---

## 3. 设计决策

### 决策 1：统一 Agent + 工具分发

LLM 自己判断该聊天还是调工具，不需要代码层做路由分发。一张图一个 prompt，所有能力对 LLM 同时可见，避免了"走错门"的路由错误。`create_agent` 内置并发工具执行，多个 tool_call 同时跑。

### 决策 2：工具分层 —— 原子 + 子图

- **原子工具（19个）**：单一职责，LLM 可直接并发调用多个
- **子图工具（5个）**：每个背后是一张完整 LangGraph 子图，对 LLM 来说是普通工具

LLM 看到的是扁平的 24 个工具，背后有复杂流水线支撑。

### 决策 3：Middleware 管理横切关注点

对话摘要、工具筛选、安全审查、错误恢复、情感解析、死循环治理全部通过 `AgentMiddleware` 钩子实现，而非手写节点。标准、可组合、可复用。

`ToolRetrievalMiddleware` 使用 3 个钩子协同工作：
- **abefore_model**：RAG 语义检索，产出精选工具列表（写入 state）
- **awrap_model_call**：读检索结果，替换 `request.tools` → LLM 只看到精选工具（实际生效点）
- **awrap_tool_call**：拦截 `mcp__*` 工具 → MCP adapter 执行（动态注入的工具不在编译时 ToolNode 中）

### 决策 4：@tool + Pydantic 驱动

Schema 从 Pydantic model 自动生成，运行时参数校验，无需手动维护 JSON Schema。`definitions.py` 作为元数据单一事实来源驱动 RAG 检索和 Schema 增强。

### 决策 5：三级安全沙箱

```
auto    → 只读操作，直接执行
confirm → 写操作/联网，弹窗问用户
blocked → 高危操作，直接拒绝
```

### 决策 6：四层工具可靠性架构

| 层 | 名称 | 职责 | 关键文件 |
|---|------|------|---------|
| 1 | 结构化定义层 | JSON Schema 强类型 + 元数据注册 | `tools/definitions.py` `tools/schemas.py` |
| 2 | 推理策略层 | CoT 强制思考 + Few-shot + RAG top-K 工具筛选 | `middleware/tool_retrieval.py` `tools/retriever.py` |
| 3 | 执行护栏层 | Pydantic 二次校验 + 官方 HITL 人机确认 | `middleware/tool_guard.py` |
| 4 | 自愈修复层 | 错误回传闭环 + 状态反思 | `middleware/error_recovery.py` |

**死循环治理**：步数预算 → 哈希去重 → 语义相似度检测 → 错误模式匹配 → 分级干预注入（`middleware/loop_defense.py`）

---

## 4. 工具体系

### 工具全景（24个）

```
┌──────────────────────────────────────────────────────────┐
│  原子工具 (19个)              │  子图工具 (5个)            │
│  ──────────────────────      │  ────────────────────     │
│  📁 文件操作 (7)              │  query_knowledge_base      │
│    read_file      (auto)     │    └─ 6节点 RAG 流水线     │
│    write_file     (confirm)  │  ingest_documents          │
│    create_directory(confirm) │    └─ 8节点摄入流水线      │
│    list_directory (auto)     │  execute_orchestrated_task │
│    search_files   (auto)     │    └─ 规划→拆解→执行→汇总  │
│    move_file      (confirm)  │  execute_supervised_task   │
│    delete_file    (confirm)  │    └─ 主管→专家→综合       │
│  💻 命令执行 (1)              │  execute_reflective_task   │
│    run_shell      (confirm)  │    └─ 执行→审查→修正       │
│  🖥️ 桌面控制 (3)              │                           │
│    screenshot     (auto)     │  MCP 工具 (动态)            │
│    keyboard_type  (confirm)  │  ────────────────────     │
│    mouse_click    (confirm)  │  mcp__filesystem__*        │
│  ⚙️ 系统操作 (5)              │  mcp__memory__*            │
│    get_system_info(auto)     │  mcp__brave-search__*      │
│    read_clipboard (auto)     │  ...                       │
│    write_clipboard(confirm)  │                           │
│    open_application(confirm) │                           │
│    find_window    (auto)     │                           │
│  🌐 网络操作 (2)              │                           │
│    web_search     (confirm)  │                           │
│    web_fetch      (confirm)  │                           │
│  📚 知识库 (1)                │                           │
│    search_knowledge_base(auto)│                           │
└──────────────────────────────────────────────────────────┘
```

### 原子工具详情

| 工具 | 风险 | 功能 | 关键约束 |
|------|------|------|---------|
| `read_file` | auto | 读取文件（UTF-8） | 最大 50MB，路径黑名单保护 |
| `write_file` | confirm | **新建或覆盖写入文件** | 自动创建父目录，新建/覆盖均支持 |
| `create_directory` | confirm | 创建目录（mkdir -p） | 目录已存在不报错 |
| `list_directory` | auto | 列出目录内容 | 支持递归模式 |
| `search_files` | auto | 按 glob/关键词搜索文件 | content 模式并发 20 个文件 |
| `move_file` | confirm | 移动/重命名文件 | 自动创建目标父目录 |
| `delete_file` | confirm | 永久删除文件 | 不支持删除目录 |
| `run_shell` | confirm | 执行 Shell 命令 | 30s 超时，危险模式拦截 |
| `screenshot` | auto | 截屏返回 Base64 PNG | 全屏/活动窗口两种模式 |
| `keyboard_type` | confirm | 模拟键盘输入 | 20ms 字符间隔，FAILSAFE 保护 |
| `mouse_click` | confirm | 模拟鼠标点击 | 支持左/右/中键 |
| `get_system_info` | auto | CPU/内存/磁盘/进程 | CPU 采样 0.5s |
| `read_clipboard` | auto | 读剪贴板文本 | 仅文本，非文本返回空 |
| `write_clipboard` | confirm | 写文本到剪贴板 | 覆盖原有内容 |
| `open_application` | confirm | 启动应用程序 | 非阻塞，不等待结束 |
| `find_window` | auto | 按标题查找窗口 | 子串匹配，最多 10 个 |
| `web_search` | confirm | DuckDuckGo 搜索 | 前 5 条，无需 API Key |
| `web_fetch` | confirm | 抓取网页纯文本 | 15s 超时，截断至 5000 字符 |
| `search_knowledge_base` | auto | 知识库检索（不调用 LLM） | 混合检索 + 动态阈值重排序 + 压缩 |

### 子图工具详情

| 工具 | 背后子图 | 流程 | 适用场景 |
|------|---------|------|---------|
| `query_knowledge_base` | `rag_graph` | 查询分析→HyDE→RRF 混合检索→动态阈值重排序→压缩→LLM 生成 | 深度理解文档后回答 |
| `ingest_documents` | `rag_ingest_graph` | 解析→预处理→分块→重叠→丰富→校验→嵌入→双写存储 | 导入文档到知识库 |
| `execute_orchestrated_task` | `orchestrator_graph` | 任务分析→拆解（≤5子任务）→依次执行→综合汇总 | 多步骤有依赖的任务 |
| `execute_supervised_task` | `supervisor_graph` | 主管分析→分配专家(coder/analyst/tester/ops)→综合 | 跨领域任务 |
| `execute_reflective_task` | `reflect_graph` | 执行→自我审查(正确性/安全性/完整性/风格)→修正 | 对质量有要求的任务 |

### 添加新工具

**原生工具**只需两步：
1. 在 `tools/*.py` 中用 `@tool` + Pydantic `args_schema` 实现
2. 在 `tools/collection.py` 的 `ALL_TOOLS` 中注册
3. 在 `tools/definitions.py` 的 `TOOL_DEFINITIONS` 中添加元数据（供 RAG 检索）

**MCP 工具**零代码：
1. 编辑 `mcp_servers.json` 添加 Server 配置
2. 设置 `"enabled": true`
3. 前端点击"重载 MCP 工具"，或调用 `reload_mcp_tools` 工具
4. 下次对话中 MCP 工具自动可用（经过 RAG 检索 + 动态注入）

```python
# tools/my_tools.py
from pydantic import BaseModel, Field
from langchain_core.tools import tool

class MyToolInput(BaseModel):
    param: str = Field(description="参数说明")

@tool(args_schema=MyToolInput)
async def my_tool(param: str) -> str:
    """工具描述——LLM 据此决定何时调用。"""
    return f"结果: {param}"
```

---

## 5. 全流程详解一：统一 Agent 入口 — 从输入到输出

这是 Agent 处理每次用户消息的**顶层流程图**。

```
═══════════════════════════════════════════════════════════════════════════════
Agent 收到 POST /runs/stream → agent_graph → SSE 流式返回
═══════════════════════════════════════════════════════════════════════════════

[Step 1] 入口 — create_agent
─────────────────────────────
agent_graph = create_agent(...)  [graphs/agent_graph.py:333-354]

  编译时:
    ① 收集 25 个工具:
       _collect_all_tools()  [agent_graph.py]
       ├── get_all_tools()       → 19 个原子工具
       ├── get_subgraph_tools()  →  5 个子图工具
       └── reload_mcp_tools      →  1 个 MCP 管理工具（热重载 MCP 配置）

    ② MCP 初始化（模块导入时）:
       _init_mcp_sync() → 读取 mcp_servers.json → 连接 MCP Server → 发现工具缓存
       MCP 工具不编译进图 → 由 ToolRetrievalMiddleware 动态注入

    ② 构建系统提示词:
       _build_system_prompt()  [agent_graph.py:252-278]
       AGENT_SYSTEM_PROMPT  [agent_graph.py:58-173]
       ├── 猫娘人格设定（清雅温润、短句留白、禁用表情）
       ├── CoT 强制思考规则
       ├── 5 正确 + 3 错误 Few-shot 示例
       └── 行为准则（安全约束、工具选择优先级）

    ③ 构建 HITL 配置:
       _build_interrupt_on()  [agent_graph.py:206-228]
       ├── TOOL_RISK 表 → 映射 auto/confirm/blocked → interrupt_on
       └── MCP 未知工具 → 默认 True（保守策略）

    ④ 注册 10 个中间件:
       middleware=[Summary, ToolRetrieval, AgentTrace, LoopDefense,
                  ErrorRecovery, HumanInTheLoop, SafetyPreFilter,
                  ToolGuard, Emotion]

[Step 2] 运行时 — 用户消息到达
─────────────────────────────────
LangGraph Platform 接收 POST /runs/stream
  → 根据 thread_id 从 checkpointer 恢复 AniPetState
  → 合并新消息到 messages 列表
  → 调用 agent_graph.astream(input, config)

[Step 3] before_model 阶段
─────────────────────────────
  SummaryMiddleware.before_model()
    → 对话超过 4 轮 → LLM 摘要旧消息 → trim 上下文

  ToolRetrievalMiddleware.before_model()
    → RAG 语义检索: 用户意图 → 从 24 个工具中匹配最相关 ~8 个
    → 写入 state._active_tools

  AgentTraceMiddleware.before_model()
    → 检查/更新 token 预算 → 记录步数

  LoopDefenseMiddleware.before_model()
    → 步数预算检查 → 哈希去重检查 → 模式匹配

[Step 4] LLM 推理
───────────────────
model.invoke(messages) → DeepSeek Chat, temperature=0.3

  情况 A: content 有文本, tool_calls 为空
    → 猫娘直接回复（闲聊模式）
    → 跳过工具执行 → after_model → END

  情况 B: content 有思考, tool_calls 非空
    → 进入 after_model 安全审查

[Step 5] after_model 阶段（反向执行）
───────────────────────────────────────
注册顺序: [..., HITL, Safety, ToolGuard, Emotion]
反向执行: Emotion → ToolGuard → Safety → HITL → ErrorRecovery → LoopDefense → AgentTrace

  详见第 6 章「中间件执行链」

[Step 6] 工具执行
───────────────────
  ToolRetrievalMiddleware.awrap_tool_call 分发:
    ├── 原子工具 → handler(request) → ToolNode 执行
    ├── 子图工具 → handler(request) → LangGraph 子图 ainvoke()
    └── MCP 工具 (mcp__*) → 拦截 → MCP adapter 直接执行
        （不在编译时 ToolNode 中，由中间件动态处理）

  执行结果 → ToolMessage 列表 → 追加到 messages

[Step 7] LLM 继续推理
───────────────────────
  model.invoke(messages + tool_results)
  → 分析工具输出
  → 决定: 继续调更多工具 / 生成最终回复

[Step 8] 循环直到
───────────────────
  LLM 不再返回 tool_calls → 自然语言回复 → END
  或 达到步数上限 → 强制终止

═══════════════════════════════════════════════════════════════════════════════
                    一轮 Agent 推理完成 — SSE 流已推送所有事件
═══════════════════════════════════════════════════════════════════════════════
```

---

## 6. 全流程详解二：中间件执行链的 5 个阶段

```
═══════════════════════════════════════════════════════════════════════════════
Agent 中间件执行链 — 10 个中间件 × 3 类钩子 × 5 个阶段
═══════════════════════════════════════════════════════════════════════════════

代码位置: [graphs/agent_graph.py:333-354]

┌─ Phase 1: before_model（正序执行）─────────────────────────────────────┐
│                                                                        │
│  ① SummaryMiddleware  [middleware/summary.py]                          │
│     ├── messages 数量 ≤ 4 轮 → 跳过                                    │
│     └── messages 数量 > 4 轮                                           │
│           ├── 最近 4 轮保留原文                                         │
│           ├── 更早轮次 → LLM 生成摘要 (~1-2 句/轮)                      │
│           ├── 合并摘要 → trim_to_token_limit(MAX_CONTEXT_TOKENS)        │
│           └── 注入 SystemMessage("此前对话摘要: ...")                    │
│                                                                        │
│  ② ToolRetrievalMiddleware  [middleware/tool_retrieval.py]             │
│     ├── 提取用户最新消息 + 意图                                         │
│     ├── m3e-base 向量化 → BGE-M3 工具检索器                            │
│     │   每个工具: name + description + usage_scenarios → 向量          │
│     │   用户意图 → 向量 → Redis HNSW 语义搜索 → top-K 工具             │
│     ├── 安全检查移除 blocked 工具                                       │
│     └── 结果写入 state._active_tools (约 8-12 个)                       │
│                                                                        │
│  ③ AgentTraceMiddleware  [middleware/trace.py]                         │
│     ├── 首次调用: 初始化 token 预算 (_trace_token_budget_remaining)     │
│     ├── 每步: 递减预算 + 记录 _trace_records                           │
│     └── 预算耗尽 → 注入 SystemMessage 提醒                             │
│                                                                        │
│  ④ LoopDefenseMiddleware  [middleware/loop_defense.py]                 │
│     ├── _step_count += 1                                               │
│     ├── 步数检查: ≥ 50 → 温和提醒 / ≥ 60 → 强制终止                    │
│     ├── 哈希去重: (tool_name, args_hash) 连续≥3 → stuck_level += 1    │
│     └── 模式匹配: 文本/工具模式检测                                     │
│                                                                        │
│                          ↓                                             │
│                   [LLM 推理]                                            │
│                          ↓                                             │
└────────────────────────────────────────────────────────────────────────┘

┌─ Phase 2: after_model（反向执行）──────────────────────────────────────┐
│  注册顺序: [..., HITL, SafetyPreFilter, ToolGuard, Emotion]            │
│  反向执行: Emotion → ToolGuard → SafetyPreFilter → HITL → ...          │
│                                                                        │
│  ⑤ EmotionMiddleware  [middleware/emotion.py]                          │
│     ├── 解析 AI 回复文本 → LLM 情感分类                                │
│     ├── emotion_rules.py 规则匹配                                      │
│     └── 写入 state["emotion"] → SSE 事件 → 前端选贴纸动画              │
│                                                                        │
│  ⑥ ToolGuardMiddleware  [middleware/tool_guard.py]                     │
│     ├── 对每个 tool_call 执行 Pydantic 二次校验                         │
│     ├── Schema 检查: 类型/范围/必填字段                                 │
│     ├── 路径参数: 安全检查 (路径穿越/黑名单)                             │
│     └── 校验失败 → 注入 error ToolMessage (LLM 修正)                    │
│                                                                        │
│  ⑦ SafetyPreFilterMiddleware  [middleware/safety_filter.py]            │
│     ├── 查询 TOOL_RISK 表                                              │
│     ├── blocked 级 → 硬拦截: 注入 error ToolMessage                    │
│     └── confirm/auto 级 → 原样放行                                     │
│                                                                        │
│  ⑧ HumanInTheLoopMiddleware (官方)                                     │
│     ├── 查询 interrupt_on[tool_name]                                   │
│     ├── True → interrupt() → 暂停执行 → 等待 approve/edit/reject       │
│     └── False → 直接放行                                               │
│                                                                        │
│  ⑨ ErrorRecoveryMiddleware  [middleware/error_recovery.py]             │
│     ├── 检测本轮是否有工具执行错误                                       │
│     ├── 构建结构化错误反馈 {error_type, tool, message, suggestion}      │
│     └── 注入 SystemMessage → LLM 收到错误反馈 → 制定修正策略            │
│                                                                        │
│  ⑩ LoopDefenseMiddleware (after_model 阶段)                            │
│     ├── 记录本轮执行结果                                                │
│     ├── 更新哈希去重集合                                                │
│     └── 更新语义相似度跟踪                                              │
│                                                                        │
└────────────────────────────────────────────────────────────────────────┘

┌─ Phase 3: wrap_tool_call（嵌套包装）───────────────────────────────────┐
│  嵌套结构（括号=内层先执行):                                             │
│    AgentTrace( LoopDefense( ErrorRecovery( ToolGuard( handler ) ) ) )  │
│                                                                        │
│  ToolGuard:  最后一次参数快照校验                                       │
│  ErrorRecovery: 捕获工具异常 → 构建修复反馈 → 返回给 LLM                 │
│  LoopDefense: 记录耗时 + 输出哈希 + 模式匹配                             │
│  AgentTrace:  记录工具名 + 耗时 + token 消耗                            │
└────────────────────────────────────────────────────────────────────────┘

┌─ Phase 4: after_agent（Agent 完成一轮后）──────────────────────────────┐
│  SummaryMiddleware.after_agent():                                       │
│    → 保存本轮摘要到 InMemoryStore                                       │
│    → 跨 thread 共享 (进程级)                                            │
└────────────────────────────────────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
                        中间件链一次完整执行结束 — 返回 Phase 1
═══════════════════════════════════════════════════════════════════════════════
```

---

## 7. 全流程详解三：RAG 查询 — 6 节点增强流水线

```
═══════════════════════════════════════════════════════════════════════════════
query_knowledge_base 工具 → rag_graph 子图 (6 节点) → 结构化回答
═══════════════════════════════════════════════════════════════════════════════

代码入口: [graphs/rag_graph.py]

用户问题: "项目文档里的部署步骤是什么？"
  │
  ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 1: analyze_query     [node/rag_query/rewrite_query.py] │
│                                                              │
│ ① 查询类型分类: precise（精确查找）                            │
│ ② 关键词提取: ["部署", "步骤", "项目文档"]                    │
│ ③ step-back 抽象: "部署配置有哪些？"（扩大检索面）             │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 2: hyde              [node/rag_query/hyde.py]           │
│                                                              │
│ 动态触发策略:                                                 │
│   precise 长查询 → 跳过 HyDE（不需要假设文档桥接）             │
│   短查询/关键词 → LLM 生成假设答案 → 用假设答案做稠密检索锚点   │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 3: retrieve           [node/rag_query/retrieve.py]      │
│          ★ 核心: rag/retriever.py                             │
│                                                              │
│ 自适应查询分类 → 确定融合权重:                                  │
│   precise: dense=0.20, sparse=0.80                           │
│                                                              │
│ 稠密检索 (Redis HNSW):                                       │
│   查询向量化 (m3e-base, 768维) → HNSW 近似最近邻 → 20 候选    │
│                                                              │
│ 稀疏检索 (PostgreSQL tsquery):                               │
│   tsquery: '部署 & 步骤 & 项目 & 文档'                        │
│   → ts_rank 相关性评分 (GIN 索引) → 20 候选                   │
│                                                              │
│ 加权 RRF 融合 (k=60):                                        │
│   RRF = Σ w_i / (k + rank_i)                                 │
│   → Top-15 候选 chunk                                        │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 4: rerank             [node/rag_query/rerank.py]        │
│          ★ 核心: rag/reranker.py (v2 动态阈值)                │
│                                                              │
│ ① Cross-Encoder (BGE-Reranker-v2-m3) 对 15 候选打分          │
│                                                              │
│ ② ★ v2 动态阈值选择:                                         │
│    max_score = 0.92                                          │
│    threshold = 0.92 × 0.5 = 0.46                            │
│    selected = 所有 score ≥ 0.46 的 chunk → 7 个通过          │
│                                                              │
│ ③ 兜底逻辑:                                                  │
│    if len(selected) < min_k(3) → 取 top 3                    │
│    if len(selected) > max_k(12) → 截断至 12                  │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 5: compress           [node/rag_query/compress.py]      │
│          ★ 核心: rag/compressor.py                            │
│                                                              │
│ ① 语义去重 (SequenceMatcher):                                │
│    相邻 chunk 相似度 > 0.85 → 删除重复                        │
│                                                              │
│ ② 分数感知截断:                                               │
│    按 rerank_score 降序 → 累加 token 数                      │
│    → 达到 4000 token 预算时截断                               │
│    优先保留高分 chunk                                         │
│                                                              │
│ ③ 来源标注:                                                  │
│    "【来源: 项目部署文档.md, 第3章】"                          │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 6: generate_rag       [node/rag_query/generate_rag.py]  │
│                                                              │
│ LLM 生成结构化回答:                                           │
│   ## 回答                                                    │
│   部署步骤如下: ...                                           │
│                                                              │
│   ## 来源                                                    │
│   - 项目部署文档.md, 第3章                                    │
│   - README.md, 快速开始部分                                   │
└──────────────────────────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
                    RAG 查询完成 — 6 节点耗时约 1-2 秒
═══════════════════════════════════════════════════════════════════════════════
```

**策略对照：**

| 策略 | 解决的问题 | 参照 |
|------|-----------|------|
| **查询分析**（分类+拆解+关键词） | 口语→精确检索词，复合→子查询链 | Google Query Understanding |
| **自适应查询分类** | 语义型/精确型需要不同的融合权重 | Elasticsearch 混合搜索 |
| **RRF 融合** | 稠密/稀疏分数量纲不同 | Elasticsearch 8.x / Vespa |
| **HyDE** | 短查询与长文档的向量空间鸿沟 | Gao et al. 2022 |
| **动态阈值重排序（v2）** | 固定 top-k 太小浪费/太大噪音 | Cross-Encoder + 自适应阈值 |
| **语义去重** | 重叠分块导致近似重复 | Anthropic Contextual RAG |
| **分数感知截断** | 简单截断丢掉高分 chunk | LLMLingua |

---

## 8. 全流程详解四：RAG 摄入 — 8 节点处理流水线

```
═══════════════════════════════════════════════════════════════════════════════
ingest_documents 工具 → rag_ingest_graph 子图 (8 节点) → 文档可检索
═══════════════════════════════════════════════════════════════════════════════

代码入口: [graphs/rag_ingest_graph.py]

文件输入: PDF / Word / Markdown / TXT / URL / 图片
  │
  ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 1: parse       [node/rag_ingest/parse_doc.py]          │
│          ★ 核心: rag/parser.py                                │
│                                                              │
│ 引擎选择 (按扩展名):                                          │
│   .pdf  → PyMuPDF(主) + pdfplumber(表格)                     │
│           文本<50字 → 渲染为图像 → OCR(扫描版回退)            │
│   .docx → python-docx                                        │
│   .md   → UTF-8 直接读取                                     │
│   .txt  → 自动编码检测 (UTF-8/GBK/Latin-1)                   │
│   URL   → httpx 异步抓取 + html2text 转 Markdown              │
│   图片  → OCR 直接提取                                       │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 2: preprocess  [node/rag_ingest/preprocess_doc.py]     │
│          ★ 核心: rag/preprocessor.py (九步清洗管道)           │
│                                                              │
│ ① 控制字符过滤 (保留换行/制表符)                               │
│ ② 多余空行合并 (3+ → 2)                                      │
│ ③ 引用标记去除 ("> " 开头行)                                  │
│ ④ 页眉页脚清除 (重复的短行模式)                                │
│ ⑤ 页码去除                                                   │
│ ⑥ 噪声字符清理                                               │
│ ⑦ 断行修复 (句中断行合并为一行)                                │
│ ⑧ 空白段清理                                                 │
│ ⑨ 全角半角统一                                               │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 3: chunk       [node/rag_ingest/chunk_doc.py]          │
│          ★ 核心: rag/chunker.py                               │
│                                                              │
│ 策略: 在空行（段落边界）处切分                                  │
│ 代码块识别: ``` 标记区域保持完整 + 自动标记语言               │
│ 目标大小: ~512 tokens/chunk                                  │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 4: overlap     [node/rag_ingest/overlap_chunk.py]      │
│                                                              │
│ 语义重叠注入:                                                 │
│   相邻块在语义边界处注入 10-20% 重叠窗口 (~64-128 tokens)      │
│   不是机械固定字符数 → 在段落边界前截取                         │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 5: enrich      [node/rag_ingest/enrich_chunk.py]       │
│                                                              │
│ 五维元数据增强:                                               │
│ ① 结构位置: 第几章/第几节/页码                                 │
│ ② 章节路径: 父章节→子章节 层级                                │
│ ③ 相邻上下文: 前后 chunk 的摘要                               │
│ ④ 关键词: LLM 提取 3-5 个                                    │
│ ⑤ 文档上下文: 文件名/创建时间/类型                             │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 6: validate    [node/rag_ingest/validate_chunk.py]     │
│                                                              │
│ 六维质量过滤:                                                 │
│ ① 空块: 直接剔除                                              │
│ ② 最短长度: < 20 字符 → 剔除                                 │
│ ③ 噪声比例: > 50% 特殊字符 → 剔除                            │
│ ④ 语义断裂: 句子中间截断 → 标记                               │
│ ⑤ 近似重复: 与前块相似度 > 0.9 → 剔除                         │
│ ⑥ 超长截断: > 2000 tokens → 截断                             │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 7: embed       [node/rag_ingest/embed_chunk.py]        │
│                                                              │
│ 模型: moka-ai/m3e-base (768维, ~400MB, 惰性加载)             │
│ 执行: asyncio.to_thread → 线程池卸载 (避免阻塞事件循环)        │
│ 批量: 32 chunks/batch                                        │
│ 离线优先: local_files_only=True (已缓存时跳过网络)            │
└──────────────────────┬───────────────────────────────────────┘
                       ▼
┌──────────────────────────────────────────────────────────────┐
│ Node 8: store       [node/rag_ingest/store_chunk.py]        │
│          ★ 核心: rag/store.py (双写 + 冷热分层)               │
│                                                              │
│ Redis HNSW (稠密热缓存):                                      │
│   key: chunk:{doc_id}:{chunk_idx}                            │
│   vector: [768 float32]                                      │
│   metadata: {text, source, chapter, ...}                     │
│                                                              │
│ PostgreSQL pgvector (持久化):                                 │
│   INSERT INTO chunks                                         │
│   ON CONFLICT (doc_id, chunk_idx) DO UPDATE                  │
│                                                              │
│ PostgreSQL tsvector (稀疏检索):                               │
│   自动从 text 列生成 → GIN 索引加速                           │
│                                                              │
│ 去重: MD5 文件哈希前 16 位 → 幂等导入                         │
│ 容错: 多文件时单文件失败不阻塞                                 │
└──────────────────────────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
               文档摄入完成 — 冷热分层存储，已可用于 RAG 查询
═══════════════════════════════════════════════════════════════════════════════
```

**设计要点：**

| 方面 | 策略 | 说明 |
|------|------|------|
| **解析** | 多引擎 + OCR 回退 | PyMuPDF 文本<50字→渲染为图像→OCR |
| **预处理** | 九步清洗管道 | 控制字符/空行/引用/页码/页眉/页脚/噪声/断行/全角 |
| **分块** | 语义边界 + 段落切分 | 代码块保持完整 |
| **重叠** | 语义边界注入 10-20% | 非机械固定字符数 |
| **丰富** | 五维元数据 | 结构位置 + 章节路径 + 上下文 + 关键词 + 文档信息 |
| **校验** | 六维质量评分 | 空/短/噪/断/重/长 |
| **向量化** | 惰性加载 + 线程池 | m3e-base（768维，~400MB） |
| **存储** | Redis + PostgreSQL 双写 | HNSW 毫秒检索 + pgvector 持久化 + tsquery 稀疏 |
| **去重** | 文件哈希幂等导入 | MD5 前 16 位，重复自动跳过 |
| **容错** | 单文件失败不阻塞 | 全部失败才终止 |

---

## 9. 全流程详解五：安全沙箱 — 三级防护体系

```
═══════════════════════════════════════════════════════════════════════════════
SafetyGuard — 工具调用经过三级防护 [safety.py]
═══════════════════════════════════════════════════════════════════════════════

┌─ 第一级: classify() — 风险分级 ────────────────────────────────────────┐
│                                                                         │
│ 输入: 工具名称                                                          │
│ 查询: TOOL_RISK 表  [safety.py / tools/definitions.py]                 │
│                                                                         │
│  ┌─────────────┬──────────────────────────────────────────┐            │
│  │ auto        │ 只读/无害操作                              │            │
│  │             │ read_file, list_directory, search_files   │            │
│  │             │ screenshot, get_system_info, read_clip..  │            │
│  │             │ find_window, search_knowledge_base        │            │
│  ├─────────────┼──────────────────────────────────────────┤            │
│  │ confirm     │ 写操作/联网/高风险                          │            │
│  │             │ write_file, delete_file, create_directory │            │
│  │             │ move_file, run_shell, keyboard_type       │            │
│  │             │ mouse_click, open_application             │            │
│  │             │ write_clipboard, web_search, web_fetch    │            │
│  ├─────────────┼──────────────────────────────────────────┤            │
│  │ blocked     │ 系统破坏性操作 (直接拒绝)                    │            │
│  │             │ rm -rf /, format, shutdown, chmod 777,    │            │
│  │             │ fork bomb, 系统目录写入, SSH/AppData访问   │            │
│  └─────────────┴──────────────────────────────────────────┘            │
└─────────────────────────────────────────────────────────────────────────┘
                          ↓
┌─ 第二级: validate() — 参数安全校验 ─────────────────────────────────────┐
│                                                                         │
│ ① 路径穿越检测:                                                         │
│    regex: \.\.\/ | \.\.\\                                              │
│    绝对路径 + 相对路径拼接后是否逃逸                                      │
│                                                                         │
│ ② 路径黑名单 (Path Blacklist):                                          │
│    C:/Windows, C:/Windows/System32                                     │
│    C:/Program Files, C:/Program Files (x86)                            │
│    /System, /etc, /boot                                                │
│    .ssh, .gnupg                                                        │
│    AppData/Roaming, AppData/Local                                      │
│                                                                         │
│ ③ 命令黑名单 (Command Blacklist):                                       │
│    正则: rm\s+-rf\s+/, format\s, shutdown, reboot                     │
│          chmod\s+777\s+/, :(){ :|:& };:, del /f /s                    │
│          diskpart, reg\s+delete, >\s*/dev/sda                         │
└─────────────────────────────────────────────────────────────────────────┘
                          ↓
┌─ 第三级: 运行时限制 ────────────────────────────────────────────────────┐
│                                                                         │
│ Shell 超时:     30 秒                                                   │
│ 文件读取上限:    50 MB                                                   │
│ 网页抓取超时:    15 秒                                                   │
│ 按键间隔:       20 ms (keyboard_type)                                   │
│ 搜索结果上限:    5 条 (web_search)                                       │
│ 网页内容截断:    5000 字符 (web_fetch)                                   │
│ FAILSAFE 保护:   pyautogui.FAILSAFE = True (鼠标移到角落中止)            │
└─────────────────────────────────────────────────────────────────────────┘

执行流程:

  LLM 输出 tool_calls
    │
    ▼
  SafetyPreFilterMiddleware (after_model)
    │
    ├── classify(tool) == "blocked"
    │     → 注入 error ToolMessage("⛔ 此操作被安全策略阻止")
    │     → LLM 收到错误 → 不执行 → 寻找替代方案
    │
    ├── classify(tool) == "confirm"
    │     → SafetyPreFilter 放行
    │     → HumanInTheLoopMiddleware → interrupt() → 等待用户审批
    │     → approve → validate(params) → 执行
    │     → reject  → 注入拒绝 ToolMessage
    │
    └── classify(tool) == "auto"
          → validate(params) → 直接执行
```

---

## 10. 全流程详解六：死循环治理 + 自愈修复

```
═══════════════════════════════════════════════════════════════════════════════
LoopDefenseMiddleware — 四道防线逐级拦截 [middleware/loop_defense.py]
═══════════════════════════════════════════════════════════════════════════════

[防线 1] 步数预算 (Step Budget)
────────────────────────────────
  _step_count 每步 before_model 递增

   0 ──────────────────────────────────────▶ 50 ──────▶ 60
   正常执行                                    温和提醒    强制终止
                                               │           │
                                               ▼           ▼
                                        "已达到最大步数  抛出异常
                                         限制，请总结     结束本轮
                                         当前结果"
[防线 2] 哈希去重 (Action Hash Dedup)
─────────────────────────────────────
  每步: hash = MD5(tool_name, sorted(tool_args))
  → 存入 _action_hashes 列表
  → 同一 hash 连续出现 ≥ 3 次:
      stuck_level += 1
      注入 "你似乎重复执行了相同操作，请尝试不同的方法"

[防线 3] 语义相似度检测 (Semantic Similarity)
─────────────────────────────────────────────
  连续 LLM 回复的语义向量比较 (m3e-base)
  → 连续 3 步余弦相似度 > 0.9:
      stuck_level += 1
      注入 "你的策略没有实质变化，请重新思考问题"

[防线 4] 错误模式匹配 (Pattern Matching)
────────────────────────────────────────
  正则匹配 LLM 输出:
    /(I'?m\s+)?sorry/i | /我(无法|不能|做不到)/
    /抱歉|对不起|不好意思/
  → 连续出现 ≥ 3 次:
      stuck_level += 1
      注入 "请停止重复相同内容，尝试用具体工具解决问题"

[分级干预] 根据 stuck_level
───────────────────────────────
  stuck_level 0: 正常
  stuck_level 1: 温和提醒 → "请尝试不同的方法"
  stuck_level 2: 强烈建议 → "你必须改变策略"
  stuck_level 3: 注入 Few-shot 纠正示例 + 更多上下文
  stuck_level 4: ★ 强制回滚 → 恢复到上次成功状态 + 更换工具组合


═══════════════════════════════════════════════════════════════════════════════
ErrorRecoveryMiddleware — 错误回传闭环 [middleware/error_recovery.py]
═══════════════════════════════════════════════════════════════════════════════

工具执行返回错误:
  → 构建结构化错误反馈:

    {
      "error_type": "ToolExecutionError",
      "tool": "write_file",
      "message": "Permission denied: C:/Windows/System32/test.txt",
      "suggestion": "该路径受系统保护，请选择用户目录下的路径"
    }

  → 注入 SystemMessage
  → LLM 收到反馈 → 分析原因 → 修正参数 → 重新调用

  常见错误类型:
    PermissionError    → 建议更换路径
    FileNotFoundError  → 建议先用 list_directory 确认
    TimeoutError       → 建议拆分操作或减少范围
    ValidationError    → 建议检查参数类型/范围
    BlockedError       → 此操作被安全策略阻止，请用替代方案
```

---

## 11. 全流程详解七：HITL 人机审批

```
═══════════════════════════════════════════════════════════════════════════════
HumanInTheLoopMiddleware — 官方 HITL 审批流程
═══════════════════════════════════════════════════════════════════════════════

代码位置: [graphs/agent_graph.py:346-349]
          _build_interrupt_on() [agent_graph.py:206-228]

[Step 1] 配置构建
──────────────────
_build_interrupt_on(tools):

  for tool_name, risk in TOOL_RISK.items():
    risk == "auto"    → interrupt_on[tool] = False  直接放行
    risk == "confirm" → interrupt_on[tool] = True   触发中断
    risk == "blocked" → interrupt_on[tool] = False  由 SafetyPreFilter 前置阻断

  动态工具 (MCP):
    不在 TOOL_RISK 白名单 → 默认 True = 需要审批（保守策略）

[Step 2] 中断触发
──────────────────
after_model 阶段 → HITL 检查:
  interrupt_on["delete_file"] == True
  → interrupt()  # LangGraph 官方中断机制

[Step 3] SSE 推送
──────────────────
LangGraph Server → SSE event:
  event: interrupt
  data: {
    "id": "approve-550e8400-...",
    "name": "delete_file",
    "value": {"path": "C:/Users/xxx/Desktop/temp.txt"}
  }

[Step 4] 用户决策
──────────────────
前端显示审批栏 → 用户选择:

  批准 (approve):
    → POST /runs/stream with command.resume = "approved"
    → 工具继续执行

  编辑 (edit):
    → 修改参数后 POST command.resume with modified args
    → 以新参数执行

  拒绝 (reject):
    → POST /runs/stream with command.resume = null
    → 注入拒绝 ToolMessage
    → LLM 体面解释 + 尝试替代方案

[Step 5] 执行恢复
──────────────────
Agent 端收到 resume:
  if approved:
    ToolNode 执行工具 → 返回结果
  else:
    注入 ToolMessage(content="用户拒绝执行此操作")
    → LLM: "好的，主人取消了删除操作。是否需要其他帮助？"

═══════════════════════════════════════════════════════════════════════════════
```

---

## 12. 全流程详解八：执行模式子图

```
═══════════════════════════════════════════════════════════════════════════════
4 种执行模式 — 作为子图工具在 agent_graph 中使用
═══════════════════════════════════════════════════════════════════════════════

代码位置: [modes/]

┌─ react ───────────────────────────────────────────────────────────────┐
│ modes/react.py  →  langgraph.json: react_agent                        │
│                                                                        │
│ 标准 ReAct 循环:                                                       │
│                                                                        │
│   ┌──────────┐     ┌──────────┐     ┌──────────┐                      │
│   │  think   │ ──▶ │   act    │ ──▶ │ observe  │ ──▶ 循环或完成       │
│   │ (LLM推理) │     │ (调工具)  │     │ (看结果)  │                      │
│   └──────────┘     └──────────┘     └──────────┘                      │
│                                                                        │
│   适用: 通用任务、简单工具调用                                          │
└────────────────────────────────────────────────────────────────────────┘

┌─ reflect ─────────────────────────────────────────────────────────────┐
│ modes/reflect.py  →  langgraph.json: reflect_agent                    │
│                                                                        │
│ 自我审查流程 (最多 2 次修正):                                           │
│                                                                        │
│   ┌──────────┐     ┌──────────┐     ┌──────────┐                      │
│   │  执行    │ ──▶ │ 自我审查  │ ──▶ │  修正    │ ──▶ 合格则输出       │
│   │ (完成任务) │     │ 正确性    │     │ (改进)   │     不合格则再审     │
│   │           │     │ 安全性    │     │          │                      │
│   │           │     │ 完整性    │     │          │                      │
│   │           │     │ 风格     │     │          │                      │
│   └──────────┘     └──────────┘     └──────────┘                      │
│                                                                        │
│   适用: 代码生成、文档编写、配置文件修改等对质量有要求的任务               │
└────────────────────────────────────────────────────────────────────────┘

┌─ orchestrator ─────────────────────────────────────────────────────────┐
│ modes/orchestrator.py  →  langgraph.json: orchestrator_agent           │
│                                                                        │
│ 任务编排流程:                                                           │
│                                                                        │
│   ┌──────────┐     ┌──────────┐     ┌──────────┐     ┌──────────┐    │
│   │ 规划分析  │ ──▶ │ 拆解任务  │ ──▶ │ 依次执行  │ ──▶ │ 综合汇总  │    │
│   │ (理解意图) │     │ (≤5子任务) │     │ (每步验证) │     │ (结构化报告) │    │
│   └──────────┘     └──────────┘     └──────────┘     └──────────┘    │
│                                                                        │
│   适用: 多步骤有依赖的复杂任务（如"清理桌面+分类文件+生成报告"）          │
└────────────────────────────────────────────────────────────────────────┘

┌─ supervisor ───────────────────────────────────────────────────────────┐
│ modes/supervisor.py  →  langgraph.json: supervisor_agent               │
│                                                                        │
│ 专家分配流程:                                                           │
│                                                                        │
│                      ┌──────────┐                                      │
│                      │  主管    │                                      │
│                      │ (分析任务)│                                      │
│                      └────┬─────┘                                      │
│          ┌────────────────┼────────────────┐                           │
│          ▼                ▼                ▼                           │
│   ┌──────────┐    ┌──────────┐     ┌──────────┐                       │
│   │  coder   │    │ analyst  │     │  tester  │  ...                  │
│   │ (写代码)  │    │ (分析数据)│     │ (测试验证)│                       │
│   └────┬─────┘    └────┬─────┘     └────┬─────┘                       │
│        └───────────────┼────────────────┘                              │
│                        ▼                                               │
│                 ┌──────────┐                                           │
│                 │ 综合输出  │                                           │
│                 └──────────┘                                           │
│                                                                        │
│   适用: 跨领域复杂任务（需要代码+分析+测试+运维多视角）                    │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 13. 关键模块

### agent_graph.py — 统一 Agent 入口

[`graphs/agent_graph.py`](src/agent/graphs/agent_graph.py)

```python
from langchain.agents import create_agent
from src.agent.common.llm import model
from src.agent.state import AniPetState
from src.agent.common.context import ContextSchema

agent_graph = create_agent(
    model=model,
    tools=_collect_all_tools(),         # 25 个工具（19 原子 + 5 子图 + 1 MCP管理）
    system_prompt=_build_system_prompt(), # 猫娘人格 + CoT + Few-shot
    state_schema=AniPetState,
    context_schema=ContextSchema,
    middleware=[
        SummaryMiddleware(),             # 上下文管理：对话摘要 + Store 持久化
        ToolRetrievalMiddleware(),       # RAG 工具检索 + 动态注入 + MCP 执行（3 钩子）
        AgentTraceMiddleware(),          # Token 预算 + 消耗记录 + 工具计时
        LoopDefenseMiddleware(),         # 死循环治理三道防线
        ErrorRecoveryMiddleware(),       # 错误回传闭环 + 状态反思
        HumanInTheLoopMiddleware(        # 官方 HITL: confirm 工具 → interrupt()
            interrupt_on=_build_interrupt_on(tools),
        ),
        SafetyPreFilterMiddleware(),     # 前置阻断: blocked 工具硬拦截
        ToolGuardMiddleware(),           # Pydantic 参数二次校验（wrap_tool_call）
        EmotionMiddleware(),             # 情感解析: AI 回复 → emotion 标签
    ],
)
```

### Agent 系统提示词

[`graphs/agent_graph.py:58-173`](src/agent/graphs/agent_graph.py#L58-L173)

融合四个关键要素：
- **猫娘人格**：清雅温润、短句留白、中文为主、禁用表情符号和颜文字
- **CoT 强制规则**：调用任何工具前必须输出 2-4 句思考，先想后做，禁止只描述不执行
- **Few-shot 示例**：5 正确 + 3 错误对照（特别强调 write_file 能创建文件、不要用 run_shell 替代专用工具）
- **行为准则**：普通聊天直接回复、高风险操作确认、错误修正重试

### common/llm.py — LLM 与嵌入模型

[`common/llm.py`](src/agent/common/llm.py)

```python
# 主 LLM（DeepSeek Chat，temperature=0.3）
model = ChatDeepSeek(
    model="deepseek-chat",
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
    temperature=0.3,  # 适度随机性，避免"只描述不调用工具"的模式
)

# 嵌入模型（m3e-base，768 维，惰性加载 ~400MB，中文优化）
# 通过 load_sentence_transformer() 与 reranker 共享离线优先加载逻辑
def get_embedding_model():
    return load_sentence_transformer(
        os.getenv("EMBEDDING_MODEL", "m3e-base"),
        "SentenceTransformer",
    )
```

### state/agent.py — AniPetState

[`state/agent.py`](src/agent/state/agent.py)

继承 `langchain.agents.AgentState`，扩展宠物专属字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `messages` | `list[AnyMessage]` | 对话消息（AgentState 自带，add_messages reducer） |
| `pet_name` | `NotRequired[str]` | 宠物名称（如 "小麦"、"小咪"） |
| `pet_mood` | `NotRequired[str]` | 当前情绪（happy/sleepy 等） |
| `emotion` | `NotRequired[EmotionType]` | 情感标签（EmotionMiddleware 解析后设置 → 前端选贴纸） |
| `summary` | `NotRequired[str]` | 对话摘要（SummaryMiddleware 自动管理） |
| `pending_approval` | `NotRequired[bool]` | 是否等待用户审批 |
| `approval_id` | `NotRequired[str]` | 审批关联的工具名 |
| `approval_tool` | `NotRequired[dict]` | 待审批的工具调用详情 |
| `_step_count` | `NotRequired[int]` | 步数计数（死循环治理） |
| `_stuck_level` | `NotRequired[int]` | 卡死等级 0-4（死循环治理） |
| `_trace_records` | `NotRequired[list]` | 每轮 trace 记录（AgentTraceMiddleware） |
| `_trace_token_budget_remaining` | `NotRequired[int]` | 会话级剩余 token 预算（默认 100k） |
| `_active_tools` | `NotRequired[list]` | 当前轮次筛选后的活跃工具列表 |

### rag/ — RAG 基础设施层

| 模块 | 功能 | 技术 |
|------|------|------|
| `parser.py` | 文档解析 | PyMuPDF, pdfplumber, python-docx, OCR(扫描页回退), httpx+html2text(URL) |
| `preprocessor.py` | 预处理去噪 | 九步管道：控制字符/空行/引用/页码/页眉/页脚/噪声字符/断行修复/空白段 |
| `chunker.py` | 语义分块 | 空行边界 + 128 token 重叠窗口 + 代码块检测 + 语言自动标记 |
| `retriever.py` | 混合检索 | 自适应查询分类 + 加权 RRF 排名融合（dense + sparse + multi-query + HyDE + step-back） |
| `reranker.py` | 动态阈值重排序 | Cross-Encoder(BGE-Reranker-v2-m3) + max_score×threshold 动态选择 + min_k 兜底 |
| `compressor.py` | 上下文压缩 | 语义去重(SequenceMatcher) + 分数感知截断 + 来源标注 |
| `store.py` | 向量存储 | Redis HNSW(稠密热缓存) + PostgreSQL pgvector(向量持久化) + tsquery(稀疏检索)，冷热分层 |
| `ocr.py` | 图片 OCR | 扫描页文本提取降级方案 |

### 动态阈值重排序（v2 新特性）

传统的 RAG 重排序使用固定 `top_k`（如 top-8），存在两难困境：
- k 太小 → 优质查询浪费上下文窗口空间
- k 太大 → 劣质查询引入无关噪音

v2 版本采用**动态分数阈值**策略：

```
max_score = 排序后第一个 chunk 的 Cross-Encoder 分数
threshold = max_score × score_threshold (默认 0.5)
selected = 所有 rerank_score ≥ threshold 的 chunk

if len(selected) < min_k(3)  → 取 top min_k（兜底）
if len(selected) > max_k(12) → 截断至 max_k（上限）
```

### safety.py — 安全沙箱

[`safety.py`](src/agent/safety.py)

`SafetyGuard` 提供三级防护：

- **classify()**：`auto` / `confirm` / `blocked` 分级
- **validate()**：路径穿越检测 + 危险命令正则匹配 + 路径黑名单
- **运行时限制**：Shell 30s 超时、文件读取 50MB 上限

### skills/ — 技能系统

[`skills/`](src/agent/skills/)

预设的多步骤 Agent 工作流，当前内置 `file_cleanup`（扫描→列出→删除→汇总）。

```python
from src.agent.skills.registry import register, SkillDef, SkillStep

register(SkillDef(
    name="my_skill",
    description="技能描述",
    keywords=["关键词"],
    steps=[
        SkillStep(prompt="第一步提示词...", tools=["tool1"], max_turns=3),
        SkillStep(prompt="第二步提示词...", tools=["tool2"], max_turns=5),
    ],
))
```

### mcp/ — MCP 集成

[`mcp/`](src/agent/mcp/)

通过 Model Context Protocol 动态发现外部工具：

- **声明式配置**：`mcp_servers.json` 配置，兼容 Claude Desktop 格式
- **动态注入**：MCP 工具不编译进图，由 `ToolRetrievalMiddleware.awrap_model_call` 每请求动态注入
- **RAG 平权**：MCP 工具描述纳入 RAG 检索索引，与原生工具享受同等的智能筛选
- **中间件执行**：`awrap_tool_call` 拦截 `mcp__*` 调用 → MCP adapter 执行
- **命名隔离**：`mcp__<server>__<tool>` 格式
- **优雅降级**：MCP Server 不可用时仅跳过其工具，不影响原生工具和 Agent 启动
- **热重载**：前端触发 `reload_mcp_tools` 工具 → 清缓存 + 重连 → 下次请求生效
- **默认拒绝原则**：不在 TOOL_RISK 白名单中的 MCP 工具默认需要用户确认

---

## 14. 项目结构

```
agent/
├── langgraph.json                # LangGraph CLI 入口（7 个图映射）
├── pyproject.toml                # Python 项目配置 + 依赖
├── .env / .env.example           # 环境变量
├── mcp_servers.json              # MCP Server 配置
├── data/
│   └── phrases.json              # 宠物空闲喊话语料库
├── src/agent/
│   ├── __init__.py               # 导出: agent_graph, AniPetState
│   ├── agent_graph.py            # ★ 统一 Agent（create_agent 主入口）
│   ├── rag_graph.py              # RAG 查询子图（6 节点流水线）
│   ├── rag_ingest_graph.py       # RAG 文档摄入子图（8 节点流水线）
│   ├── safety.py                 # SafetyGuard 安全沙箱（三级防护）
│   │
│   ├── common/
│   │   ├── llm.py                # DeepSeek LLM + m3e-base 嵌入模型 + CrossEncoder 加载
│   │   └── context.py            # ContextSchema (user_id, pet_name)
│   │
│   ├── state/
│   │   ├── __init__.py           # 导出: AniPetState, RAGState, RAGIngestState
│   │   ├── agent.py              # AniPetState（继承 AgentState + 宠物/情感/审批/追踪字段）
│   │   ├── rag.py                # RAGState + RAGIngestState
│   │   └── task.py               # TaskState + TaskUpdate（执行模式子图使用）
│   │
│   ├── middleware/
│   │   ├── __init__.py           # 全部中间件导出
│   │   ├── tool_retrieval.py     # 第 2 层: RAG 工具语义检索 + 筛选（before_model）
│   │   ├── tool_guard.py         # 第 3 层: Pydantic 参数二次校验（wrap_tool_call）
│   │   ├── safety_filter.py      # 前置阻断: blocked 工具硬拦截（after_model）
│   │   ├── error_recovery.py     # 第 4 层: 错误回传 + 状态反思
│   │   ├── loop_defense.py       # 死循环治理三道防线
│   │   ├── summary.py            # 对话摘要 + Store 持久化（before_model + after_agent）
│   │   ├── trace.py              # AgentTrace: Token 预算 + 消耗记录 + 工具计时
│   │   └── emotion.py            # 情感解析: AI 回复 → 情感标签 → 前端贴纸
│   │
│   ├── tools/
│   │   ├── __init__.py           # 工具包导出
│   │   ├── definitions.py        # ★ 第 1 层: 24 个工具元数据注册中心
│   │   ├── schemas.py            # ★ 第 1 层: 增强 JSON Schema 生成
│   │   ├── retriever.py          # ★ 第 2 层: BGE-M3 工具语义检索器
│   │   ├── collection.py         # 工具收集（ALL_TOOLS + 按名查找）
│   │   ├── registry.py           # 统一执行入口 execute_tool()
│   │   ├── subgraph.py           # 子图包装工具（5 个子图 → BaseTool）
│   │   ├── files.py              # 文件操作（7 个工具）
│   │   ├── shell.py              # Shell 命令执行
│   │   ├── desktop.py            # 桌面自动化（截图/键盘/鼠标）
│   │   ├── system.py             # 系统操作（5 个工具）
│   │   ├── web.py                # 网络操作（搜索/抓取）
│   │   └── rag.py                # 知识库检索（混合检索 + 动态阈值重排序 + 压缩）
│   │
│   ├── modes/
│   │   ├── __init__.py
│   │   ├── react.py              # ReAct 标准模式
│   │   ├── reflect.py            # 自我审查 + 修正（最多 2 次）
│   │   ├── orchestrator.py       # 任务规划 → 子任务 → 综合
│   │   ├── supervisor.py         # 主管 → 专家 → 综合
│   │   └── chain.py              # 链式调用公共节点
│   │
│   ├── rag/
│   │   ├── __init__.py
│   │   ├── parser.py             # 文档解析（PyMuPDF/pdfplumber/python-docx/httpx+html2text）
│   │   ├── preprocessor.py       # 预处理去噪（九步清洗管道）
│   │   ├── chunker.py            # 语义分块（段落边界 + 128 token 重叠 + 代码块识别）
│   │   ├── retriever.py          # ★ 混合检索：RRF 融合 + 自适应查询分类 + HyDE + multi-query
│   │   ├── reranker.py           # ★ Cross-Encoder 动态阈值重排序 + min_k 兜底
│   │   ├── compressor.py         # 去重 + Token 预算截断 + 来源标注
│   │   ├── store.py              # Redis HNSW + PostgreSQL pgvector/tsquery 双写
│   │   └── ocr.py                # 图片 OCR（扫描页降级）
│   │
│   ├── node/
│   │   ├── __init__.py
│   │   ├── rag_query/                   # RAG 查询流水线（6 节点）
│   │   │   ├── __init__.py
│   │   │   ├── rewrite_query.py         # 查询分析（类型分类 + 子查询拆解 + 关键词提取 + step-back）
│   │   │   ├── hyde.py                  # HyDE 假设文档生成（动态按需触发）
│   │   │   ├── retrieve.py              # RRF 增强混合检索（multi-query + HyDE + step-back）
│   │   │   ├── rerank.py                # Cross-Encoder 动态阈值重排序
│   │   │   ├── compress.py              # 语义去重（SequenceMatcher）+ 分数感知截断 + 来源标注
│   │   │   └── generate_rag.py          # 结构化回答生成（查询类型感知 + 来源追溯）
│   │   ├── rag_ingest/                  # RAG 摄入流水线（8 节点）
│   │   │   ├── __init__.py
│   │   │   ├── parse_doc.py             # 多格式文档解析（PDF/Word/MD/TXT/图片/URL）
│   │   │   ├── preprocess_doc.py        # 九步预处理去噪管道
│   │   │   ├── chunk_doc.py             # 策略自适应语义分块
│   │   │   ├── overlap_chunk.py         # 语义边界重叠窗口注入（10-20%）
│   │   │   ├── enrich_chunk.py          # 五维元数据增强
│   │   │   ├── validate_chunk.py        # 六维后置质量校验
│   │   │   ├── embed_chunk.py           # 批量向量嵌入（m3e-base, 768维）
│   │   │   └── store_chunk.py           # Redis + PostgreSQL 双写持久化
│   │   └── task/
│   │       └── finalize.py              # 任务收尾节点
│   │
│   ├── skills/
│   │   ├── __init__.py           # 内置技能注册
│   │   └── registry.py           # SkillDef, SkillStep, match_skill()
│   │
│   └── mcp/
│       ├── __init__.py
│       ├── config.py             # mcp_servers.json 加载 + 校验
│       ├── client.py             # MCP Server 连接管理
│       └── adapter.py            # MCP tool → BaseTool 适配
│
└── tests/
    ├── conftest.py               # pytest + anyio 配置
    ├── unit_tests/
    │   ├── test_dispatch.py      # 工具收集/查找/去重
    │   ├── test_safety.py        # 安全沙箱
    │   └── test_rag.py           # RAG 组件
    └── integration_tests/
        └── test_graph.py         # 图编译 + 基础调用
```

---

## 15. 持久化

### 两层记忆架构

| 层级 | 存储 | 生命周期 | 内容 | 管理 |
|------|------|---------|------|------|
| **State** | `AniPetState.messages` + `summary` | 单次会话（thread） | 消息列表 + 摘要 | SummaryMiddleware |
| **Store** | `InMemoryStore` | 进程级（跨 thread） | 对话摘要 | after_agent 自动保存 |

### 上下文管理

```
新消息 → SummaryMiddleware.before_model()
  ├── ≤ 4 轮消息 → 不做处理
  └── > 4 轮消息
        ├── 最近 4 轮 → 保留原文
        ├── 更早轮次 → LLM 生成摘要
        ├── 合并摘要 → trim 到 MAX_CONTEXT_TOKENS
        └── 注入摘要 SystemMessage
```

---

## 16. 配置

### 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `DEEPSEEK_API_KEY` | ✅ | DeepSeek API 密钥 |
| `DEEPSEEK_BASE_URL` | ✅ | DeepSeek API 地址 |
| `DATABASE_URL` | ✅ | PostgreSQL 连接串（RAG 知识库） |
| `REDIS_URL` | ✅ | Redis 服务地址（RAG 稠密检索） |
| `REDIS_INDEX_NAME` | 可选 | Redis 向量索引名称（默认 "qa"） |
| `EMBEDDING_MODEL` | 可选 | 嵌入模型名（默认 moka-ai/m3e-base，768维，~400MB） |
| `RERANKER_MODEL` | 可选 | 重排序模型名（默认 BAAI/bge-reranker-v2-m3） |
| `HF_ENDPOINT` | 国内推荐 | HuggingFace 镜像（默认 https://hf-mirror.com） |
| `LANGSMITH_API_KEY` | 可选 | LangSmith 追踪 |
| `LANGSMITH_PROJECT` | 可选 | LangSmith 项目名 |

### 运行时上下文

```python
config = {"configurable": {"context": {"user_id": "user123", "pet_name": "小咪"}}}
graph.ainvoke(input, config)
```

### langgraph.json — 注册的图

[`langgraph.json`](langgraph.json)

| Graph Key | 文件 | 用途 |
|-----------|------|------|
| `agent` | `agent_graph.py` | **唯一入口**，统一 Agent |
| `rag_agent` | `rag_graph.py` | RAG 查询子图（6 节点，含动态阈值重排序） |
| `rag_ingest_agent` | `rag_ingest_graph.py` | RAG 文档摄入子图（8 节点） |
| `react_agent` | `modes/react.py` | ReAct 模式 |
| `reflect_agent` | `modes/reflect.py` | 反思审查模式 |
| `orchestrator_agent` | `modes/orchestrator.py` | 编排规划模式 |
| `supervisor_agent` | `modes/supervisor.py` | 专家分配模式 |

---

## 17. 技术栈

| 组件 | 选型 | 说明 |
|------|------|------|
| Agent 框架 | LangChain >= 1.0.0 + LangGraph | create_agent + StateGraph |
| LLM | langchain-deepseek (DeepSeek Chat) | temperature=0.3 |
| 嵌入模型 | moka-ai/m3e-base (768维) | sentence-transformers，中文优化，~400MB |
| 稠密向量库 | Redis Stack（langchain-redis） | HNSW 索引，毫秒级检索 |
| 稀疏检索 | PostgreSQL tsvector/tsquery | ts_rank 相关性评分，GIN 索引 |
| 向量持久化 | PostgreSQL pgvector | 冷热分层数据源，Redis 宕机后自动重建 |
| 重排序 | BGE-Reranker-v2-m3 (Cross-Encoder) | 动态阈值选择 + min_k 兜底，复用离线优先加载 |
| 融合算法 | 加权 RRF（Reciprocal Rank Fusion） | k=60，自适应稠密/稀疏权重 |
| 文档解析 | PyMuPDF, pdfplumber, python-docx | PDF/Word/Markdown/TXT + OCR 回退 |
| 开发服务器 | langgraph-cli[inmem] >= 0.4.14 | langgraph dev |
| 桌面控制 | pyautogui | 截图/键盘/鼠标 |
| 系统监控 | psutil | CPU/内存/磁盘/进程 |
| 网页搜索 | duckduckgo-search | 匿名搜索 |
| HTTP | httpx | 异步网页抓取 |
| MCP | langchain-mcp-adapters (可选) | 动态工具发现 |
| 测试 | pytest + anyio | 单元测试 + 集成测试 |
| 代码质量 | ruff + mypy | 格式 + 类型检查 |

---

> **文档维护者**: lfz-coder
> **最后更新**: 2026-07-17 (v1.3 — MCP 动态注入 + RAG 检索链路修复)
> **项目主文档**: [../README.md](../README.md) · 前端文档: [../frontend/README.md](../frontend/README.md)
