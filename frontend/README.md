# AniPet Frontend v1.2

基于 **Qt 6 + Spine Runtime 3.8** 的桌面 AI 宠物客户端。采用 **MVC 三层分离架构**（对标 [findFriend/wChat](../../../findFriend/wChat/Client/ChatClient/)），通过 SSE 流式连接 LangGraph AI Agent。

---

## 目录

1. [架构总览](#1-架构总览)
2. [核心链路一：用户发消息 → AI 流式回复](#2-核心链路一用户发消息--ai-流式回复)
3. [核心链路二：HITL 审批（中断-恢复）](#3-核心链路二hitl-审批中断-恢复)
4. [核心链路三：后端连接检测](#4-核心链路三后端连接检测)
5. [核心链路四：会话新建与切换](#5-核心链路四会话新建与切换)
6. [核心链路五：宠物状态机](#6-核心链路五宠物状态机)
7. [核心链路六：知识库 / 语音 → Agent](#7-核心链路六知识库--语音--agent)
8. [设计令牌](#8-设计令牌)
9. [构建与运行](#9-构建与运行)

---

## 1. 架构总览

### 1.1 MVC 三层对照 findFriend

```
┌──────────────────────────────────────────────────────────────┐
│  View 层 (Qt Widgets)                                         │
│  ChatWindow · PetWidget · ControlPanel · KnowledgeWindow      │
│                                                               │
│  规则: connect DataCenter 响应信号，再调 XxxAsync()            │
│        ★ 对标 findFriend: connect + call 写在一起             │
└──────────────────────┬───────────────────────────────────────┘
                       │ 直接调用 + 信号接收
                       ▼
┌──────────────────────────────────────────────────────────────┐
│  Model 层 — DataCenter (单例)                                  │
│                                                               │
│  持有:  NetClient *m_netClient         ← 网络组件（非单例）     │
│         ConversationManager *m_conversationMgr                 │
│         PetStatus *m_petStatus                                 │
│                                                               │
│  对外:  sendChatMessageAsync(msg)    ← 所有异步方法用 Async 后缀│
│         resumeRunAsync(approved)                               │
│         newConversationAsync()                                 │
│         checkConnectionAsync()                                 │
│                                                               │
│  信号:  chatTokenReceived / chatDone / chatError               │
│         agentEvent / connectionChanged                         │
│         conversationChanged / hungryAlert / moodChanged        │
│         ↑ 由 NetClient 通过 emit m_dataCenter->signal() 发射   │
└──────────────────────┬───────────────────────────────────────┘
                       │ 委托
                       ▼
┌──────────────────────────────────────────────────────────────┐
│  Network 层 — NetClient (非单例)                               │
│                                                               │
│  持有:  DataCenter *m_dataCenter  ← 反向引用 Model 层          │
│         QNetworkAccessManager m_http                           │
│                                                               │
│  发送:  POST /threads/{id}/runs/stream  (JSON body)           │
│  接收:  SSE 增量解析 → emit m_dataCenter->chatXxx()            │
│                                                               │
│  规则: 不持有业务数据 · 不直接通知 UI · 一切走 DataCenter 信号  │
└──────────────────────┬───────────────────────────────────────┘
                       │ HTTP SSE
                       ▼
              ┌──────────────────────┐
              │  LangGraph Platform  │
              │  http://127.0.0.1:2024 │
              └──────────────────────┘
```

### 1.2 对标 findFriend 的关键对齐点

| 模式 | findFriend (wChat) | AniPet (v1.2) |
|------|-------------------|---------------|
| Model 层 | `model::DataCenter` 持有 `network::NetClient` | `DataCenter` 持有 `NetClient` |
| Network 层 | `NetClient` 持有 `DataCenter*` | `NetClient` 持有 `DataCenter*` |
| 通知机制 | `emit m_dataCenter->UserLoginDone(ok, reason)` | `emit m_dataCenter->chatDone(text)` |
| View 调用 | `DataCenter::GetInstance()->SendTextMessageAsync()` | `DataCenter::instance()->sendChatMessageAsync(msg)` |
| View 感知 | UI 直接拿 DataCenter 单例调异步方法 | ★ 完全一致 |
| 信号连接 | `MainWidget::InitSignalSlot()` | `disconnect → connect → call` 写在一起 |

---

## 2. 核心链路一：用户发消息 → AI 流式回复

最核心的链路，涉及 **View → DataCenter → NetClient → SSE → DataCenter 信号 → View** 的完整往返。

### 2.1 View 层：用户按下发送

**文件**: `src/ui/ChatWindow.cpp`

```cpp
void ChatWindow::sendInput()
{
    QString m = m_input.text().trimmed();
    if (m.isEmpty()) return;

    m_thinkingLog.clear(); m_thinkingPanel.hide(); m_thinkingVisible = false;
    appendMessage(QStringLiteral("你"), m);
    appendThinking(QStringLiteral("💭"), QStringLiteral("正在思考..."), Theme::kAccent);

    DataCenter *dc = DataCenter::instance();

    // ★ findFriend 模式：先 disconnect 旧连接，再 connect，再 call
    disconnect(dc, &DataCenter::chatTokenReceived, this, nullptr);
    connect(dc, &DataCenter::chatTokenReceived, this,
            [this](const QString &t) { appendMessage(m_petName, t, true); });
    disconnect(dc, &DataCenter::chatDone, this, nullptr);
    connect(dc, &DataCenter::chatDone, this,
            [this](const QString &) { finishThinking(); finishStreaming(); });
    disconnect(dc, &DataCenter::chatError, this, nullptr);
    connect(dc, &DataCenter::chatError, this,
            [this](const QString &e) { appendMessage(m_petName, e); });
    disconnect(dc, &DataCenter::agentEvent, this, nullptr);
    connect(dc, &DataCenter::agentEvent, this, ...);

    dc->sendChatMessageAsync(m);  // ★ 对标 findFriend: disconnect→connect→call 写在一起
    m_input.clear();
}
```

### 2.2 Model 层：DataCenter 处理

**文件**: `src/state/DataCenter.cpp`

```cpp
void DataCenter::sendChatMessageAsync(const QString &message)
{
    // 1. 连接检查
    if (!m_connected) {
        emit chatError(QStringLiteral("后端未连接，请先在 agent 目录运行 langgraph dev"));
        return;
    }

    // 2. 记录用户消息到会话管理器（标题生成 + 持久化）
    m_conversationMgr->recordMessage(message, true);
    emit conversationListUpdated();   // 通知 UI 刷新会话列表

    // 3. 委托网络层 ★ 对标 findFriend: DataCenter 只调 NetClient
    m_netClient->sendChatMessage(message);
}
```

### 2.3 Network 层：NetClient 发送 SSE 请求

**文件**: `src/network/NetClient.cpp`

```cpp
void NetClient::sendChatMessage(const QString &message)
{
    cancelStream();  // 取消上一个未完成的 SSE 流

    // 构造 JSON 请求体
    QJsonObject body;
    body["assistant_id"] = "agent";
    body["input"] = {{"messages", QJsonArray{{{"role", "user"}, {"content", message}}}}};
    body["config"] = {{"configurable", {{"thread_id", m_threadId}}}};
    body["stream_mode"] = QJsonArray{"messages", "events"};

    // 确保线程注册（fire-and-forget POST /threads）
    ensureThreadCreated();

    // POST /threads/{id}/runs/stream → 开启 SSE 流
    m_currentReply = m_http.post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
    m_accumulatedText.clear();

    connect(m_currentReply, &QNetworkReply::readyRead, this, &NetClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,  this, &NetClient::onReplyFinished);
}
```

**发出的 HTTP 请求**:
```
POST /threads/550e8400-e29b-41d4-a716-446655440000/runs/stream HTTP/1.1
Host: 127.0.0.1:2024
Content-Type: application/json
Accept: text/event-stream

{
  "assistant_id": "agent",
  "input": {"messages": [{"role": "user", "content": "帮我看看桌面有什么文件"}]},
  "config": {"configurable": {"thread_id": "550e8400-..."}},
  "stream_mode": ["messages", "events"]
}
```

### 2.4 Network 层：SSE 事件增量解析 + 分发

**文件**: `src/network/NetClient.cpp`

```
QNetworkReply::readyRead → onReplyReadyRead()
  → processSseChunk(chunk)
    → 按 \r\n\r\n 分割 SSE 事件块
    → 解析 event: 和 data: 字段
    → processSseEvent(eventType, data)
```

SSE 事件分发：

| eventType | 处理 |
|-----------|------|
| `messages/partial` | `emit m_dataCenter->chatTokenReceived(content)` |
| `messages/complete` | `emit m_dataCenter->chatDone(content)` |
| `events` (on_chat_model_start) | `emit m_dataCenter->agentEvent("agent_think", {})` |
| `events` (on_tool_start) | `emit m_dataCenter->agentEvent("agent_executing", {tool, ...})` |
| `events` (on_tool_end) | `emit m_dataCenter->agentEvent("agent_executed", {tool, result})` |
| `interrupt` | `emit m_dataCenter->agentEvent("agent_confirm_required", {id, tool, params})` |

**关键**: NetClient 不发射自己的业务信号，而是 `emit m_dataCenter->chatTokenReceived(text)`。这和 findFriend 的 `emit m_dataCenter->UserLoginDone(true, "")` 完全同模式。

### 2.5 DataCenter 内部：信号自连做数据维护

**文件**: `src/state/DataCenter.cpp`

```cpp
void DataCenter::setupInternalConnections()
{
    // chatDone → 自动记录 AI 回复到会话管理器
    connect(this, &DataCenter::chatDone, this, [this](const QString &text) {
        m_conversationMgr->recordMessage(text, false);
    });

    // connectionChanged → 更新内部 m_connected + 启停 15s 周期检测
    connect(this, &DataCenter::connectionChanged, this, [this](bool ok) { ... });
}
```

### 2.6 View 层：disconnect → connect → call

**文件**: `src/ui/ChatWindow.cpp`

严格遵循 findFriend LoginWidget 模式——`disconnect` 清除旧连接、`connect` 注册新 handler、`call` 发起请求，三者写在同一个调用点：

- **sendInput()**: `disconnect + connect(chatTokenReceived, chatDone, chatError, agentEvent)` → `sendChatMessageAsync()`
- **切换会话**: `disconnect + connect(conversationChanged)` → `switchConversationAsync()`
- **新建会话**: `disconnect + connect(conversationChanged, conversationListUpdated)` → `newConversationAsync()`
- **审批**: `resumeRunAsync(true/false)`（fire-and-forget，响应走 SSE 流）

### 2.7 流式渲染原理

ChatWindow 用 `m_streamAnchor` 记录流式气泡的起始位置：
- 每次新 token 到达 → 删除旧的流式气泡 → 插入新的完整累积文本
- 流结束时 `finishStreaming()` 用最终 Markdown 渲染版本覆盖

**MainWindow** 保留 `agentEvent("agent_done") → SpeechPlayer::say()` 用于 TTS 语音播报，以及 `chatDone → SpeechPlayer::say()`。其余所有 View ↔ DataCenter 连接全部在 ChatWindow 的各个调用点中按 `disconnect → connect → call` 模式内联处理。

### 2.8 完整时序图

```
用户按下 Enter
  │
  ▼
ChatWindow::sendInput()
  │ ① appendMessage("你", msg)            // 用户消息上屏
  │ ② appendThinking("💭", "正在思考...")   // 思考提示
  │ ③ DataCenter::instance()->sendChatMessageAsync(msg)  // ★ 直接调用
  │
  ▼
DataCenter::sendChatMessageAsync()
  │ ① if (!m_connected) → emit chatError → return
  │ ② m_conversationMgr->recordMessage(msg, true)
  │ ③ emit conversationListUpdated()
  │ ④ m_netClient->sendChatMessage(msg)
  │
  ▼
NetClient::sendChatMessage()
  │ ① cancelStream()
  │ ② 构造 JSON body
  │ ③ ensureThreadCreated()                     // POST /threads
  │ ④ POST /threads/{id}/runs/stream            // SSE 流开始
  │
  ▼ ════════════ Agent 处理中（LangGraph）════════════
  │
  ▼ SSE 事件陆续到达
  │
NetClient::onReplyReadyRead()
  → processSseChunk(chunk)
    → processSseEvent("messages/partial", data)
      → emit m_dataCenter->chatTokenReceived(content)
        │
        ▼ ChatWindow 自己连的槽
ChatWindow::appendMessage(petName, text, true)        // 流式更新气泡
        │
        ▼ 多次 messages/partial ...
        │
NetClient::processSseEvent("messages/complete", data)
  → emit m_dataCenter->chatDone(fullText)
    │
    ├─▶ DataCenter 自连: m_conversationMgr->recordMessage(text, false)
    │
    ├─▶ ChatWindow::finishThinking() + finishStreaming()  // Markdown 渲染
    │
    └─▶ MainWindow: m_speech.say(fullText)               // TTS 语音播报
```

---

## 3. 核心链路二：HITL 审批（中断-恢复）

当 Agent 执行高风险操作（如删除文件），LangGraph 会发出 `interrupt` SSE 事件，暂停执行等待用户审批。

### 3.1 SSE 事件 → DataCenter 信号

```cpp
// NetClient::processSseEvent()
if (eventType == "interrupt") {
    emit m_dataCenter->agentEvent("agent_confirm_required", {
        {"approval_id", obj["id"].toString()},
        {"tool", obj["name"].toString()},
        {"params", /* 工具参数 */}
    });
}
```

### 3.2 ChatWindow 收到信号 → 显示审批栏

在 `sendInput()` 中 `disconnect → connect` agentEvent 时处理：
```cpp
connect(dc, &DataCenter::agentEvent, this,
        [this](const QString &t, const QJsonObject &d) {
    if (t == "agent_confirm_required")
        showApproval(d["approval_id"].toString(), d["tool"].toString(), ...);
    // ... 其他 agent 事件
});
```

ChatWindow 审批栏显示 `⚠ 需要批准: delete_file` + `[✓ 批准]` `[✗ 拒绝]` 按钮。

### 3.3 用户点击 → 直接调 DataCenter

```cpp
// ChatWindow 构造函数中
connect(&m_approveBtn, &QPushButton::clicked, this, [this]() {
    DataCenter::instance()->resumeRunAsync(true);  // ★ 直接调 DataCenter
    clearApproval();
});
connect(&m_rejectBtn, &QPushButton::clicked, this, [this]() {
    DataCenter::instance()->resumeRunAsync(false);
    clearApproval();
});
```

### 3.4 DataCenter → NetClient 恢复执行

```cpp
// DataCenter
void DataCenter::resumeRunAsync(bool approved) { m_netClient->resumeRun(approved); }

// NetClient: 重新 POST /runs/stream，带 command.resume
void NetClient::resumeRun(bool approved) {
    cancelStream();
    body["command"] = {{"resume", approved ? "approved" : QJsonValue()}};
    m_currentReply = m_http.post(req, QJsonDocument(body).toJson(...));
}
```

```
审批链路（对标 findFriend，无中间层转发）:
  SSE interrupt → emit m_dataCenter->agentEvent("agent_confirm_required")
    → ChatWindow::showApproval()                    [ChatWindow 自己连 DataCenter]
    → 用户点击 [✓ 批准]
    → dc->resumeRunAsync(true)                      [ChatWindow 直接调 DataCenter]
    → NetClient::resumeRun(true) → POST /runs/stream (command.resume="approved")
    → Agent 继续执行 → 新 SSE 流返回结果
```

---

## 4. 核心链路三：后端连接检测

### 4.1 DataCenter 管理检测周期

**文件**: `src/state/DataCenter.cpp`

```cpp
void DataCenter::setupInternalConnections()
{
    // 启动 1 秒后首次检测
    QTimer::singleShot(1000, this, [this]() { m_netClient->pingHealth(); });

    // 15 秒周期检测（连接成功后才启动）
    healthTimer->setInterval(15000);
    connect(healthTimer, &QTimer::timeout, this, [this]() { m_netClient->pingHealth(); });
}
```

### 4.2 NetClient 发送 GET /ok

```cpp
void NetClient::pingHealth() {
    QNetworkReply *reply = m_http.get(QUrl(m_baseUrl + "/ok"));
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        bool ok = (reply->error() == QNetworkReply::NoError);
        emit m_dataCenter->connectionChanged(ok);  // ★ emit DataCenter 信号
    });
}
```

### 4.3 View 层响应

MainWindow 连接 `connectionChanged` → 气泡提示连接状态。（PetWidget 不直接连 DataCenter，由 MainWindow 转发。）

```
连接检测链路:
  QTimer → NetClient::pingHealth() → GET /ok
    → emit m_dataCenter->connectionChanged(ok)
      ├─▶ DataCenter 自连: 更新 m_connected + 启停 healthTimer
      └─▶ MainWindow: 气泡提示连接状态
```

---

## 5. 核心链路四：会话新建与切换

### 5.1 新建会话

用户点击 ChatWindow 的 `[＋ 新对话]`：

```cpp
// ★ findFriend 模式：disconnect → connect → call
connect(&m_newConvBtn, &QPushButton::clicked, this, [this]() {
    DataCenter *dc = DataCenter::instance();
    disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
    connect(dc, &DataCenter::conversationChanged, this, [this](...) { setConversationTitle(...); });
    disconnect(dc, &DataCenter::conversationListUpdated, this, nullptr);
    connect(dc, &DataCenter::conversationListUpdated, this, [this]() { ... });
    dc->newConversationAsync();
});
```

```cpp
// DataCenter
void DataCenter::newConversationAsync() {
    m_conversationMgr->save();
    m_netClient->createNewThread();
    m_conversationMgr->addConversation(m_netClient->threadId(), QStringLiteral("新对话"));
    emit conversationChanged(m_netClient->threadId(), QStringLiteral("新对话"));
    emit conversationListUpdated();
}
```

### 5.2 切换会话

用户在下拉框选择历史会话：

```cpp
// ★ findFriend 模式：disconnect → connect → call
connect(&m_convCombo, QOverload<int>::of(&QComboBox::currentIndexChanged),
        this, [this](int idx) {
    DataCenter *dc = DataCenter::instance();
    disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
    connect(dc, &DataCenter::conversationChanged, this,
            [this](const QString &, const QString &title) { setConversationTitle(title); });
    dc->switchConversationAsync(idx);
});
```

```cpp
void DataCenter::switchConversationAsync(int index) {
    auto list = m_conversationMgr->listConversations();
    if (index < 0 || index >= list.size()) return;
    const auto &conv = list.at(index);
    m_netClient->cancelStream();
    m_conversationMgr->switchToConversation(conv.threadId);
    emit conversationChanged(conv.threadId, conv.title);
}
```

### 5.3 会话淘汰策略

最大 20 个会话。评分公式: `score = 10.0 / (daysSinceAccess + 1) + messageCount * 0.2`。低分淘汰，始终保留当前活跃会话。

---

## 6. 核心链路五：宠物状态机

纯前端定时器驱动的状态机，不涉及网络。

```
PetStatus (每 10 秒 tick)
  m_hunger:  100 ──(-3)──▶ 0     ≤ 20 → emit hungryAlert()
  m_boredom:   0 ──(+4)──▶ 100   ≥ 70 → emit boredomAlert()

互动恢复:
  feed() → hunger  +30     pet() → boredom -25
```

DataCenter 转发 PetStatus 信号 → MainWindow 响应（气泡 + 动画）。

---

## 7. 核心链路六：知识库 / 语音 → Agent

两种输入源都复用主聊天链路，直接调用 `DataCenter::instance()->sendChatMessageAsync()`。

### 7.1 知识库

```cpp
// KnowledgeWindow — 直接调 DataCenter
void KnowledgeWindow::uploadFiles() {
    QString cmd = QStringLiteral("/import");
    for (const auto &f : files) cmd += QStringLiteral(" \"") + f + QStringLiteral("\"");
    DataCenter::instance()->sendChatMessageAsync(cmd);  // ★ 直接调用
}
```

### 7.2 语音唤醒

```
用户说话 → VoiceManager 检测 → emit voiceCommandDetected("搜索桌面文件")
  → MainWindow: dc->sendChatMessageAsync("搜索桌面文件")  // 复用主聊天 SSE 链路
```

---

## 8. 设计令牌

**文件**: `src/util/ThemeConstants.h`

| 令牌 | 值 | 用途 |
|------|-----|------|
| `kAccent` | `"#D4956B"` | 主题色（暖棕） |
| `kBgPrimary` | `"#FFFAF5"` | 主背景（暖白） |
| `kBgCard` | `"#FFF5EC"` | 卡片背景 |
| `kBorder` | `"#E8D5C4"` | 边框色 |
| `kTextPrimary` | `"#5D4037"` | 主文字色 |
| `kSuccess` | `"#66BB6A"` | 成功绿 |
| `kWarning` | `"#FFA726"` | 警告橙 |
| `kDanger` | `"#EF5350"` | 危险红 |
| `kRadiusPill` | `16` | 胶囊圆角 |
| `kFontBody` | `13` | 正文字号 |
| `kAnimFadeIn` | `400` | 淡入时长 ms |

---

## 9. 构建与运行

### 环境

- Windows 10/11, Qt 6.7+ (llvm-mingw), CMake >= 3.20, C++17

### 编译

```bash
cd frontend
cmake -B build -S . -G "Ninja" -DCMAKE_PREFIX_PATH="C:/Qt/6.7.3/llvm-mingw_64"
cmake --build build
```

### 运行

```bash
# 1. 启动后端
cd agent && langgraph dev     # 默认 http://127.0.0.1:2024

# 2. 启动前端
./build/anipet.exe
```

### 项目结构

```
frontend/src/
├── main.cpp                    # QApplication + MainWindow
├── app/MainWindow.h/.cpp       # 组装层（窗口管理、托盘、动画、PetWidget/SpeechPlayer 连接）
├── state/DataCenter.h/.cpp     # ★ Model 层核心（单例，持有 NetClient + ConversationManager + PetStatus）
├── state/ConversationManager   # 会话持久化（JSON 文件 + 淘汰策略）
├── state/PetStatus.h/.cpp      # 宠物状态机（饥饿/无聊 定时器）
├── network/NetClient.h/.cpp    # ★ Network 层（HTTP SSE，emit m_dataCenter->signal()）
├── pet/PetWidget.h/.cpp        # 桌面宠物（Spine 动画 + 气泡 + 交互）
├── pet/SpineRenderer.h/.cpp    # Spine v3.8 骨骼动画渲染
├── pet/SpriteRenderer.h/.cpp   # 程序化矢量回退渲染
├── pet/DragHandler.h/.cpp      # 拖拽/点击手势识别
├── ui/ChatWindow.h/.cpp        # 流式对话窗口（Markdown + 思考面板）★ disconnect→connect→call
├── ui/ControlPanel.h/.cpp      # 控制面板（横向边栏 + QStackedWidget）
├── ui/SettingsDialog.h/.cpp    # 设置面板（Spine 角色/情绪映射/MCP 服务器管理）
├── ui/KnowledgeWindow.h/.cpp   # 知识库管理（直接调 DataCenter）
├── audio/SpeechPlayer.cpp      # WAV 音效 + TTS 语音合成
├── audio/VoiceManager.cpp      # 语音唤醒管理
└── util/ThemeConstants.h       # Cream Latte 设计令牌
```

> **文档维护者**: lfz-coder · **最后更新**: 2026-07-17 (v1.3 — MCP 配置 UI)
