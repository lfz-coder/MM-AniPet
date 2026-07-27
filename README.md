# MM-AniPet — 桌面 AI 宠物全栈设计文档

> 一份文档讲清楚：Qt C++ 桌面客户端（Spine 动画 + SSE 流式通信）↔ LangGraph AI Agent（DeepSeek + 25工具 + 四层安全架构）的全链路通信流程。

---

## 目录

1. [项目总览](#1-项目总览)
2. [整体架构图](#2-整体架构图)
3. [通信协议一览](#3-通信协议一览)
4. [核心数据结构：连接与状态管理](#4-核心数据结构连接与状态管理)
5. [全流程详解一：客户端启动 → 后端连接检测](#5-全流程详解一客户端启动--后端连接检测)
6. [全流程详解二：用户发送消息 → SSE 流式对话完整链路](#6-全流程详解二用户发送消息--sse-流式对话完整链路)
7. [全流程详解三：Agent 工具调用 — 安全沙箱 + HITL 审批](#7-全流程详解三agent-工具调用--安全沙箱--hitl-审批)
8. [全流程详解四：RAG 知识库检索 —— 6 节点增强流水线](#8-全流程详解四rag-知识库检索--6-节点增强流水线)
9. [全流程详解五：RAG 文档摄入 —— 8 节点处理流水线](#9-全流程详解五rag-文档摄入--8-节点处理流水线)
10. [全流程详解六：Agent 中间件执行链](#10-全流程详解六agent-中间件执行链)
11. [全流程详解七：死循环治理 + 自愈修复](#11-全流程详解七死循环治理--自愈修复)
12. [全流程详解八：会话管理与 SSE 流生命周期](#12-全流程详解八会话管理与-sse-流生命周期)
13. [Agent 工具全景速查](#13-agent-工具全景速查)
14. [前端代码关键路径索引](#14-前端代码关键路径索引)
15. [Agent 代码关键路径索引](#15-agent-代码关键路径索引)
16. [快速启动](#16-快速启动)

---

## 1. 项目总览

MM-AniPet 是一个**桌面 AI 宠物助手**，由 **C++ Qt6 桌面客户端** 和 **Python LangGraph AI Agent 后端** 组成。

| 端 | 技术栈 | 角色 |
|---|--------|------|
| 前端 | Qt 6.7+ (Widgets + Network + Multimedia + TextToSpeech) + Spine Runtime 3.8 | Spine 骨骼动画渲染 + 宠物交互 + SSE 流式通信 + MVC 三层架构 |
| AI Agent | Python 3.10+ / LangChain 1.0+ / LangGraph / DeepSeek Chat | 猫娘人格对话 + 25 工具调用 + RAG 检索 + 四层安全沙箱 |
| 嵌入模型 | moka-ai/m3e-base (768维) | 中文语义向量化 |
| 重排序 | BGE-Reranker-v2-m3 (Cross-Encoder) | 动态阈值精排 |
| 向量存储 | Redis Stack (HNSW 热缓存) + PostgreSQL pgvector (持久化) | 双写冷热分层 |
| 通信 | LangGraph Platform SSE (HTTP POST `/runs/stream`) | 流式 token + 工具事件 + 审批中断 |

---

## 2. 整体架构图

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                      Qt 6 桌面客户端 (frontend/)  — MVC 三层架构              │
│                                                                              │
│  View 层: PetWidget (Spine动画+气泡)  ChatWindow (流式对话)  ControlPanel     │
│           └── 直接调用 DataCenter::instance()->XxxAsync()  ★ 对标 findFriend  │
│                                                                              │
│  Model 层: DataCenter (单例) — ★ 核心数据中心                                  │
│           ├── 持有 NetClient (网络组件，非单例)                                  │
│           ├── 持有 ConversationManager (会话持久化)                              │
│           ├── 持有 PetStatus (饥饿/无聊/情绪状态机)                               │
│           └── 所有业务信号在此声明，由 NetClient 通过 emit m_dataCenter->signal() 发射 │
│                                                                              │
│  Network 层: NetClient (非单例，由 DataCenter 持有)                              │
│           ├── QNetworkAccessManager → POST /threads/{id}/runs/stream (SSE)    │
│           ├── SSE 事件 → emit m_dataCenter->chatXxx()（对标 findFriend）        │
│           └── QTimer GET /ok (健康检测) → emit m_dataCenter->connectionChanged │
│                                                                              │
│  渲染层:  SpineRenderer (Spine 3.8 骨骼动画) / SpriteRenderer (矢量回退)       │
│                                                                              │
│  音频层:  SpeechPlayer (QMediaPlayer + QTextToSpeech) / VoiceManager          │
└───────────────────────┬──────────────────────────────────────────────────────┘
                        │ HTTP SSE (POST /threads/{id}/runs/stream)
                        │ Content-Type: application/json
                        │ Accept: text/event-stream
                        ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                   LangGraph Platform Server (:2024)                           │
│                                                                              │
│  POST /runs/stream → LangGraph API → agent_graph (create_agent)              │
│  GET  /ok          → 健康检查                                                 │
│                                                                              │
│  ┌───────────────────────────────────────────────────────────────────────┐   │
│  │  agent_graph — 统一 Agent 入口 (create_agent)                          │   │
│  │                                                                        │   │
│  │  System Prompt (猫娘人格 + CoT 强制 + Few-shot)                         │   │
│  │       │                                                                │   │
│  │       ▼                                                                │   │
│  │  Middleware Chain (10 个中间件，6 个钩子)                                │   │
│  │       │                                                                │   │
│  │       ├── before_model: Summary → ToolRetrieval → AgentTrace → LoopDefense  │
│  │       │                                                                │   │
│  │       ▼                                                                │   │
│  │  [LLM 推理 — DeepSeek Chat, temperature=0.3]                            │   │
│  │       │                                                                │   │
│  │       ├── 无 tool_calls → 猫娘直接回复（闲聊）→ END                      │   │
│  │       │                                                                │   │
│  │       └── 有 tool_calls → after_model（反向执行）:                       │   │
│  │             Emotion → ToolGuard → SafetyPreFilter → HITL → ...          │   │
│  │                    │                                                   │   │
│  │                    ▼                                                   │   │
│  │              tools (并发执行)                                           │   │
│  │       ┌────────────┼────────────────┐                                  │   │
│  │       ▼            ▼                ▼                                  │   │
│  │  原子工具(19)  子图工具(5)     MCP 工具(动态注入)                        │   │
│  │  ┌──────────┐ ┌──────────────┐ ┌──────────────┐                        │   │
│  │  │文件操作 7 │ │query_kb      │ │mcp__fs__*    │                        │   │
│  │  │Shell   1  │ │ingest_docs   │ │mcp__mem__*   │                        │   │
│  │  │桌面控制 3 │ │exec_orchest  │ │mcp__brave__* │                        │   │
│  │  │系统操作 5 │ │exec_superv   │ │...           │                        │   │
│  │  │网络操作 2 │ │exec_reflect  │ │              │                        │   │
│  │  │知识库  1  │ │              │ │              │                        │   │
│  │  └──────────┘ └──────────────┘ └──────────────┘                        │   │
│  │       │            │                │                                  │   │
│  │       └────────────┼────────────────┘                                  │   │
│  │                    ▼                                                   │   │
│  │              LLM → 继续推理 / 生成最终回复 → END                         │   │
│  └───────────────────────────────────────────────────────────────────────┘   │
│                                                                              │
│  ┌─ 子图 ───────────────────────────────────────────────────────────────┐    │
│  │  rag_graph (6节点)  rag_ingest_graph (8节点)  modes/* (4种执行模式)   │    │
│  └──────────────────────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────────────────────┘
                        │
                        ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                          基础设施                                              │
│                                                                              │
│  ┌──────────┐  ┌──────────┐  ┌────────────┐  ┌──────────────────────┐       │
│  │ DeepSeek │  │  Redis   │  │ PostgreSQL │  │  HuggingFace Mirror  │       │
│  │   API    │  │  Stack   │  │ pgvector   │  │  (m3e-base / BGE)    │       │
│  │  (LLM)   │  │ :6379    │  │ :5432      │  │  hf-mirror.com       │       │
│  └──────────┘  └──────────┘  └────────────┘  └──────────────────────┘       │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. 通信协议一览

| 通信方向 | 协议 | 数据格式 | 端口 | 用途 |
|----------|------|--------|------|------|
| 前端 → Agent | HTTP POST SSE | JSON (LangGraph API) | 2024 | 发送聊天消息，流式接收 LLM 回复 + 工具事件 + 审批中断 |
| 前端 → Agent | HTTP GET | 纯文本 | 2024 | 健康检查 (`/ok`) |
| Agent → 前端(SSE event) | SSE `messages/partial` | JSON | 2024 | 流式文本 token（逐字推送） |
| Agent → 前端(SSE event) | SSE `messages/complete` | JSON | 2024 | 消息完成通知 |
| Agent → 前端(SSE event) | SSE `events` | JSON | 2024 | 工具调用事件（on_tool_start / on_tool_end） |
| Agent → 前端(SSE event) | SSE `interrupt` | JSON | 2024 | HITL 审批中断（confirm 级工具触发） |
| 前端 → Agent | HTTP POST SSE (resume) | JSON | 2024 | 审批决策后恢复执行（command.resume） |

> ★ **关键设计**：前端与 Agent 之间只有一条 HTTP SSE 长连接流。所有 LLM token、工具调用、审批流程、错误消息都通过同一个 SSE 连接的不同 event type 推送。这极大简化了通信模型——不需要 WebSocket 的复杂双向管理，LangGraph Platform 负责 thread 持久化和状态恢复。

---

## 4. 核心数据结构：连接与状态管理

### 4.1 NetClient：SSE 流管理器

代码位置：[`frontend/src/network/NetClient.h`](frontend/src/network/NetClient.h)

```cpp
class NetClient : public QObject {
    // ★ 非单例 — 由 DataCenter 持有，通过 setDataCenter() 注入反向引用
    QString m_baseUrl;            // "http://127.0.0.1:2024"
    QString m_threadId;           // LangGraph thread UUID（会话持久化 key）
    QNetworkAccessManager m_http; // HTTP 客户端
    QNetworkReply *m_currentReply;// 当前 SSE 流（同时只允许一个）
    DataCenter *m_dataCenter;     // 反向引用 Model 层

    // ★ SSE 增量解析缓冲
    QByteArray m_sseBuffer;       // 未完成的 SSE 数据块
    QString m_accumulatedText;    // 流式累积文本
    bool m_streaming;             // 是否处于流式接收中
};
```

**四个核心操作：**

```
① sendChatMessage(msg) — 发起对话
   POST /threads/{threadId}/runs/stream
   body: { assistant_id:"agent", input:{messages:[...]},
           config:{configurable:{thread_id:"..."}},
           stream_mode:["messages","events"] }

② processSseChunk(chunk) — 增量 SSE 解析
   按 \r\n\r\n 分割完整事件 → 解析 event:/data: 字段
   → processSseEvent(eventType, data)

③ resumeRun(approved) — HITL 审批恢复
   POST /threads/{threadId}/runs/stream
   body: { assistant_id:"agent", command:{resume: "approved"/null} }

④ cancelStream() — 取消当前流
   m_currentReply->abort() → deleteLater
```

### 4.2 ConversationManager：多会话持久化管理

代码位置：[`frontend/src/state/ConversationManager.h`](frontend/src/state/ConversationManager.h)

```
┌─────────────────────────────────────────────────────────┐
│  ConversationManager (单例)                              │
│                                                         │
│  m_conversations: QList<ConversationMeta>               │
│  ┌──────────────┬──────────────┬──────────────┐        │
│  │  threadId    │ title        │ messageCount │        │
│  │  lastAccessed│ createdAt    │              │        │
│  └──────────────┴──────────────┴──────────────┘        │
│                                                         │
│  最大会话数: 20 (MAX_CONVERSATIONS)                      │
│                                                         │
│  ★ 淘汰策略（pruneIfNeeded）:                             │
│    score = 10.0 / (daysSinceAccess + 1) + msgCount * 0.2 │
│    按分数升序淘汰最低分会话（保留当前会话）                  │
│                                                         │
│  持久化: conversations.json (QJsonDocument)              │
└─────────────────────────────────────────────────────────┘
```

### 4.3 PetStatus：宠物状态机

代码位置：[`frontend/src/state/PetStatus.h`](frontend/src/state/PetStatus.h)

```
┌──────────────────────────────────────────────┐
│  PetStatus                                   │
│                                              │
│  m_hunger: 100 ──(每10s -3)──▶ 0            │
│  m_boredom:  0 ──(每10s +4)──▶ 100          │
│                                              │
│  警报阈值:                                     │
│    hunger ≤ 20  → emit hungryAlert()         │
│                   emit moodChanged(Hungry)    │
│    boredom ≥ 70 → emit boredomAlert()        │
│                   emit moodChanged(Bored)     │
│                                              │
│  互动恢复:                                     │
│    feed()  → hunger  +30, min(100)           │
│    pet()   → boredom -25, max(0)             │
└──────────────────────────────────────────────┘
```

### 4.4 AniPetState：Agent 状态

代码位置：[`agent/src/agent/state/agent.py`](agent/src/agent/state/agent.py)

```python
class AniPetState(AgentState):    # 继承 langchain AgentState
    messages: list[AnyMessage]    # 对话消息（AgentState 自带，add_messages reducer）
    pet_name: str                 # 宠物名称
    pet_mood: str                 # 当前情绪（happy/sleepy 等）
    emotion: EmotionType          # 情感标签（EmotionMiddleware 解析 → 前端选贴纸）
    summary: str                  # 对话摘要（SummaryMiddleware 自动管理）
    pending_approval: bool        # 是否等待用户审批
    approval_id: str              # 审批关联的工具名
    approval_tool: dict           # 待审批的工具调用详情
    _step_count: int              # 步数计数（LoopDefense 死循环治理）
    _stuck_level: int             # 卡死等级 0-4（LoopDefense 分级干预）
    _trace_records: list          # 每轮 trace 记录（AgentTrace 监控）
    _trace_token_budget_remaining: int  # 会话级剩余 token 预算（默认 100k）
    _active_tools: list           # 当前轮次 ToolRetrieval 筛选后的活跃工具对象
                                    #   （abefore_model 设置 → awrap_model_call 消费 → LLM 可见）
```

---

## 5. 全流程详解一：客户端启动 → 后端连接检测

```
═══════════════════════════════════════════════════════════════════════════════
前端启动 → 连接检测 → 准备就绪（每次启动的必经流程）
═══════════════════════════════════════════════════════════════════════════════

[Step 1] 应用启动
─────────────────
main.cpp: main()
  → QApplication app(argc, argv)
  → app.setQuitOnLastWindowClosed(false)  // ★ 系统托盘模式
  → MainWindow w; w.show()

[Step 2] MainWindow 构造函数
────────────────────────────
MainWindow::MainWindow()  [frontend/src/app/MainWindow.cpp]

  ① 窗口设置:
     setWindowFlags(FramelessWindowHint | Tool | WindowStaysOnTopHint)
     setAttribute(Qt::WA_TranslucentBackground)

  ② 布局:
     QVBoxLayout → addWidget(m_pet)

  ③ 淡入动画:
     QGraphicsOpacityEffect (opacity 0→1)
     QPropertyAnimation (Duration: Theme::kAnimFadeIn, OutCubic)

  ④ 屏幕定位:
     右下角: screen->availableGeometry().right()-250, bottom()-400

  ⑤ ★ DataCenter 初始化:
     DataCenter::instance()->init(conversationDataPath)
     // 配置 NetClient URL + 加载会话持久化文件
     DataCenter::instance()->loadLocalConfig(configPath)
     // 同步 petName + spinePath

  ⑥ ChatWindow 初始化:
     // ChatWindow 每个调用点内联 disconnect→connect→call（findFriend 模式）

  ⑦ 信号槽连接:
     setupConnections()
     // PetWidget ↔ MainWindow ↔ SpeechPlayer ↔ VoiceManager
     // ChatWindow ↔ DataCenter 由各调用点自行管理

  ⑧ 系统托盘:
     setupTray()

  ⑨ ★ 健康检测:
     DataCenter 内部自管理（1s 后首次 GET /ok，之后每 15s）

  ⑩ 加载 Spine 角色:
     loadSpineFromConfig()

[Step 3] 健康检测
─────────────────
MainWindow::checkConnection()  [MainWindow.cpp:164-179]

  GET http://127.0.0.1:2024/ok
    │
    ├── 200 OK ──▶ updateConnectionStatus(true)
    │              m_pet.showBubble("已连接到后端 ✅\n可以开始聊天啦~", 3000)
    │              m_healthTimer.start()  // 持续 15s 轮询
    │
    └── 错误 ────▶ 保持未连接状态
                   m_pet.showBubble("后端未连接喵...\n请运行 langgraph dev", 4000)
                   // 继续每 15s 重试

[Step 4] 加载 Spine 角色
────────────────────────
MainWindow::loadLocalConfig()  [MainWindow.cpp:88-160]

  查找 config.json:
    ① executable_dir/config.json
    ② executable_dir/../../frontend/config.json  (开发模式回退)

  解析 JSON:
    pet_name   → m_petName, m_panel.chat()->setPetName()
    spine_path + spine_character → m_pet.loadSpineCharacter(atlas, json, png)
    pet_moods  → m_pet.setMoodAnimation(state, animName)
    interval_min/max → settings

═══════════════════════════════════════════════════════════════════════════════
                          客户端启动完成，等待用户交互
═══════════════════════════════════════════════════════════════════════════════
```

---

## 6. 全流程详解二：用户发送消息 → SSE 流式对话完整链路

这是系统的**核心热路径**，涉及 Qt 信号槽 → HTTP POST SSE → LangGraph Agent → 流式 token → LLM 回复。

```
═══════════════════════════════════════════════════════════════════════════════
用户输入 "帮我看看桌面有什么文件" → 流式收到 Agent 的回复
═══════════════════════════════════════════════════════════════════════════════

[Step 1] 用户输入
─────────────────
ChatWindow::sendInput()  [frontend/src/ui/ChatWindow.cpp]

  ① 提取文本:
     m = m_input.text().trimmed()
     if (m.isEmpty()) return

  ② 清空上轮思考面板:
     m_thinkingLog.clear()
     m_thinkingPanel.hide()

  ③ 显示用户消息:
     appendMessage("你", m)

  ④ 显示思考状态:
     appendThinking("💭", "正在思考...")

  ⑤ ★ 直接调用 DataCenter（对标 findFriend）:
     DataCenter::instance()->sendChatMessageAsync(m)
     m_input.clear()

[Step 2] DataCenter 处理
─────────────────────────
DataCenter::sendChatMessageAsync()
  → 连接检查（!m_connected → emit chatError）
  → m_conversationMgr->recordMessage(msg, true)  // 记录 + 标题生成
  → emit conversationListUpdated()
  → m_netClient->sendChatMessage(msg)            // ★ 委托 NetClient

[Step 3] NetClient 构造 SSE 请求
─────────────────────────────────────
NetClient::sendChatMessage()  [frontend/src/network/NetClient.cpp:131-188]

  ① 取消上一个未完成的流:
     cancelStream() → m_currentReply->abort()

  ② 构造请求体 (LangGraph Platform API):
     QJsonObject body:
     {
       "assistant_id": "agent",
       "input": {
         "messages": [{"role": "user", "content": "帮我看看桌面有什么文件"}]
       },
       "config": {
         "configurable": {"thread_id": "550e8400-..."}  // ★ UUID，会话恢复 key
       },
       "stream_mode": ["messages", "events"]
     }

  ③ ★ 确保线程注册:
     ensureThreadCreated()
     // 如果该 thread_id 未在 LangGraph 平台注册 → POST /threads

  ④ 发送 HTTP POST:
     POST http://127.0.0.1:2024/threads/{threadId}/runs/stream
     Content-Type: application/json
     Accept: text/event-stream

  ⑤ 连接信号槽:
     connect(m_currentReply, &QNetworkReply::readyRead,
             this, &NetClient::onReplyReadyRead)
     connect(m_currentReply, &QNetworkReply::finished,
             this, &NetClient::onReplyFinished)

[Step 4] LangGraph Agent 处理
─────────────────────────────
Agent 端: agent_graph (create_agent)  [agent/src/agent/graphs/agent_graph.py:333-354]

  ① 接收消息 → System Prompt 合并历史
  ② before_model 中间件链:
     SummaryMiddleware   → 检查是否需要摘要
     ToolRetrievalMiddleware → RAG 语义检索筛选工具 + MCP 动态注入 + 执行拦截（3 钩子）
     AgentTraceMiddleware → 记录 token 预算
     LoopDefenseMiddleware → 检查步数/哈希/模式

  ③ LLM 推理 (DeepSeek Chat, temperature=0.3):
     → CoT 思考: "主人想查看桌面文件，应先用 list_directory 列出桌面内容..."
     → tool_calls: [{name: "list_directory", args: {path: "~/Desktop"}}]

  ④ after_model 中间件链（反向执行）:
     EmotionMiddleware → 解析情感
     ToolGuardMiddleware → Pydantic 参数校验
     SafetyPreFilterMiddleware → 安全检查（list_directory = auto → 放行）
     HumanInTheLoopMiddleware → confirm? → 否，直接放行

  ⑤ 工具执行:
     list_directory(path="~/Desktop") → "找到 5 个文件: note.txt, ..."

  ⑥ LLM 继续推理:
     → content: "主人桌面有这些文件: note.txt, ..."

[Step 5] SSE 事件流式推送
─────────────────────────
LangGraph Server → SSE events:

  event: metadata
  data: {"run_id": "..."}

  event: events
  data: {"event": "on_chat_model_start", ...}
  → 前端: agent_think → 思考面板 💭 "模型推理中..."

  event: events
  data: {"event": "on_tool_start", "name": "list_directory", ...}
  → 前端: agent_executing → 思考面板 🔧 "调用工具: list_directory"

  event: events
  data: {"event": "on_tool_end", "name": "list_directory", ...}
  → 前端: agent_executed → 思考面板 ✅ "工具完成: list_directory"

  event: messages/partial
  data: [{"content": "主人"}]
  → 前端: chatTokenReceived → 流式追加到对话区

  event: messages/partial
  data: [{"content": "主人桌面有这些文件: note.txt, ..."}]
  → 前端: chatTokenReceived → 继续追加

  event: messages/complete
  data: [{"content": "主人桌面有这些文件: note.txt, ..."}]
  → 前端: chatDone → finishStreaming + finishThinking

[Step 6] 前端 SSE 解析
──────────────────────
NetClient::onReplyReadyRead()
  → processSseChunk(chunk)

  ① 追加到 m_sseBuffer
  ② 按 \r\n\r\n 分割完整 SSE 事件块
  ③ 解析 event: 和 data: 行
  ④ → processSseEvent(eventType, data)

     分发逻辑:

     ┌─────────────────────────────────────────────────────────┐
     │ eventType               → 处理                           │
     │─────────────────────────────────────────────────────────│
     │ "metadata"              → 忽略 (run_id)                  │
     │ "messages/metadata"     → 忽略 (模型元数据)               │
     │ "messages/partial"      → emit chatTokenReceived(content)│
     │ "messages/complete"     → emit chatDone(content)         │
     │ "events"                → 解析子事件:                     │
     │   on_chat_model_start   → emit agentEvent("agent_think") │
     │   on_tool_start         → emit agentEvent("agent_exec")  │
     │   on_tool_end           → emit agentEvent("agent_exec")  │
     │ "interrupt"             → emit agentEvent("agent_confirm")│
     │ "error"                 → emit chatError(data)           │
     └─────────────────────────────────────────────────────────┘

[Step 7] View 消费流式事件
───────────────────────────
★ ChatWindow::sendInput() — disconnect → connect → call:

  disconnect(dc, &DataCenter::chatTokenReceived, this, nullptr);
  connect(dc, &DataCenter::chatTokenReceived, this, [this](...) { appendMessage(...); });
  // ... chatDone, chatError, agentEvent 同理
  dc->sendChatMessageAsync(m);
  // 流式替换策略: 每收到新 token → 删除旧气泡 → 插入新累积文本

  dc->chatDone → MainWindow::m_speech.say(fullText)
    // TTS 语音播报（MainWindow 保留此连接）

═══════════════════════════════════════════════════════════════════════════════
                       一次完整的对话交互完成！
═══════════════════════════════════════════════════════════════════════════════
```

**关键设计点：**
- **单 SSE 流复用**：所有 token、工具事件、审批都走同一条 SSE 连接
- **View 直接调用 DataCenter**：ChatWindow 不发射中间信号，而是直接调用 `DataCenter::instance()->sendChatMessageAsync()`，对标 findFriend 的 `DataCenter::GetInstance()->SendTextMessageAsync()`
- **逆发射信号模式**：NetClient 通过 `emit m_dataCenter->chatXxx()` 发射 DataCenter 的信号，UI 直接监听 DataCenter 信号
- **流式 token 累积替换**：ChatWindow 使用 `m_streamAnchor` 记录流式起始位置
- **流结束再 TTS**：`chatDone` 信号触发 `SpeechPlayer::say()`，MainWindow 保留此连接

---

## 7. 全流程详解三：Agent 工具调用 — 安全沙箱 + HITL 审批

```
═══════════════════════════════════════════════════════════════════════════════
用户要求 "帮我把桌面上的 temp.txt 删掉" — 高风险操作需审批
═══════════════════════════════════════════════════════════════════════════════

[Step 1] LLM 推理 → 决定调用 delete_file
─────────────────────────────────────────
Agent 收到消息 → CoT 思考:
  "主人要删除 temp.txt。delete_file 是 confirm 级别工具，系统会弹窗让主人确认。
   路径是 C:/Users/xxx/Desktop/temp.txt。"

  tool_calls: [{name: "delete_file", args: {path: "C:/Users/xxx/Desktop/temp.txt"}}]

[Step 2] 中间件安全链 —— after_model（反向执行）
─────────────────────────────────────────────────
agent_graph.py → create_agent middleware 链，after_model 反向执行:

  ① EmotionMiddleware:
     解析 LLM 回复 → 无情感标签，跳过

  ② ToolGuardMiddleware:  [agent/src/agent/middleware/tool_guard.py]
     Pydantic 参数二次校验:
       path 字段 → 检查类型 str ✓
       path 字段 → 检查路径黑名单:
         ❌ C:/Windows/System32  → blocked
         ✓ C:/Users/xxx/Desktop → 通过
       校验通过 ✓

  ③ SafetyPreFilterMiddleware:  [agent/src/agent/middleware/safety_filter.py]
     查询 TOOL_RISK 表:
       "delete_file" → "confirm" 级别
       confirm 级 → 放行（不在此截断，留给 HITL 处理）
       blocked 级 → 拦截注入 error ToolMessage

  ④ ★ HumanInTheLoopMiddleware (官方):  [agent/src/agent/graphs/agent_graph.py:346-349]
     查询 interrupt_on 配置:
       "delete_file" → interrupt_on = True  (来自 _build_interrupt_on)
       → interrupt() 暂停执行
       → LangGraph Platform 推送 SSE: event: interrupt

[Step 3] ChatWindow 接收审批中断 → 显示审批栏
───────────────────────────────────────────────
ChatWindow::sendInput() 的 agentEvent handler 中:

  if (t == "agent_confirm_required")
      showApproval(approvalId, tool, params);

ChatWindow 显示审批栏:
  ⚠ 需要批准: delete_file {"path":"..."}
  [✓ 批准]  [✗ 拒绝]

[Step 4] 用户做出审批决策 → 直接调 DataCenter
───────────────────────────────────────────────
ChatWindow 构造函数中:

  connect(&m_approveBtn, &QPushButton::clicked, [this]() {
      DataCenter::instance()->resumeRunAsync(true);  clearApproval();
  });
  connect(&m_rejectBtn, &QPushButton::clicked, [this]() {
      DataCenter::instance()->resumeRunAsync(false); clearApproval();
  });

[Step 5] 恢复 LangGraph 执行
────────────────────────────
DataCenter::resumeRunAsync(approved)
  → m_netClient->resumeRun(approved)

  ① cancelStream() — 取消当前 SSE 流
  ② 构造 resume 请求:
     POST /threads/{threadId}/runs/stream
     body: {
       "assistant_id": "agent",
       "command": {"resume": "approved"},  // 或以 null 表示拒绝
       "config": {...},
       "stream_mode": ["messages", "events"]
     }
  ③ 连接新 SSE 流信号槽

Agent 端:
  如果 approved=true  → 工具继续执行，delete_file 删除文件
  如果 approved=false → 注入拒绝 ToolMessage，LLM 体面解释

[Step 6] 安全沙箱三层防护回顾
─────────────────────────────
SafetyGuard  [agent/src/agent/safety.py]

  ┌─────────────────────────────────────────────────────┐
  │  第一层: classify() — 风险分级                        │
  │    auto    → 只读操作（read/list/search）              │
  │    confirm → 写操作/联网（delete/write/shell/...）    │
  │    blocked → 高危操作（rm -rf /, format, ...）        │
  │                                                       │
  │  第二层: validate() — 参数校验                         │
  │    路径穿越检测: "../" 与绝对路径拼接                    │
  │    危险命令正则: rm -rf /, chmod 777, shutdown, fork │
  │    路径黑名单: C:/Windows, .ssh, AppData/Roaming      │
  │                                                       │
  │  第三层: 运行时限制                                     │
  │    Shell 超时: 30s                                    │
  │    文件读取上限: 50MB                                  │
  └─────────────────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
                    安全审批流程完成 — 工具已在用户确认后执行
═══════════════════════════════════════════════════════════════════════════════
```

---

## 8. 全流程详解四：RAG 知识库检索 —— 6 节点增强流水线

```
═══════════════════════════════════════════════════════════════════════════════
用户问 "项目文档里的部署步骤是什么？" → 6 节点 RAG 流水线 → 结构化回答
═══════════════════════════════════════════════════════════════════════════════

Agent 判断需要调 query_knowledge_base → 触发 rag_graph 子图

[Node 1] analyze_query — 查询分析
───────────────────────────────────
rewrite_query.py  [agent/src/agent/node/rag_query/rewrite_query.py]

  ① 查询类型分类:
     "项目文档里的部署步骤是什么？"
     → 类型: precise（精确查找特定步骤）
     → 关键词提取: ["部署", "步骤", "项目文档"]

  ② 子查询拆解:
     原问题为单查询，无需拆分

  ③ step-back 抽象:
     原问题: "部署步骤是什么？"
     step-back: "部署配置有哪些？"（更宽泛的相关问题，扩大检索面）

[Node 2] hyde — 假设文档生成（动态触发）
─────────────────────────────────────────
hyde.py  [agent/src/agent/node/rag_query/hyde.py]

  因为是 precise 类型长查询 → 跳过 HyDE（动态按需触发策略）
  // 短查询/关键词型会生成假设答案作为稠密检索锚点

[Node 3] retrieve — 增强混合检索
─────────────────────────────────
retrieve.py  [agent/src/agent/node/rag_query/retrieve.py]
rag/retriever.py  [agent/src/agent/rag/retriever.py]

  ① 自适应查询分类 → 确定融合权重:
     precise（精确查找）→ dense:0.20, sparse:0.80

  ② 稠密检索（Redis HNSW）:
     查询向量化 (m3e-base, 768维) → HNSW 近似最近邻 → 20 候选

  ③ 稀疏检索（PostgreSQL tsquery）:
     tsquery: '部署 & 步骤 & 项目 & 文档'
     → ts_rank 相关性评分 (GIN 索引) → 20 候选

  ④ 加权 RRF (Reciprocal Rank Fusion, k=60):
     RRF_score = Σ 1/(k + rank_i)
     dense 权重 0.20, sparse 权重 0.80
     → 融合排序 → Top-15 候选 chunk

[Node 4] rerank — 动态阈值重排序
─────────────────────────────────
rerank.py  [agent/src/agent/node/rag_query/rerank.py]
rag/reranker.py  [agent/src/agent/rag/reranker.py]

  ① Cross-Encoder (BGE-Reranker-v2-m3) 对 15 个候选打分
  ② ★ v2 新特性: 动态阈值:
     max_score = 0.92 (假设最高分)
     threshold = 0.92 × 0.5 = 0.46
     selected = 所有 score ≥ 0.46 的 chunk
     → 结果: 7 个 chunk 通过

  ③ 兜底逻辑:
     if len(selected) < min_k(3) → 取 top 3
     if len(selected) > max_k(12) → 截断至 12

[Node 5] compress — 上下文压缩
───────────────────────────────
compress.py  [agent/src/agent/node/rag_query/compress.py]
rag/compressor.py  [agent/src/agent/rag/compressor.py]

  ① 语义去重 (SequenceMatcher):
     比较相邻 chunk 的相似度 → 删除相似度 > 0.85 的重复

  ② 分数感知截断:
     按 rerank_score 降序 → 累加 token 数
     → 达到 4000 token 预算时截断
     → 优先保留高分 chunk

  ③ 来源标注:
     chunk → "【来源: 项目部署文档.md, 第3章】"

[Node 6] generate_rag — 结构化回答
───────────────────────────────────
generate_rag.py  [agent/src/agent/node/rag_query/generate_rag.py]

  LLM 生成:
    ## 回答
    部署步骤如下:
    1. 配置环境变量 (.env)
    2. 安装依赖: pip install -e ".[dev]"
    3. 启动服务: langgraph dev
    ...

    ## 来源
    - 项目部署文档.md, 第3章
    - README.md, 快速开始部分

→ 结果被 agent_graph 的 LLM 包装为猫娘语气后返回前端

═══════════════════════════════════════════════════════════════════════════════
                    RAG 查询完成 — 6 节点流水线耗时 ~1-2s
═══════════════════════════════════════════════════════════════════════════════
```

**策略对照：**

| 策略 | 解决的问题 | 实现模块 |
|------|-----------|---------|
| 查询分析（分类+拆解+关键词） | 口语→精确检索词，复合→子查询链 | `rewrite_query.py` |
| 自适应查询分类 | 语义型/精确型需要不同的融合权重 | `retriever.py` |
| 加权 RRF 融合 | 稠密/稀疏分数量纲不同 | `retriever.py` (k=60) |
| HyDE | 短查询与长文档的向量空间鸿沟 | `hyde.py` (动态触发) |
| 动态阈值重排序 | 固定 top-k 太小浪费/太大噪音 | `reranker.py` (v2) |
| 语义去重 | 重叠分块导致近似重复 | `compressor.py` (SequenceMatcher) |
| 分数感知截断 | 简单截断丢掉高分 chunk | `compressor.py` (Token 预算 4000) |

---

## 9. 全流程详解五：RAG 文档摄入 —— 8 节点处理流水线

```
═══════════════════════════════════════════════════════════════════════════════
用户拖放 PDF 到知识库窗口 → 8 节点流水线 → 双写 Redis + PostgreSQL
═══════════════════════════════════════════════════════════════════════════════

[Node 1] parse — 多格式文档解析
────────────────────────────────
parse_doc.py  [agent/src/agent/node/rag_ingest/parse_doc.py]
rag/parser.py  [agent/src/agent/rag/parser.py]

  根据文件扩展名选择引擎:
    .pdf  → PyMuPDF (主) + pdfplumber (表格回退)
            文本<50字符 → 渲染为图像 → OCR 提取 (扫描版回退)
    .docx → python-docx
    .md   → 直接读取 UTF-8
    .txt  → 直接读取 (尝试 UTF-8 / GBK / Latin-1)
    URL   → httpx 异步抓取 + html2text 转 Markdown
    图片  → OCR 直接提取

[Node 2] preprocess — 九步清洗管道
───────────────────────────────────
preprocess_doc.py  [agent/src/agent/node/rag_ingest/preprocess_doc.py]
rag/preprocessor.py  [agent/src/agent/rag/preprocessor.py]

  ① 控制字符过滤 (保留换行/制表符)
  ② 多余空行合并 (3+ → 2)
  ③ 引用标记去除 (">" 开头行)
  ④ 页眉页脚清除 (重复的短行模式)
  ⑤ 页码去除
  ⑥ 噪声字符清理
  ⑦ 断行修复 (句中断行合并)
  ⑧ 空白段清理
  ⑨ 全角半角统一

[Node 3] chunk — 语义分块
──────────────────────────
chunk_doc.py  [agent/src/agent/node/rag_ingest/chunk_doc.py]
rag/chunker.py  [agent/src/agent/rag/chunker.py]

  策略: 在空行（段落边界）处切分
  代码块识别: ``` 标记的区域保持完整，自动标记语言
  目标大小: ~512 tokens/chunk

[Node 4] overlap — 语义重叠注入
────────────────────────────────
overlap_chunk.py  [agent/src/agent/node/rag_ingest/overlap_chunk.py]

  相邻块在语义边界处注入 10-20% 重叠窗口 (约 64-128 tokens)
  不是机械的固定字符数重叠，而是在段落边界前截取

[Node 5] enrich — 五维元数据增强
─────────────────────────────────
enrich_chunk.py  [agent/src/agent/node/rag_ingest/enrich_chunk.py]

  ① 结构位置: 第几章/第几节/页码
  ② 章节路径: 父章节→子章节 层级
  ③ 相邻上下文: 前后 chunk 的摘要
  ④ 关键词: LLM 提取 3-5 个关键词
  ⑤ 文档上下文: 文件名、创建时间、类型

[Node 6] validate — 六维质量过滤
─────────────────────────────────
validate_chunk.py  [agent/src/agent/node/rag_ingest/validate_chunk.py]

  ① 空块检测 → 剔除
  ② 最短长度校验 (< 20 字符 → 剔除)
  ③ 噪声比例 (> 50% 特殊字符 → 剔除)
  ④ 语义断裂检测 (句子中间截断 → 标记)
  ⑤ 近似重复 (与前一块相似度 > 0.9 → 剔除)
  ⑥ 超长截断 (> 2000 tokens → 截断)

[Node 7] embed — 批量向量嵌入
──────────────────────────────
embed_chunk.py  [agent/src/agent/node/rag_ingest/embed_chunk.py]

  模型: moka-ai/m3e-base (768维, ~400MB, 惰性加载)
  执行: asyncio.to_thread 卸载到线程池
  批量: 32 chunks/batch

[Node 8] store — 双写持久化
────────────────────────────
store_chunk.py  [agent/src/agent/node/rag_ingest/store_chunk.py]
rag/store.py  [agent/src/agent/rag/store.py]

  Redis HNSW (稠密热缓存):
    key: chunk:{doc_id}:{chunk_idx}
    vector: [768 float32]
    metadata: {text, source, chapter, ...}

  PostgreSQL pgvector (持久化):
    INSERT INTO chunks (doc_id, chunk_idx, embedding, text, metadata)
    VALUES (...)

  PostgreSQL tsvector (稀疏检索):
    tsvector 列自动从 text 生成
    GIN 索引加速 ts_rank 排序

  去重: MD5 文件哈希前 16 位 → 重复文档自动跳过（幂等导入）
  容错: 多文件摄入时单文件失败不阻塞

═══════════════════════════════════════════════════════════════════════════════
                    文档摄入完成 — 可被 RAG 查询检索
═══════════════════════════════════════════════════════════════════════════════
```

---

## 10. 全流程详解六：Agent 中间件执行链

这是 Agent 每次推理的**完整执行流水线**。10 个中间件按钩子分 5 个阶段。

```
═══════════════════════════════════════════════════════════════════════════════
Agent 中间件执行链 — create_agent 内置钩子
═══════════════════════════════════════════════════════════════════════════════

[Phase 1] before_model — 模型推理前
─────────────────────────────────────
执行顺序: Summary → ToolRetrieval → AgentTrace → LoopDefense

  ① SummaryMiddleware  [agent/src/agent/middleware/summary.py]
     ├── 检查 messages 数量
     ├── ≤ 4 轮消息 → 不做处理
     └── > 4 轮消息:
           ├── 最近 4 轮 → 保留原文
           ├── 更早轮次 → LLM 生成摘要
           ├── 合并摘要 → trim 到 MAX_CONTEXT_TOKENS
           └── 注入摘要 SystemMessage

  ② ToolRetrievalMiddleware  [agent/src/agent/middleware/tool_retrieval.py]
     ├── RAG 语义检索工具（24→~8）
     ├── 根据用户意图匹配最相关工具
     └── 过滤结果写入 state._active_tools

  ③ AgentTraceMiddleware  [agent/src/agent/middleware/trace.py]
     ├── 初始化/更新 token 预算
     └── 记录当前步数

  ④ LoopDefenseMiddleware  [agent/src/agent/middleware/loop_defense.py]
     ├── 步数预算检查 (默认 ≤ 50 步)
     ├── Agent Action 哈希去重检查
     └── 模式匹配（连续相同操作 → 疑似死循环）

[Phase 2] LLM 推理
───────────────────
DeepSeek Chat (temperature=0.3)
  → CoT 思考 + tool_calls / 直接回复

[Phase 3] after_model — 模型推理后（反向执行）
────────────────────────────────────────────────
注册顺序: [..., HITL, SafetyPreFilter, ToolGuard, Emotion]
反向执行: Emotion → ToolGuard → SafetyPreFilter → HITL → ...

  ⑤ EmotionMiddleware  [agent/src/agent/middleware/emotion.py]
     ├── 解析 AI 回复文本
     ├── 情感分类: happy/sad/neutral/excited/...
     └── 写入 state["emotion"] → 前端选择贴纸动画

  ⑥ ToolGuardMiddleware  [agent/src/agent/middleware/tool_guard.py]
     ├── Pydantic 模型对 tool_calls 参数二次校验
     ├── Schema 约束检查（类型/范围/必填）
     └── 校验失败 → 注入错误 ToolMessage

  ⑦ SafetyPreFilterMiddleware  [agent/src/agent/middleware/safety_filter.py]
     ├── 查询 TOOL_RISK 表
     ├── blocked 级 → 注入 error ToolMessage（硬拦截）
     └── confirm/auto 级 → 放行

  ⑧ HumanInTheLoopMiddleware (官方)
     ├── 查询 interrupt_on 配置
     ├── True → interrupt() 暂停 SSE 流
     └── False → 直接放行

  ⑨ ErrorRecoveryMiddleware  [agent/src/agent/middleware/error_recovery.py]
     ├── 检测工具执行错误
     ├── 构建错误反馈信息
     └── 触发状态反思（引导 LLM 修正）

  ⑩ LoopDefenseMiddleware (after_model 阶段)
     ├── 记录本步执行结果
     ├── 更新哈希去重集合
     └── 更新语义相似度跟踪

[Phase 4] wrap_tool_call — 工具调用包装（嵌套）
────────────────────────────────────────────────
嵌套结构: AgentTrace( LoopDefense( ErrorRecovery( ToolGuard( handler ) ) ) )

  工具实际执行过程:
    ① ToolGuard: 最后一次参数快照校验
    ② ErrorRecovery: 捕获异常 → 构建修复反馈
    ③ LoopDefense: 记录耗时 + 输出哈希
    ④ AgentTrace: 记录工具名 + 耗时 + 消耗

[Phase 5] after_agent — Agent 完成一轮后
───────────────────────────────────────────
  SummaryMiddleware (after_agent 钩子):
    → 保存本轮摘要到 InMemoryStore
    → 持久化对话上下文（跨 thread）

═══════════════════════════════════════════════════════════════════════════════
                    中间件链一次完整执行结束 — 返回 Phase 1
═══════════════════════════════════════════════════════════════════════════════
```

---

## 11. 全流程详解七：死循环治理 + 自愈修复

```
═══════════════════════════════════════════════════════════════════════════════
Agent 陷入死循环 → 四道防线逐级拦截 → 自愈恢复
═══════════════════════════════════════════════════════════════════════════════

[防线 1] 步数预算 (Step Budget)
────────────────────────────────
LoopDefenseMiddleware  [agent/src/agent/middleware/loop_defense.py]

  state._step_count 每次 before_model 递增
  → 达到 50 步: 注入 SystemMessage "已达到最大步数限制，请总结当前结果并结束"
  → 达到 60 步: 强制终止，返回错误

[防线 2] 哈希去重 (Action Hash Dedup)
───────────────────────────────────────
  每步执行的 (tool_name, tool_args) → MD5 哈希
  → 同一哈希连续出现 3 次 → stuck_level = 1
  → 注入 "你似乎重复执行了相同操作，请尝试不同的方法"

[防线 3] 语义相似度检测 (Semantic Similarity)
───────────────────────────────────────────────
  比较连续 LLM 回复的语义向量 (m3e-base)
  → 连续 3 步相似度 > 0.9 → stuck_level += 1
  → 注入 "你的策略没有实质变化，请重新思考问题"

[防线 4] 错误模式匹配 (Pattern Matching)
──────────────────────────────────────────
  正则匹配 LLM 输出:
    "I'm sorry" / "我无法" / "抱歉" 连续出现
    → stuck_level += 1
    → 注入 "请停止重复相同内容，尝试用具体工具解决问题"

[分级干预] 根据 stuck_level
─────────────────────────────
  stuck_level 0: 正常执行
  stuck_level 1: 温和提醒
  stuck_level 2: 强烈建议改变策略
  stuck_level 3: 注入更多上下文 + Few-shot 纠正示例
  stuck_level 4: ★ 强制回滚到上次成功状态 + 更换工具组合

[自愈修复] ErrorRecoveryMiddleware  [agent/src/agent/middleware/error_recovery.py]
─────────────────────────────────────────────────────────────────────────────────
  工具执行返回错误 → 构建结构化错误反馈:
    {
      "error_type": "ToolExecutionError",
      "tool": "write_file",
      "message": "Permission denied: C:/Windows/System32/test.txt",
      "suggestion": "该路径受系统保护，请选择用户目录下的路径"
    }
  → LLM 收到反馈 → 修正参数 → 重新调用

═══════════════════════════════════════════════════════════════════════════════
```

---

## 12. 全流程详解八：会话管理与 SSE 流生命周期

```
═══════════════════════════════════════════════════════════════════════════════
用户切换会话 / 新建会话 / 淘汰旧会话
═══════════════════════════════════════════════════════════════════════════════

[场景 A] 新建会话
─────────────────
ChatWindow "＋ 新对话" 按钮 → disconnect→connect→call:
  disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
  connect(dc, &DataCenter::conversationChanged, ...);
  disconnect(dc, &DataCenter::conversationListUpdated, this, nullptr);
  connect(dc, &DataCenter::conversationListUpdated, ...);
  dc->newConversationAsync();

DataCenter::newConversationAsync()
  ① m_conversationMgr->save()
  ② m_netClient->createNewThread() — 生成新 UUID
  ③ m_conversationMgr->addConversation(threadId, "新对话")
  ④ emit conversationChanged() + conversationListUpdated()
     → ChatWindow 接收: setConversationTitle() + setConversationList()

[场景 B] 切换会话
─────────────────
ChatWindow 下拉框 → disconnect→connect→call:
  disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
  connect(dc, &DataCenter::conversationChanged, ...);
  dc->switchConversationAsync(idx);

DataCenter::switchConversationAsync(index)
  ① m_netClient->cancelStream()
  ② m_conversationMgr->switchToConversation(threadId)
  ③ emit conversationChanged(threadId, title)
     → ChatWindow 接收: setConversationTitle()

  ★ LangGraph Platform 自动恢复历史:
    下次发送消息时，后端根据相同的 thread_id 从 checkpointer
    恢复该线程的消息历史，LLM 可以看到完整上下文

[场景 C] 淘汰机制
─────────────────
ConversationManager::pruneIfNeeded()  [ConversationManager.cpp:181-205]

  当会话数超过 MAX_CONVERSATIONS(20):
    score = 10.0 / (daysSinceAccess + 1) + messageCount * 0.2
    → 按分数升序淘汰（最低分的先被删）
    → 始终保留当前会话 (m_currentThreadId)

[场景 D] SSE 流生命周期
─────────────────────────
每次 sendChatMessage() 或 resumeRun() → cancelStream() + 新建 SSE 流
  → m_currentReply 始终只指向最新活跃流
  → 旧流被 abort() + deleteLater()
  → LangGraph 端因 thread_id 一致，状态自动衔接

═══════════════════════════════════════════════════════════════════════════════
```

---

## 13. Agent 工具全景速查

### 13.1 原子工具（19 个）

| 工具 | 风险级别 | 功能 | 关键约束 |
|------|---------|------|---------|
| `read_file` | auto | 读取文件（UTF-8） | 最大 50MB，路径黑名单保护 |
| `write_file` | confirm | 新建或覆盖写入文件 | 自动创建父目录 |
| `create_directory` | confirm | 创建目录（mkdir -p） | 已存在不报错 |
| `list_directory` | auto | 列出目录内容 | 支持递归模式 |
| `search_files` | auto | 按 glob/关键词搜索 | 并发 20 文件 |
| `move_file` | confirm | 移动/重命名文件 | 自动创建目标父目录 |
| `delete_file` | confirm | 永久删除文件 | 不支持删除目录 |
| `run_shell` | confirm | 执行 Shell 命令 | 30s 超时，危险模式拦截 |
| `screenshot` | auto | 截屏返回 Base64 PNG | 全屏/活动窗口两种 |
| `keyboard_type` | confirm | 模拟键盘输入 | 20ms 字符间隔 |
| `mouse_click` | confirm | 模拟鼠标点击 | 支持左/右/中键 |
| `get_system_info` | auto | CPU/内存/磁盘/进程 | CPU 采样 0.5s |
| `read_clipboard` | auto | 读剪贴板文本 | 仅文本 |
| `write_clipboard` | confirm | 写文本到剪贴板 | 覆盖原有内容 |
| `open_application` | confirm | 启动应用程序 | 非阻塞 |
| `find_window` | auto | 按标题查找窗口 | 子串匹配，最多 10 个 |
| `web_search` | confirm | DuckDuckGo 搜索 | 前 5 条 |
| `web_fetch` | confirm | 抓取网页纯文本 | 15s 超时，5000 字符截断 |
| `search_knowledge_base` | auto | 知识库检索（不调 LLM） | 混合检索 + 动态阈值 |

### 13.2 子图工具（5 个）

| 工具 | 背后子图 | 流程 | 适用场景 |
|------|---------|------|---------|
| `query_knowledge_base` | `rag_graph` | 查询分析→HyDE→检索→重排序→压缩→LLM | 深度理解文档 |
| `ingest_documents` | `rag_ingest_graph` | 解析→清洗→分块→重叠→丰富→校验→嵌入→存储 | 导入文档 |
| `execute_orchestrated_task` | `orchestrator_graph` | 规划→拆解→执行→汇总 | 多步骤有依赖 |
| `execute_supervised_task` | `supervisor_graph` | 主管分析→专家分配→综合 | 跨领域任务 |
| `execute_reflective_task` | `reflect_graph` | 执行→审查→修正 | 质量要求高 |

### 13.3 MCP 工具（动态发现）

| Server | 工具前缀 | 默认状态 |
|--------|---------|---------|
| `filesystem` | `mcp__filesystem__*` | disabled（需手动启用） |
| `memory` | `mcp__memory__*` | disabled |
| `brave-search` | `mcp__brave-search__*` | disabled |

> ★ **默认拒绝原则**: 不在 TOOL_RISK 白名单中的 MCP 工具默认需要用户确认后才执行。

---

## 14. 前端代码关键路径索引

| 文件 | 关键内容 |
|------|---------|
| [src/app/MainWindow.h](frontend/src/app/MainWindow.h) | MainWindow 声明 — UI 组件 + 动画 + 托盘 |
| [src/app/MainWindow.cpp](frontend/src/app/MainWindow.cpp) | 构造函数 — 窗口设置 + DataCenter 初始化 + setupConnections() |
| [src/network/NetClient.cpp](frontend/src/network/NetClient.cpp) | `sendChatMessage()` — ★ SSE 流式请求 + `processSseEvent()` |
| [src/state/DataCenter.h](frontend/src/state/DataCenter.h) | ★ Model 层核心 — 单例 + 持有 NetClient + 全部信号声明 |
| [src/state/DataCenter.cpp](frontend/src/state/DataCenter.cpp) | `sendChatMessageAsync()` 等 Async 方法 + `setupInternalConnections()` |
| [src/ui/ChatWindow.cpp](frontend/src/ui/ChatWindow.cpp) | ★ disconnect→connect→call — 每个调用点内联 DataCenter 信号 + `sendInput()` |
| [src/ui/KnowledgeWindow.cpp](frontend/src/ui/KnowledgeWindow.cpp) | `uploadFiles()` 等 — 直接调 DataCenter |
| [src/pet/PetWidget.cpp](frontend/src/pet/PetWidget.cpp) | 构造函数 — Spine 动画 + 气泡 + 拖拽 + `paintEvent()` |
| [src/pet/SpineRenderer.h](frontend/src/pet/SpineRenderer.h) | Spine v3.8 骨骼动画渲染器 |
| [src/state/ConversationManager.cpp](frontend/src/state/ConversationManager.cpp) | 会话持久化 + `pruneIfNeeded()` 淘汰策略 |
| [src/state/PetStatus.cpp](frontend/src/state/PetStatus.cpp) | 10s tick 宠物状态机 |
| [src/util/ThemeConstants.h](frontend/src/util/ThemeConstants.h) | Cream Latte 设计令牌 |
| [CMakeLists.txt](frontend/CMakeLists.txt) | CMake 构建配置 |
| [config.json](frontend/config.json) | 宠物配置 (名称/Spine路径/情绪映射) |

---

## 15. Agent 代码关键路径索引

| 文件 | 关键内容 |
|------|---------|
| [src/agent/graphs/agent_graph.py:333-354](agent/src/agent/graphs/agent_graph.py#L333-L354) | ★ `create_agent` — 统一 Agent 图入口 |
| [src/agent/graphs/agent_graph.py:58-173](agent/src/agent/graphs/agent_graph.py#L58-L173) | AGENT_SYSTEM_PROMPT — 猫娘人格 + CoT + Few-shot |
| [src/agent/graphs/agent_graph.py:206-228](agent/src/agent/graphs/agent_graph.py#L206-L228) | `_build_interrupt_on()` — HITL 配置映射 |
| [src/agent/graphs/agent_graph.py:180-199](agent/src/agent/graphs/agent_graph.py#L180-L199) | `_collect_all_tools()` — 工具收集 |
| [src/agent/graphs/rag_graph.py](agent/src/agent/graphs/rag_graph.py) | RAG 查询子图 (6 节点) |
| [src/agent/graphs/rag_ingest_graph.py](agent/src/agent/graphs/rag_ingest_graph.py) | RAG 摄入子图 (8 节点) |
| [src/agent/safety.py](agent/src/agent/safety.py) | ★ SafetyGuard — 三级安全沙箱 |
| [src/agent/tools/definitions.py](agent/src/agent/tools/definitions.py) | ★ 工具元数据注册中心 (单源事实) |
| [src/agent/tools/collection.py](agent/src/agent/tools/collection.py) | 工具收集 (ALL_TOOLS) |
| [src/agent/tools/registry.py](agent/src/agent/tools/registry.py) | 统一执行入口 execute_tool() |
| [src/agent/tools/subgraph.py](agent/src/agent/tools/subgraph.py) | 子图包装 (5 个子图→BaseTool) |
| [src/agent/tools/files.py](agent/src/agent/tools/files.py) | 文件操作 (7 个工具) |
| [src/agent/tools/shell.py](agent/src/agent/tools/shell.py) | Shell 命令执行 |
| [src/agent/tools/desktop.py](agent/src/agent/tools/desktop.py) | 桌面自动化 (截图/键盘/鼠标) |
| [src/agent/tools/system.py](agent/src/agent/tools/system.py) | 系统操作 (5 个工具) |
| [src/agent/tools/web.py](agent/src/agent/tools/web.py) | 网络操作 (搜索/抓取) |
| [src/agent/tools/rag.py](agent/src/agent/tools/rag.py) | 知识库检索工具 |
| [src/agent/middleware/summary.py](agent/src/agent/middleware/summary.py) | SummaryMiddleware — 对话摘要 |
| [src/agent/middleware/tool_retrieval.py](agent/src/agent/middleware/tool_retrieval.py) | ToolRetrievalMiddleware — RAG 工具筛选 |
| [src/agent/middleware/tool_guard.py](agent/src/agent/middleware/tool_guard.py) | ToolGuardMiddleware — Pydantic 校验 |
| [src/agent/middleware/safety_filter.py](agent/src/agent/middleware/safety_filter.py) | SafetyPreFilterMiddleware — blocked 拦截 |
| [src/agent/middleware/loop_defense.py](agent/src/agent/middleware/loop_defense.py) | LoopDefenseMiddleware — 死循环治理 |
| [src/agent/middleware/error_recovery.py](agent/src/agent/middleware/error_recovery.py) | ErrorRecoveryMiddleware — 自愈修复 |
| [src/agent/middleware/trace.py](agent/src/agent/middleware/trace.py) | AgentTraceMiddleware — Token 监控 |
| [src/agent/middleware/emotion.py](agent/src/agent/middleware/emotion.py) | EmotionMiddleware — 情感解析 |
| [src/agent/state/agent.py](agent/src/agent/state/agent.py) | AniPetState — 扩展 Agent 状态 |
| [src/agent/rag/retriever.py](agent/src/agent/rag/retriever.py) | ★ 混合检索 (自适应 RRF + HyDE + multi-query) |
| [src/agent/rag/reranker.py](agent/src/agent/rag/reranker.py) | ★ 动态阈值重排序 (v2) |
| [src/agent/rag/compressor.py](agent/src/agent/rag/compressor.py) | 语义去重 + 分数感知截断 |
| [src/agent/rag/store.py](agent/src/agent/rag/store.py) | Redis + PostgreSQL 双写 |
| [src/agent/rag/parser.py](agent/src/agent/rag/parser.py) | 多格式文档解析 |
| [src/agent/modes/react.py](agent/src/agent/modes/react.py) | ReAct 执行模式 |
| [src/agent/modes/reflect.py](agent/src/agent/modes/reflect.py) | 反思审查模式 |
| [src/agent/modes/orchestrator.py](agent/src/agent/modes/orchestrator.py) | 编排规划模式 |
| [src/agent/modes/supervisor.py](agent/src/agent/modes/supervisor.py) | 专家分配模式 |
| [src/agent/common/llm.py](agent/src/agent/common/llm.py) | DeepSeek LLM + m3e 嵌入 + CrossEncoder |
| [src/agent/config.py](agent/src/agent/config.py) | 配置读取 |
| [langgraph.json](agent/langgraph.json) | 7 个图的注册映射 |
| [mcp_servers.json](agent/mcp_servers.json) | MCP Server 配置 |
| [pyproject.toml](agent/pyproject.toml) | Python 项目依赖 |

---

## 16. 快速启动

### Agent 后端

```bash
cd agent

# 1. 安装依赖
pip install -e ".[dev]"

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env: 填入 DEEPSEEK_API_KEY, DATABASE_URL, REDIS_URL

# 3. 启动 LangGraph 开发服务器
langgraph dev
# → http://localhost:2024
# → LangGraph Studio: 可视化调试
```

### 前端桌面客户端

```bash
cd frontend

# 1. 编译 (需要 Qt 6.7+ 和 CMake >= 3.20)
cmake -B build -S . -G "Ninja" \
  -DCMAKE_PREFIX_PATH="C:/Qt/6.7.3/llvm-mingw_64"
cmake --build build

# 2. 运行
./build/anipet.exe
# 或者用 Qt Creator 打开 CMakeLists.txt 直接构建运行
```

### 完整启动流程

```
终端 1: cd agent && langgraph dev         → Agent 后端 :2024
终端 2: cd frontend && ./build/anipet.exe  → 桌面宠物启动
        → 自动检测到后端连接 ✅
        → 开始对话！
```

---

> **文档维护者**: lfz-coder
> **最后更新**: 2026-07-17 (v1.3 — MCP 动态注入 + RAG 检索链路修复)
> **详细文档**: 前端 [frontend/README.md](frontend/README.md) · Agent [agent/README.md](agent/README.md)
