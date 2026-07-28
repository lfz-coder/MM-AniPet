/**
 * @file    NetClient.h
 * @brief   LangGraph Platform API 客户端 —— SSE 流式通信 + 会话线程持久化
 * @details
 * MVC 架构中的 Network 层（对标 findFriend 项目的 network::NetClient），
 * 由 DataCenter 持有（非单例），负责与 LangGraph 后端的所有 HTTP 通信。
 *
 * 【通信协议】
 * - LangGraph Platform API（默认 http://localhost:2024）
 * - 启动方式：cd agent && langgraph dev（启动 LangGraph 开发服务器）
 * - 聊天消息使用 SSE（Server-Sent Events）流式传输
 * - 其他操作使用标准 REST API（GET/POST）
 *
 * 【SSE 流式通信流程】
 *   1. sendChatMessage(message) → POST /threads/{threadId}/runs/stream
 *      stream_mode: ["messages", "updates", "custom"]
 *   2. 服务器返回 SSE 事件流：
 *      event: messages/partial   → 流式 token（逐字返回）
 *      event: messages/complete  → 消息完成（含完整回复内容）
 *      event: updates            → 节点状态更新（展示思考过程）
 *      event: custom             → 自定义事件（中间件 6 种 phase + v2 新增 12 种 type：
 *                                 step: model_start/model_end/tool/emotion/defense/context
 *                                 v2:  tool_progress/shell_output/mode_stage/
 *                                      query:stage/query:result/ingest:stage/
 *                                      ingest:chunk_progress/ingest:error/
 *                                      retrieval/validation/recovery/sandbox）
 *      event: interrupt          → 中断审批（human-in-the-loop）
 *      event: error              → 错误信息
 *   3. NetClient 解析 SSE 帧 → emit m_dataCenter->signal() → View 更新
 *
 * 【会话线程管理】
 * - 每个对话对应一个 threadId（UUID）
 * - createNewThread() 创建新线程，旧线程保留在服务端
 * - ensureThreadCreated() 确保首次发送消息前已有 threadId
 *
 * 【中断与审批（Human-in-the-loop）】
 * - cancelStream() → 取消当前 SSE 流（abort QNetworkReply）
 * - resumeRun(approved) → POST /threads/{threadId}/runs/{runId}/resume
 *   携带 approval 字段，true=批准 false=拒绝
 *
 * 【错误处理】
 * - QNetworkReply::errorOccurred → emit chatError(errorString)
 * - HTTP 非 2xx → emit chatError("HTTP {status}: {body}")
 * - 网络不可达 → emit connectionChanged(false)（通过 pingHealth 检测）
 *
 * 架构特点：
 * - 非单例：由 DataCenter 实例化并持有，便于测试和替换
 * - 信号转发：NetClient 通过 m_dataCenter 指针直接发射 DataCenter 的信号
 * - 线程安全：所有网络操作在主事件循环中异步执行（Qt 网络栈特性）
 *
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\network\netclient.h
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonDocument>
#include <QUuid>

class DataCenter;

/**
 * @class NetClient
 * @brief LangGraph API 网络客户端（SSE 流式 + REST + 会话管理）
 *
 * 封装与 LangGraph 后端的所有网络通信，提供 SSE 流式聊天、
 * 会话线程管理和健康检查功能。通过持有 DataCenter 指针
 * 直接发射信号驱动 UI 层更新。
 */
class NetClient : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造网络客户端
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作：
     * - 创建 QNetworkAccessManager 实例（m_http），用于发送所有 HTTP 请求
     * - 设置默认 baseUrl 为 "http://localhost:2024"
     * - 初始化 m_threadId 为空（首次发消息时由 ensureThreadCreated 自动创建）
     *
     * 注意：构造函数不连接后端，网络连接在首次 API 调用时才建立。
     */
    explicit NetClient(QObject *parent = nullptr);

    /**
     * @brief 设置 DataCenter 指针，用于信号转发
     * @param dc DataCenter 实例指针（单例）
     *
     * NetClient 通过此指针直接发射 DataCenter 的信号，
     * 而非自己声明信号再由 DataCenter 转发。这样做的好处是：
     * - 减少一层信号连接
     * - NetClient 和 DataCenter 紧耦合（MVC 设计意图）
     *
     * @note 必须在 init() 之后、首次网络调用之前调用
     */
    void setDataCenter(DataCenter *dc) { m_dataCenter = dc; }

    /**
     * @brief 设置 LangGraph 后端服务的基础 URL
     * @param url 后端服务地址（如 "http://localhost:2024"、"http://192.168.1.100:2024"）
     *
     * URL 格式要求：
     * - 包含协议（http:// 或 https://）
     * - 包含端口号（LangGraph dev 默认 2024）
     * - 不包含尾部斜杠（内部会自动处理路径拼接）
     *
     * 调用时机：
     * - 应用启动时从 config.json 读取
     * - 用户在设置面板修改后端地址后
     */
    void setBaseUrl(const QString &url);

    // —— 核心 API ———————————————————————————————————————————

    /**
     * @brief 发送聊天消息到 LangGraph 后端（SSE 流式）
     * @param message 用户输入的消息文本（原始文本，不需要预处理）
     *
     * 完整工作流程：
     * 1. 调用 ensureThreadCreated() 确保 m_threadId 有效
     * 2. 构造 POST 请求：
     *    URL:  {baseUrl}/threads/{threadId}/runs/stream
     *    Body: { "input": { "message": "{message}" } }
     *    Headers: Content-Type: application/json, Accept: text/event-stream
     * 3. 发送请求，QNetworkReply 异步返回
     * 4. 连接 reply->readyRead → onReplyReadyRead（逐块接收 SSE 数据）
     * 5. 连接 reply->finished → onReplyFinished（流结束清理）
     * 6. 设置 m_streaming = true
     *
     * SSE 事件解析过程：
     *   onReplyReadyRead() → 读取 QByteArray → 追加到 m_sseBuffer
     *   → processSseChunk() 按行拆分 → 识别 "event: xxx" 和 "data: {...}"
     *   → 空行触发 processSseEvent(type, data) → emit m_dataCenter->xxx()
     *
     * @note 同一时间只允许一个 SSE 流活跃，新消息会自动 replace 旧流
     */
    void sendChatMessage(const QString &message);

    /**
     * @brief 取消当前正在进行的 SSE 流
     *
     * 行为：
     * 1. 若 m_currentReply 非空，调用 m_currentReply->abort() 中断连接
     * 2. 设置 m_streaming = false
     * 3. 清空 m_sseBuffer、m_currentEvent、m_currentData
     * 4. 发射 chatError("Stream cancelled by user")
     *
     * 调用时机：
     * - 用户点击聊天窗口的"停止生成"按钮
     * - 用户在流进行中发送新消息（sendChatMessage 内部会调用 cancelStream）
     * - 用户关闭聊天窗口
     *
     * @note abort() 会导致 QNetworkReply::finished 信号发射，
     * 进而触发 onReplyFinished() 中的清理逻辑
     */
    void cancelStream();

    /**
     * @brief 创建新的会话线程
     *
     * 工作流程：
     * 1. 使用 QUuid::createUuid() 生成 UUID 字符串
     * 2. 设置 m_threadId = uuid
     * 3. 清空 m_accumulatedText（上一会话的流式累积文本）
     * 4. 发送 POST 请求到 /threads（在 LangGraph 服务端创建线程记录）
     * 5. 发射 conversationChanged 信号通知 UI 更新
     *
     * 调用时机：
     * - 用户点击"新建会话"按钮
     * - 应用首次启动且无历史会话时
     *
     * @note 旧线程不会自动删除，保留在服务端供历史查询
     */
    void createNewThread();

    /**
     * @brief 恢复因审批而中断的 Agent 运行
     * @param command 审批指令（作为 LangGraph resume 的值）：
     *        - QJsonValue("approved")  → 批准，Agent 继续执行
     *        - QJsonValue(QJsonValue::Null) → 拒绝，Agent 跳过
     *        - QJsonValue(editedObj) → 编辑参数后批准
     *
     * Human-in-the-loop 流程：
     *   Agent 运行 → 到达敏感操作 → SSE "interrupt" 事件
     *   → 显示审批卡片 → 用户操作 → resumeRun(command) → Agent 继续
     */
    void resumeRun(const QJsonValue &command);

    /**
     * @brief 健康检查 —— 检测 LangGraph 后端是否可达
     *
     * 发送 GET 请求到 {baseUrl}/ok
     * - 200 OK → m_connected = true, emit connectionChanged(true)
     * - 其他/超时 → m_connected = false, emit connectionChanged(false)
     *
     * 调用时机：
     * - 应用启动后 2 秒（延迟检测，等待后端就绪）
     * - 定期心跳（每 30 秒，由 DataCenter 的定时器驱动）
     * - 用户手动触发"检查连接"
     *
     * @note /ok 端点是 LangGraph Platform 内置的健康检查接口
     */
    void pingHealth();

    // —— 状态访问器 ——————————————————————————————————————————

    /**
     * @brief 查询当前是否处于 SSE 流式接收状态
     * @return true = 正在接收流式数据，false = 空闲状态
     */
    bool isStreaming() const { return m_streaming; }

    /**
     * @brief 获取当前会话线程 ID
     * @return 当前线程的 UUID 字符串，若未创建则为空字符串
     */
    QString threadId() const { return m_threadId; }

    /**
     * @brief 手动设置当前会话线程 ID
     * @param id 要设置的线程 UUID
     *
     * 调用时机：
     * - 从 ConversationManager 加载历史会话时
     * - 用户从会话列表切换到已有会话时
     *
     * @note 此方法不触发网络请求，仅修改本地状态
     */
    void setThreadId(const QString &id) { m_threadId = id; }

private slots:
    /**
     * @brief QNetworkReply 有数据到达时的槽函数
     *
     * 处理流程：
     * 1. 从 m_currentReply 读取所有可用字节
     * 2. 追加到 m_sseBuffer
     * 3. 调用 processSseChunk(m_sseBuffer) 解析 SSE 帧
     * 4. 清空 m_sseBuffer（已解析的数据）
     *
     * SSE 协议格式：
     *   event: content\n
     *   data: {"text": "你好"}\n
     *   \n          ← 空行表示事件结束
     *
     * 由于 TCP 分片，readyRead 可能在一个 SSE 事件的中间触发，
     * 所以使用 m_sseBuffer 累积不完整的帧，
     * processSseChunk 负责识别完整的事件边界。
     */
    void onReplyReadyRead();

    /**
     * @brief QNetworkReply 完成时的槽函数（正常结束或错误）
     *
     * 处理流程：
     * 1. 检查 reply->error()：
     *    - QNetworkReply::NoError          → 正常结束
     *    - QNetworkReply::OperationCanceledError → 用户取消（不做额外处理）
     *    - 其他错误                        → emit chatError(errorString)
     * 2. 设置 m_streaming = false
     * 3. 若 m_accumulatedText 非空 → emit chatDone(m_accumulatedText)
     * 4. 清空缓冲区：m_sseBuffer, m_currentEvent, m_currentData
     * 5. 释放 m_currentReply（deleteLater）
     *
     * @note 无论流正常结束还是异常中断，此方法都会执行清理
     */
    void onReplyFinished();

private:
    /**
     * @brief 解析 SSE 原始字节流，提取完整事件帧
     * @param chunk 从网络读取的原始字节块（可能包含不完整的事件）
     *
     * 解析逻辑：
     * 1. 按 \n 拆分为行
     * 2. 空行 = 事件分隔符 → processSseEvent(eventType, data)
     * 3. "event: xxx" → 设置 m_currentEvent
     * 4. "data: {...}" → 设置 m_currentData（或追加到已有 data）
     * 5. 以 ":" 开头 → 注释行（SSE 协议规范），忽略
     *
     * SSE 协议参考：https://html.spec.whatwg.org/multipage/server-sent-events.html
     */
    void processSseChunk(const QByteArray &chunk);

    /**
     * @brief 处理一个完整的 SSE 事件帧（stream_mode: messages + updates + custom）
     * @param eventType SSE 事件类型字段
     *        可能的值：
     *        - "metadata"             → 运行元数据（忽略）
     *        - "messages/metadata"    → 消息元数据（忽略）
     *        - "messages/partial"     → 流式 token（逐字返回）
     *        - "messages/complete"    → 消息完成（含完整回复）
     *        - "updates"              → 节点状态更新（agent_state_update）
     *        - "custom"               → 自定义事件（step 6 种 phase + v2 12 种 type）：
     *                                   step × 6: model_start / model_end / tool /
     *                                             emotion / defense / context
     *                                   v2  × 12: tool_progress / shell_output /
     *                                             mode_stage / query:stage / query:result /
     *                                             ingest:stage / ingest:chunk_progress /
     *                                             ingest:error / retrieval / validation /
     *                                             recovery / sandbox
     *        - "interrupt"            → 中断审批（human-in-the-loop）
     *        - "error"                → 错误信息
     * @param data SSE 数据字段（JSON 格式字符串）
     *
     * 事件分发逻辑（通过 emit m_dataCenter->xxx() 驱动 View）：
     * - "messages/partial"    → emit chatTokenReceived(content)
     * - "messages/complete"   → emit chatDone(content)
     * - "updates"             → emit agentEvent("agent_state_update", {node, updates})
     * - "custom"              → emit agentEvent(...) 按 type/phase 分发：
     *   【中间件 step 事件】
     *   · model_start → agent_think
     *   · model_end   → agent_model_done
     *   · tool        → agent_tool_done
     *   · emotion     → agent_emotion
     *   · defense     → agent_defense
     *   · context     → agent_context
     *   【v2 新增事件】
     *   · tool_progress      → agent_tool_progress
     *   · shell_output       → agent_shell_output
     *   · mode_stage         → agent_mode_stage
     *   · query:stage/result → agent_state_update
     *   · ingest:stage       → agent_ingest_progress
     *   · ingest:chunk_progress → agent_ingest_progress
     *   · ingest:error       → agent_ingest_error
     *   · retrieval          → agent_retrieval
     *   · validation         → agent_validation
     *   · recovery           → agent_recovery
     *   · sandbox            → agent_sandbox
     * - "interrupt"           → emit agentEvent("agent_confirm_required", ...)
     * - "error"               → emit chatError(data)
     */
    void processSseEvent(const QString &eventType, const QString &data);

    /**
     * @brief 确保当前有有效的会话线程 ID
     *
     * 检查逻辑：
     * 1. 若 m_threadId 非空 → 直接返回
     * 2. 若 m_threadId 为空 → 调用 createNewThread() 生成新 UUID
     *
     * 调用时机：sendChatMessage() 入口处，确保每次发送消息前都有 threadId。
     *
     * @note 此方法不发送网络请求（除 createNewThread 内部），仅做本地检查
     */
    void ensureThreadCreated();

    DataCenter *m_dataCenter = nullptr;
    ///< DataCenter 单例指针，用于信号转发
    ///< 通过 setDataCenter() 设置，在 sendChatMessage() / pingHealth() 等
    ///< 方法中使用 `emit m_dataCenter->xxx()` 直接发射 DataCenter 的信号
    ///< 若为 nullptr，网络响应将无法通知到 UI 层（静默丢弃）

    QNetworkAccessManager m_http;
    ///< Qt 网络访问管理器
    ///< 管理所有 HTTP 请求的生命周期（创建、发送、取消）
    ///< 线程安全：所有请求在主事件循环线程中异步执行
    ///< 自动处理 Cookie、重定向、SSL/TLS

    QString m_baseUrl;
    ///< LangGraph 后端服务的基础 URL
    ///< 默认值："http://localhost:2024"
    ///< 由 setBaseUrl() 修改，所有 API 路径基于此 URL 拼接
    ///< 示例拼接：m_baseUrl + "/threads/" + m_threadId + "/runs/stream"

    QString m_threadId;
    ///< 当前会话线程的唯一标识（UUID 格式）
    ///< 由 createNewThread() 生成（QUuid::createUuid().toString(QUuid::WithoutBraces)）
    ///< 可通过 setThreadId() 切换到已有会话的线程
    ///< 为空时，ensureThreadCreated() 自动创建

    QNetworkReply *m_currentReply = nullptr;
    ///< 当前活跃的 SSE 网络响应对象
    ///< 非空表示有流式请求正在进行中
    ///< cancelStream() 调用 m_currentReply->abort() 后，finished 信号触发自动释放（deleteLater）
    ///< 同一时间只能有一个活跃的 SSE 连接

    QByteArray m_sseBuffer;
    ///< SSE 协议数据接收缓冲区
    ///< 在 onReplyReadyRead() 中累积网络到达的原始字节
    ///< processSseChunk() 解析后清空
    ///< 由于 TCP 分片可能导致 SSE 帧不完整，需要此缓冲

    QString m_currentEvent;
    ///< 当前正在解析的 SSE 事件类型
    ///< 从 SSE 行 "event: xxx" 中提取
    ///< 遇到空行（事件分隔符）后与 m_currentData 一起送入 processSseEvent()

    QString m_currentData;
    ///< 当前正在解析的 SSE 事件数据（JSON 字符串）
    ///< 从 SSE 行 "data: {...}" 中提取，多条 data 行会拼接
    ///< 遇到空行后与 m_currentEvent 一起送入 processSseEvent()

    QString m_accumulatedText;
    ///< 当前流式响应的累积文本内容
    ///< 每个 "content" 事件到达时拼接 json.text
    ///< 流结束时（"end" 事件）通过 chatDone(m_accumulatedText) 发射完整文本
    ///< 取消流或出错时清空

    bool m_streaming = false;
    ///< 是否处于 SSE 流式接收状态
    ///< true → sendChatMessage() 会先 cancelStream() 再创建新流
    ///< false → 空闲状态，可以创建新流
};
