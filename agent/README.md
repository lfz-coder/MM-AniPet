# AniPet Agent v1.0


基于 LangChain `create_agent` + LangGraph 的桌面 AI 宠物助手——一只可以聊天、操控电脑、检索知识的猫耳娘。

## 架构总览

```
用户输入
  │
  ▼
┌────────────────────────────────────────────────────────────────┐
│  agent（统一入口 — create_agent）                                │
│                                                                  │
│  System Prompt（猫娘人格 + CoT 强制 + Few-shot 示例）             │
│       │                                                          │
│       ▼                                                          │
│  Middleware Chain（before_model → after_model → wrap_tool_call） │
│       │                                                          │
│       ▼                                                          │
│  model ── 无 tool_calls ──▶ 猫娘直接回复（闲聊）                 │
│    │                                                             │
│    └── 有 tool_calls ──▶ tools（并发执行）                       │
│                              │                                   │
│       ┌──────────────────────┼──────────────────────┐           │
│       ▼                      ▼                       ▼           │
│  原子工具 (19个)        子图工具 (4个)         MCP 工具 (动态)     │
│  read_file,             query_knowledge,      mcp__*             │
│  write_file,            execute_orch_,                          │
│  create_directory,      execute_super_,                         │
│  run_shell,             execute_reflect_                        │
│  screenshot...                                                  │
│                              │                                   │
│                              ▼                                   │
│                          model → 继续/完成                       │
└────────────────────────────────────────────────────────────────┘
```

**核心思路**：一张统一 Agent 图 + 23 个工具。LLM 自己判断该聊天还是该调工具，简单任务调原子工具（快），复杂任务调子图工具（能力强）。

---

## 快速开始

### 环境要求

- Python >= 3.10
- Windows（桌面自动化依赖 `pyautogui`、`psutil`）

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
      "file_path": "C:/Users/me/Documents/project_spec.pdf",
      "collection_name": "my_docs"
    }
  }'
```

### 5. 运行测试

```bash
PYTHONPATH="src" pytest tests/ -v
```

---

## 设计决策

### 决策 1：统一 Agent + 工具分发

LLM 自己判断该聊天还是调工具，不需要代码层做路由分发。一张图一个 prompt，所有能力对 LLM 同时可见，避免了"走错门"的路由错误。`create_agent` 内置并发工具执行，多个 tool_call 同时跑。

### 决策 2：工具分层 —— 原子 + 子图

- **原子工具（19个）**：单一职责，LLM 可直接并发调用多个
- **子图工具（4个）**：每个背后是一张完整 LangGraph 子图，对 LLM 来说是普通工具

LLM 看到的是扁平的 23 个工具，背后有复杂流水线支撑。

### 决策 3：Middleware 管理横切关注点

对话摘要、工具筛选、安全审查、错误恢复全部通过 `AgentMiddleware` 钩子实现，而非手写节点。标准、可组合、可复用。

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
| 3 | 执行护栏层 | Pydantic 二次校验 + 人机确认 | `middleware/tool_guard.py` `middleware/hitl.py` |
| 4 | 自愈修复层 | 错误回传闭环 + 状态反思 | `middleware/error_recovery.py` |

**死循环治理**：步数预算 → 哈希去重 → 语义相似度检测 → 错误模式匹配 → 分级干预注入（`middleware/loop_defense.py`）

---

## 工具体系

### 工具全景（23个）

```
┌──────────────────────────────────────────────────────────┐
│  原子工具 (19个)              │  子图工具 (4个)            │
│  ──────────────────────      │  ────────────────────     │
│  📁 文件操作 (7)              │  query_knowledge_base      │
│    read_file      (auto)     │    └─ 6节点 RAG 流水线     │
│    write_file     (confirm)  │  execute_orchestrated_task │
│    create_directory(confirm) │    └─ 规划→拆解→执行→汇总  │
│    list_directory (auto)     │  execute_supervised_task   │
│    search_files   (auto)     │    └─ 主管→专家→综合       │
│    move_file      (confirm)  │  execute_reflective_task   │
│    delete_file    (confirm)  │    └─ 执行→审查→修正       │
│  💻 命令执行 (1)              │                           │
│    run_shell      (confirm)  │  MCP 工具 (动态)            │
│  🖥️ 桌面控制 (3)              │  ────────────────────     │
│    screenshot     (auto)     │  mcp__filesystem__*        │
│    keyboard_type  (confirm)  │  mcp__memory__*            │
│    mouse_click    (confirm)  │  mcp__brave-search__*      │
│  ⚙️ 系统操作 (5)              │  ...                       │
│    get_system_info(auto)     │                           │
│    read_clipboard (auto)     │                           │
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
| `search_knowledge_base` | auto | 检索知识库（不调用 LLM） | 混合检索+重排序+压缩 |

### 子图工具详情

| 工具 | 背后子图 | 流程 | 适用场景 |
|------|---------|------|---------|
| `query_knowledge_base` | `rag_graph` | 查询重写→HyDE→混合检索→重排序→压缩→LLM 生成 | 深度理解文档后回答 |
| `execute_orchestrated_task` | `orchestrator_graph` | 任务分析→拆解（≤5子任务）→依次执行→综合汇总 | 多步骤有依赖的任务 |
| `execute_supervised_task` | `supervisor_graph` | 主管分析→分配专家(coder/analyst/tester/ops)→综合 | 跨领域任务 |
| `execute_reflective_task` | `reflect_graph` | 执行→自我审查(正确性/安全性/完整性/风格)→修正 | 对质量有要求的任务 |

### 添加新工具

只需两步：

1. 在 `tools/*.py` 中用 `@tool` + Pydantic `args_schema` 实现
2. 在 `tools/collection.py` 的 `ALL_TOOLS` 中注册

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

## 项目结构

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
│   ├── rag_ingest_graph.py       # RAG 文档摄入子图（4 节点流水线）
│   ├── safety.py                 # SafetyGuard 安全沙箱
│   │
│   ├── common/
│   │   ├── llm.py                # DeepSeek LLM + BGE-M3 嵌入模型
│   │   └── context.py            # ContextSchema (user_id, pet_name)
│   │
│   ├── state/
│   │   ├── __init__.py           # 导出: AniPetState, RAGState, RAGIngestState
│   │   ├── agent.py              # AniPetState（继承 AgentState + 宠物字段）
│   │   ├── rag.py                # RAGState + RAGIngestState
│   │   └── task.py               # TaskState（模式子图使用）
│   │
│   ├── middleware/
│   │   ├── __init__.py           # 全部中间件导出
│   │   ├── tool_retrieval.py     # 第 2 层: RAG 工具检索（before_model）
│   │   ├── tool_guard.py         # 第 3 层: Pydantic 参数二次校验
│   │   ├── hitl.py               # 第 3 层: HITL 人机确认（after_model + interrupt）
│   │   ├── error_recovery.py     # 第 4 层: 错误回传 + 状态反思
│   │   ├── loop_defense.py       # 死循环治理三道防线
│   │   └── summary.py            # 对话摘要 + Store 持久化
│   │
│   ├── tools/
│   │   ├── __init__.py           # 工具包导出
│   │   ├── definitions.py        # ★ 第 1 层: 23 个工具元数据注册中心
│   │   ├── schemas.py            # ★ 第 1 层: 增强 JSON Schema 生成
│   │   ├── retriever.py          # ★ 第 2 层: BGE-M3 工具语义检索器
│   │   ├── collection.py         # 工具收集（ALL_TOOLS + 按名查找）
│   │   ├── registry.py           # 统一执行入口 execute_tool()
│   │   ├── subgraph.py           # 子图包装工具（4 个子图 → BaseTool）
│   │   ├── files.py              # 文件操作（7 个工具）
│   │   ├── shell.py              # Shell 命令执行
│   │   ├── desktop.py            # 桌面自动化（截图/键盘/鼠标）
│   │   ├── system.py             # 系统操作（5 个工具）
│   │   ├── web.py                # 网络操作（搜索/抓取）
│   │   └── rag.py                # 知识库检索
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
│   │   ├── parser.py             # 文档解析（PyMuPDF/pdfplumber/python-docx）
│   │   ├── chunker.py            # 递归字符分块
│   │   ├── retriever.py          # 混合检索（BGE-M3 + BM25）
│   │   ├── reranker.py           # Cross-Encoder 重排序
│   │   ├── compressor.py         # 去重 + 截断 + 合并
│   │   ├── store.py              # Redis Vector + PostgreSQL tsquery
│   │   └── ocr.py                # 图片 OCR
│   │
│   ├── node/
│   │   ├── __init__.py
│   │   ├── rag_query/                   # RAG 查询流水线（6 节点）
│   │   │   ├── __init__.py
│   │   │   ├── rewrite_query.py         # 查询分析（分类+拆解+关键词）
│   │   │   ├── hyde.py                  # HyDE 假设文档生成
│   │   │   ├── retrieve.py              # RRF 增强混合检索
│   │   │   ├── rerank.py                # Cross-Encoder 重排序
│   │   │   ├── compress.py              # 语义去重 + 分数感知截断
│   │   │   └── generate_rag.py          # 结构化回答生成
│   │   └── rag_ingest/                  # RAG 摄入流水线（5 节点）
│   │       ├── __init__.py
│   │       ├── parse_doc.py             # 多格式文档解析
│   │       ├── chunk_doc.py             # 语义分块（段落边界+重叠窗口）
│   │       ├── enrich_chunk.py          # 元数据丰富（Phase 1 透传）
│   │       ├── embed_chunk.py           # 向量嵌入（m3e-base, 768维）
│   │       └── store_chunk.py           # Redis+PostgreSQL 双写持久化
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

## 关键模块

### agent_graph.py — 统一 Agent 入口

```python
from langchain.agents import create_agent
from src.agent.common.llm import model
from src.agent.state import AniPetState
from src.agent.common.context import ContextSchema

agent_graph = create_agent(
    model=model,
    tools=_collect_all_tools(),         # 23 个工具（19 原子 + 4 子图）
    system_prompt=_build_system_prompt(), # 猫娘人格 + CoT + Few-shot
    state_schema=AniPetState,
    context_schema=ContextSchema,
    middleware=[
        SummaryMiddleware(),          # 对话摘要 + Store 持久化
        ToolRetrievalMiddleware(),    # RAG 工具筛选（before_model）
        LoopDefenseMiddleware(),      # 死循环治理三道防线
        ErrorRecoveryMiddleware(),    # 错误回传 + 反思
        HumanInLoopMiddleware(),      # HITL 安全审批
        ToolGuardMiddleware(),        # Pydantic 参数校验
    ],
)
```

**中间件执行流程**：

```
before_model:  Summary → ToolRetrieval → LoopDefense
                     ↓
                [LLM 推理]
                     ↓
after_model:   HumanInLoop → ErrorRecovery → LoopDefense
                     ↓
wrap_tool_call: LoopDefense( ErrorRecovery( ToolGuard( handler ) ) )
                     ↓
after_agent:   Summary（保存摘要到 Store）
```

### Agent 系统提示词

融合了四个关键要素：
- **猫娘人格**：中文为主、带"喵~"尾音、偶尔傲娇
- **CoT 强制规则**：调用任何工具前必须输出 2-4 句思考
- **Few-shot 示例**：5 正确 + 3 错误对照（特别强调 write_file 能创建文件、不要用 run_shell 替代专用工具）
- **行为准则**：普通聊天直接回复、高风险操作确认、错误修正重试

### common/llm.py — LLM 与嵌入模型

```python
# 主 LLM（DeepSeek Chat，temperature=0.0）
model = ChatDeepSeek(
    model="deepseek-chat",
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
    temperature=0.0,
)

# 嵌入模型（m3e-base，768 维，惰性加载 ~400MB，中文优化）
# 模型已缓存时 local_files_only=True 跳过网络检查
# 通过 load_sentence_transformer() 与 reranker 共享离线优先加载逻辑
def get_embedding_model():
    return load_sentence_transformer(
        os.getenv("EMBEDDING_MODEL", "m3e-base"),
        "SentenceTransformer",
    )
```

### state/agent.py — AniPetState

继承 `langchain.agents.AgentState`，扩展宠物专属字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `messages` | `list[AnyMessage]` | 对话消息（AgentState 自带，add_messages reducer） |
| `pet_name` | `NotRequired[str]` | 宠物名称（如 "小麦"、"小咪"） |
| `pet_mood` | `NotRequired[str]` | 当前情绪（happy/sleepy 等） |
| `summary` | `NotRequired[str]` | 对话摘要（SummaryMiddleware 自动管理） |
| `pending_approval` | `NotRequired[bool]` | 是否等待用户审批 |
| `approval_id` | `NotRequired[str]` | 审批关联的工具名 |
| `approval_tool` | `NotRequired[dict]` | 待审批的工具调用详情 |
| `_step_count` | `NotRequired[int]` | 步数计数（死循环治理） |
| `_stuck_level` | `NotRequired[int]` | 卡死等级 0-4（死循环治理） |

### RAG 查询子图（rag_graph.py）

6 节点流水线，作为 `query_knowledge_base` 工具的引擎。
采用业界标准的 RAG 增强策略：

```
用户问题
  │
  ▼
analyze_query   ← 查询分析：类型分类 + 子查询拆解 + 关键词提取
  │               （参照 Google Query Understanding / LlamaIndex QueryTransform）
  │
  ▼
hyde            ← HyDE 假设文档生成（参照 Gao et al. 2022）
  │               生成假设答案作为稠密检索锚点，桥接短查询-长文档的语义鸿沟
  │
  ▼
retrieve        ← 增强混合检索（参照 Elasticsearch 8.x RRF）：
  │               · 多子查询各自稠密+稀疏检索，RRF 排列融合
  │               · HyDE 假设答案做稠密检索 + 原查询做稀疏检索
  │               · step-back 抽象问题做额外稠密召回
  │               · 无分数校准，只看排名，对异常值鲁棒
  │
  ▼
rerank          ← Cross-Encoder 重排序（BGE-Reranker-v2-m3）
  │               (query, chunk) 联合编码精排 top-8
  │
  ▼
compress        ← 语义去重（SequenceMatcher）+ 分数感知截断
  │               优先保留 rerank_score 高的 chunk
  │
  ▼
generate_rag    ← 结构化回答（## 回答 + ## 来源）
                  查询类型感知（comparison=对比 / multi_hop=分步推理 / summary=概括）
```

**策略对照**：

| 策略 | 解决的问题 | 参照 |
|------|-----------|------|
| **查询分析**（分类+拆解+关键词） | 口语→精确检索词，复合问题→子查询链 | Google Query Understanding |
| **RRF 融合** | 稠密/稀疏分数量纲不同，加权不可靠 | Elasticsearch 8.x / Vespa |
| **HyDE** | 短查询与长文档的向量空间鸿沟 | Gao et al. 2022 |
| **step-back 扩展** | 具体问题检索面窄 | DeepMind Step-Back Prompting |
| **语义去重** | 重叠窗口分块导致的近似重复 | Anthropic Contextual RAG |
| **分数感知截断** | 简单截断可能丢掉高分 chunk | LLMLingua |
| **结构化输出** | 回答无来源追溯 | Self-RAG |

### RAG 摄入子图（rag_ingest_graph.py）

5 节点线性流水线，负责将外部文档处理为可检索的向量化知识片段：

```
文件输入 → parse_doc → chunk_doc → enrich_chunk → embed_chunk → store_chunk
          │           │           │             │             │
          │           │           │             │             └─ 双写持久化
          │           │           │             │               Redis HNSW(稠密向量)
          │           │           │             │               PostgreSQL tsvector(稀疏检索)
          │           │           │             │
          │           │           │             └─ 批量向量化（SentenceTransformer，asyncio.to_thread 卸载）
          │           │           │
          │           │           └─ 元数据丰富（Phase 1 恒等透传，Phase 2 预留 LLM 关键词/摘要注入）
          │           │
          │           └─ 语义分块：按段落边界切分 + 128 Token 重叠窗口 + 代码块识别
          │              （参照 LangChain RecursiveCharacterTextSplitter）
          │
          └─ 多格式解析：PyMuPDF(pdf) + pdfplumber(表格) + python-docx + OCR(扫描页回退)
                        httpx 异步抓取 URL + html2text 转 Markdown
```

**设计要点**：

| 方面 | 策略 | 说明 |
|------|------|------|
| **解析** | 多引擎 + OCR 回退 | PyMuPDF 文本<50字符→渲染为图像→OCR，确保扫描版 PDF 可提取 |
| **分块** | 语义边界 + 重叠窗口 | 在空行（段落边界）处切分，相邻块重叠 128 tokens，代码块自动标记语言 |
| **向量化** | 惰性加载 + 线程池卸载 | m3e-base（768维，~400MB），`asyncio.to_thread` 避免阻塞事件循环 |
| **存储** | Redis + PostgreSQL 双写 | Redis HNSW 语义检索（毫秒级）+ PostgreSQL tsquery 关键词检索（GIN 索引），双引擎互补 |
| **去重** | 文件哈希幂等导入 | MD5 前16位，重复文档自动跳过 |
| **容错** | 单文件失败不阻塞 | 多文件摄入时，单个解析失败收集错误继续处理其余，全部失败才终止 |

### rag/ — RAG 基础设施层

| 模块 | 功能 | 技术 |
|------|------|------|
| `parser.py` | 文档解析 | PyMuPDF, pdfplumber, python-docx, OCR(扫描页回退), httpx+html2text(URL) |
| `chunker.py` | 语义分块 | 空行边界 + 128 token 重叠窗口 + 代码块检测 |
| `retriever.py` | 混合检索 | RRF 排名融合（dense + sparse + multi-query），替代旧加权融合 |
| `reranker.py` | 重排序 | Cross-Encoder(BGE-Reranker-v2-m3)，复用 llm.py 离线优先加载 |
| `compressor.py` | 上下文压缩 | 语义去重(SequenceMatcher) + 分数感知截断 + 来源标注 |
| `store.py` | 向量存储 | Redis HNSW(稠密) + PostgreSQL tsvector(稀疏)，双写幂等导入 |

### modes/ — 执行模式子图

| 模式 | 流程 | 适用场景 |
|------|------|---------|
| **react** | think → act → observe 循环 | 通用任务 |
| **reflect** | 执行 → 自我审查 → 修正（≤2次） | 代码/文档/配置 |
| **orchestrator** | 规划 → 子任务（≤5个）→ 依次执行 → 综合 | 多步骤有依赖 |
| **supervisor** | 主管分析 → 专家(coder/analyst/tester/ops) → 综合 | 跨领域任务 |

### safety.py — 安全沙箱

`SafetyGuard` 提供三级防护：

- **classify()**：`auto` / `confirm` / `blocked` 分级
- **validate()**：路径穿越检测 + 危险命令正则匹配 + 路径黑名单
- **运行时限制**：Shell 30s 超时、文件读取 50MB 上限

**路径黑名单**：`C:/Windows`、`C:/Program Files`、`/System`、`.ssh`、`AppData/Roaming` 等

**命令黑名单**：`rm -rf /`、`format`、`shutdown`、`chmod 777 /`、fork bomb 等

### skills/ — 技能系统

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

通过 Model Context Protocol 动态发现外部工具：

- **声明式配置**：`mcp_servers.json` 配置，兼容 Claude Desktop 格式
- **非侵入**：`get_all_tools()` 联合返回原生 + MCP 工具
- **命名隔离**：`mcp__<server>__<tool>` 格式
- **优雅降级**：MCP Server 不可用时仅跳过其工具

---

## 持久化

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

## 配置

### 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `DEEPSEEK_API_KEY` | ✅ | DeepSeek API 密钥 |
| `DEEPSEEK_BASE_URL` | ✅ | DeepSeek API 地址 |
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

| Graph Key | 文件 | 用途 |
|-----------|------|------|
| `agent` | `agent_graph.py` | **唯一入口**，统一 Agent |
| `rag_agent` | `rag_graph.py` | RAG 查询子图 |
| `rag_ingest_agent` | `rag_ingest_graph.py` | RAG 文档摄入子图 |
| `react_agent` | `modes/react.py` | ReAct 模式 |
| `reflect_agent` | `modes/reflect.py` | 反思审查模式 |
| `orchestrator_agent` | `modes/orchestrator.py` | 编排规划模式 |
| `supervisor_agent` | `modes/supervisor.py` | 专家分配模式 |

---

## 技术栈

| 组件 | 选型 | 说明 |
|------|------|------|
| Agent 框架 | LangChain >= 1.0.0 + LangGraph | create_agent + StateGraph |
| LLM | langchain-deepseek (DeepSeek Chat) | temperature=0，确定性输出 |
| 嵌入模型 | moka-ai/m3e-base (768维) | sentence-transformers，中文优化，~400MB |
| 稠密向量库 | Redis Stack（langchain-redis） | HNSW 索引，毫秒级检索 |
| 稀疏检索 | PostgreSQL tsvector/tsquery | ts_rank 相关性评分，GIN 索引 |
| 重排序 | BGE-Reranker-v2-m3 (Cross-Encoder) | 精排 top-8，复用离线优先加载 |
| 融合算法 | RRF（Reciprocal Rank Fusion） | 排名融合，k=60，替代分数加权 |
| 文档解析 | PyMuPDF, pdfplumber, python-docx | PDF/Word/Markdown/TXT |
| 开发服务器 | langgraph-cli[inmem] >= 0.4.14 | langgraph dev |
| 桌面控制 | pyautogui | 截图/键盘/鼠标 |
| 系统监控 | psutil | CPU/内存/磁盘 |
| 网页搜索 | duckduckgo-search | 匿名搜索 |
| HTTP | httpx | 异步网页抓取 |
| MCP | langchain-mcp-adapters (可选) | 动态工具发现 |
| 测试 | pytest + anyio | 单元测试 + 集成测试 |
| 代码质量 | ruff + mypy | 格式 + 类型检查 |

---

## 与旧后端的关系

```
AniPet/
├── backend/          ← 原有 FastAPI 后端（保留不动）
│   ├── main.py
│   └── agent/
│
└── agent/            ← 🆕 LangGraph 标准项目（本目录）
    ├── langgraph.json
    └── src/agent/
```

后续建议前端 Qt 应用逐步迁移到 LangGraph Server 的 `/runs/stream` API。
