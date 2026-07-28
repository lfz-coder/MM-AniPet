/**
 * @file    DataCenter.h
 * @brief   数据中心 —— MVC 架构中的 Model 层（单例）
 * @details
 * DataCenter 是 AniPet 的全局状态管理中心，MVC 架构中的 Model 层。
 * 统一管理所有应用状态，是 View（MainWindow/PetWidget/ChatWindow 等）
 * 和 Network 层（NetClient）之间的唯一中介。
 *
 * 【架构角色】
 *   DataCenter 是整个应用的中心枢纽，遵循以下原则：
 *   - 单例模式：全局唯一实例，通过 DataCenter::instance() 访问
 *   - 信号驱动：所有异步操作通过信号通知 View 层，View 不直接轮询
 *   - 无 UI 依赖：不包含任何 QWidget 子类，纯 QObject
 *   - 线程安全：所有操作在主事件循环线程中执行
 *
 * 【持有组件】
 *   - NetClient            → 网络通信（HTTP/SSE）
 *   - ConversationManager  → 会话持久化
 *   - PetStatus            → 宠物状态机
 *
 * 【数据流（完整链路）】
 *
 *   发送消息流程：
 *     ChatWindow::sendInput()
 *     → DataCenter::sendChatMessageAsync(message)
 *     → ConversationManager::recordMessage(message, true)  // 记录消息
 *     → NetClient::sendChatMessage(message)                // 发送 HTTP
 *     → [LangGraph 后端处理...]
 *
 *   接收回复流程：
 *     NetClient::processSseEvent("content", data)
 *     → emit m_dataCenter->chatTokenReceived(token)       // 每个 token
 *     → ChatWindow::appendMessage(petName, token, true)   // 流式追加
 *     ...
 *     NetClient::processSseEvent("end", data)
 *     → emit m_dataCenter->chatDone(fullText)              // 流结束
 *     → ChatWindow::finishStreaming()
 *     → ConversationManager::recordMessage(fullText, false) // 记录 AI 回复
 *
 * 【异步命名约定】
 *   所有可能触发网络请求的方法以 Async 后缀命名：
 *   - sendChatMessageAsync()    → 异步（SSE 流式，结果通过信号返回）
 *   - resumeRunAsync()           → 异步（HTTP POST，结果通过信号返回）
 *   - cancelStreamAsync()        → 异步（abort 网络请求）
 *   - checkConnectionAsync()     → 异步（HTTP GET /ok，结果通过信号返回）
 *
 * 【内部信号处理】
 *   setupInternalConnections() 方法中，DataCenter 连接自己的信号做数据维护：
 *   - chatDone → ConversationManager::recordMessage（记录 AI 回复）
 *   - connectionChanged → 更新 m_connected（缓存连接状态）
 *   - hungryAlert / boredomAlert / moodChanged → 转发给 MainWindow
 *
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\model\datacenter.h
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QJsonObject>
#include <QTimer>
#include <QNetworkAccessManager>
#include "pet/SpineRenderer.h"

class NetClient;
class ConversationManager;
class PetStatus;

/**
 * @class DataCenter
 * @brief 数据中心（MVC Model 层，单例模式）
 *
 * 全局唯一的应用状态管理中心，持有所有 Model 层组件，
 * 提供统一的异步 API 并通过信号驱动 View 层更新。
 *
 * 使用方式：
 * @code
 *   DataCenter *dc = DataCenter::instance();
 *   dc->init("data/conversations.json");           // 初始化
 *   connect(dc, &DataCenter::chatTokenReceived,    // 连接信号
 *           chatWin, &ChatWindow::appendMessage);
 *   dc->sendChatMessageAsync("你好！");             // 异步发送消息
 * @endcode
 */
class DataCenter : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 获取 DataCenter 全局单例
     * @return 全局唯一的 DataCenter 实例指针
     *
     * 使用懒汉式单例（线程安全）：
     * - 首次调用时创建实例（static local variable 保证线程安全）
     * - 后续调用返回同一实例
     *
     * @note 单例在 main.cpp 中首次获取前，确保 QApplication 已创建
     */
    static DataCenter *instance();

    // ── 初始化 ──────────────────────────────────────────────

    /**
     * @brief 初始化 DataCenter：创建子组件、加载配置
     * @param conversationDataPath 会话元数据 JSON 文件的路径
     *        示例："data/conversations.json"
     *        文件不存在时（首次启动）会自动创建
     *
     * 初始化流程：
     * 1. 创建 NetClient 实例（m_netClient = new NetClient(this)）
     * 2. 调用 m_netClient->setDataCenter(this) 设置信号转发指针
     * 3. 创建 ConversationManager 实例（m_conversationMgr）
     * 4. 调用 m_conversationMgr->load(conversationDataPath) 加载历史会话
     * 5. 创建 PetStatus 实例（m_petStatus）—— 启动状态定时器
     * 6. 调用 setupInternalConnections() 连接内部信号
     * 7. 加载 config.json（通过 loadLocalConfig）
     *
     * @note 此方法应在构造函数之后、任何业务 API 调用之前调用
     */
    void init(const QString &conversationDataPath);

    // ── 聊天 API（异步）────────────────────────────────────

    /**
     * @brief 异步发送聊天消息
     * @param message 用户输入的消息文本（原始文本，不需预处理）
     *
     * 工作流程：
     * 1. ConversationManager::recordMessage(message, true) —— 记录用户消息
     * 2. NetClient::sendChatMessage(message) —— 发送 SSE 流式请求
     * 3. 结果通过 chatTokenReceived / chatDone / chatError 信号异步返回
     *
     * @note 此方法立即返回，不阻塞调用线程。
     * 若当前有未完成的流，NetClient 会自动取消旧流。
     */
    void sendChatMessageAsync(const QString &message);

    /**
     * @brief 异步恢复中断的审批流程
     * @param command LangGraph resume 指令：
     *        - QJsonValue("approved") → 批准
     *        - QJsonValue(QJsonValue::Null) → 拒绝
     *        - QJsonValue(editedObj) → 编辑后批准
     */
    void resumeRunAsync(const QJsonValue &command);

    /**
     * @brief 取消当前进行中的 SSE 流
     *
     * 工作流程：
     * 1. NetClient::cancelStream() —— 中止网络连接
     * 2. 清理流式状态
     *
     * 调用来源：ChatWindow 的"停止生成"按钮、发送新消息前自动取消旧流
     */
    void cancelStreamAsync();

    // ── 会话 API ───────────────────────────────────────────

    /**
     * @brief 创建新的聊天会话
     *
     * 工作流程：
     * 1. NetClient::createNewThread() —— 生成新 UUID
     * 2. ConversationManager::addConversation(threadId, "新会话") —— 添加到列表
     * 3. emit conversationListUpdated()
     */
    void newConversationAsync();

    /**
     * @brief 切换到指定索引的历史会话
     * @param index 会话列表中的索引（0-based，来自 ChatWindow 的下拉框选择）
     *
     * 工作流程：
     * 1. 从 ConversationManager 获取第 index 个会话的 threadId
     * 2. ConversationManager::switchToConversation(threadId) —— 更新活跃状态
     * 3. NetClient::setThreadId(threadId) —— 更新网络层线程 ID
     * 4. 清空 ChatWindow 当前聊天记录
     * 5. 通过 signal 通知 ChatWindow 更新会话标题
     */
    void switchConversationAsync(int index);

    /**
     * @brief 记录一条消息到当前会话
     * @param message 消息文本内容
     * @param isUser true = 用户消息，false = AI 回复
     *
     * 委托调用：ConversationManager::recordMessage(message, isUser)
     * 自动更新会话标题（取首条用户消息摘要）和消息计数。
     */
    void recordMessageAsync(const QString &message, bool isUser);

    /**
     * @brief 获取当前活跃会话的线程 ID
     * @return 当前线程 UUID 字符串
     */
    QString currentThreadId() const;

    /**
     * @brief 获取所有会话标题列表
     * @return 会话标题字符串列表（按最近访问时间降序）
     *
     * 用于 ChatWindow 的会话下拉框填充。
     */
    QStringList conversationTitles() const;

    /**
     * @brief 获取当前活跃会话在列表中的索引
     * @return 当前会话索引（0-based），若无会话则返回 -1
     */
    int currentConversationIndex() const;

    /**
     * @brief 获取当前活跃会话的标题
     * @return 会话标题字符串
     */
    QString conversationTitle() const;

    // ── 连接检测 ───────────────────────────────────────────

    /**
     * @brief 异步检测 LangGraph 后端连接状态
     *
     * 工作流程：
     * 1. NetClient::pingHealth() —— 发送 GET /ok
     * 2. 结果通过 connectionChanged(bool) 信号返回
     *
     * 调用时机：
     * - 应用启动后 2 秒（延迟检测）
     * - 每 30 秒定期心跳
     * - 用户手动触发"检查连接"
     */
    void checkConnectionAsync();

    /**
     * @brief 查询当前连接状态
     * @return true = 后端可连接，false = 不可连接
     *
     * 返回最终一次 pingHealth 的缓存结果（m_connected），
     * 不发起新的网络请求。
     */
    bool isConnected() const { return m_connected; }

    // ── 宠物状态 ───────────────────────────────────────────

    /**
     * @brief 获取宠物名称
     * @return 宠物名称字符串（从 config.json 的 petName 字段读取）
     */
    QString petName() const { return m_petName; }

    /**
     * @brief 设置宠物名称
     * @param name 新宠物名称（如 "大橘"、"小花"）
     *
     * 更新内部缓存后通知 ChatWindow::setPetName(name)
     * 更新 AI 消息的发送者标签和思考面板标题。
     */
    void setPetName(const QString &name);

    // ── 配置 ──────────────────────────────────────────────

    /**
     * @brief 加载本地配置文件（config.json）
     * @param configPath 配置文件路径（如 "config.json"）
     *
     * 读取的配置项：
     * - petName        → m_petName
     * - spinePath      → m_spinePath
     * - spineCharacter → m_spineCharacter
     * - apiKey         → 传递给 NetClient（存于内部）
     * - baseUrl        → NetClient::setBaseUrl()
     * - provider       → AI 提供商（如 "openai"、"anthropic"）
     * - apiBase        → 自定义 API 基础地址
     * - intervalMin/Max → 广播间隔范围
     * - mcpConfigPath  → m_mcpConfigPath
     *
     * 错误处理：
     * - 文件不存在 → 使用默认值（内置硬编码配置）
     * - JSON 格式错误 → emit chatError("配置解析失败")
     * - 字段缺失 → 使用该字段的默认值
     */
    void loadLocalConfig(const QString &configPath);

    /**
     * @brief 获取 Spine 角色资源根目录路径
     * @return Spine 资源路径字符串
     */
    QString spinePath() const { return m_spinePath; }

    /**
     * @brief 获取当前 Spine 角色名称
     * @return 角色名称字符串（如 "cat_girl"）
     */
    QString spineCharacter() const { return m_spineCharacter; }

    // ── MCP 配置 ───────────────────────────────────────────

    /**
     * @brief 设置 MCP（Model Context Protocol）配置文件路径
     * @param path mcp_servers.json 文件的路径
     */
    void setMCPConfigPath(const QString &path) { m_mcpConfigPath = path; }

    /**
     * @brief 获取 MCP 配置文件路径
     * @return MCP 配置文件路径字符串
     */
    QString mcpConfigPath() const { return m_mcpConfigPath; }

    /**
     * @brief 异步触发后端 MCP 工具重载
     *
     * 工作流程：
     * 1. emit mcpReloadStarted()
     * 2. 发送 POST 请求到 /api/mcp/reload（通过 NetClient）
     * 3. 重载完成 → emit mcpReloadComplete(success)
     */
    void reloadMCPAsync();

    // ── 组件访问（供 MainWindow 组装用）───────────────────

    /**
     * @brief 获取 NetClient 实例指针
     * @return NetClient 指针（非空，初始化后一直有效）
     *
     * MainWindow 使用此方法获取 NetClient 以设置 baseUrl 等参数。
     */
    NetClient *netClient() { return m_netClient; }

    /**
     * @brief 获取 ConversationManager 实例指针
     * @return ConversationManager 指针
     *
     * MainWindow 使用此方法连接 conversationChanged 等信号到 UI。
     */
    ConversationManager *conversationManager() { return m_conversationMgr; }

    /**
     * @brief 获取 PetStatus 实例指针
     * @return PetStatus 指针
     *
     * MainWindow 使用此方法连接 hungryAlert / boredomAlert 等信号到 UI。
     */
    PetStatus *petStatus() { return m_petStatus; }

signals:
    // ── 聊天流式信号（由 NetClient 通过 emit m_dataCenter->xxx() 发射）─

    /**
     * @brief 收到一个流式 token 信号
     * @param token 单个文本 token（由 LangGraph 后端逐 token 流式返回）
     *
     * 连接：ChatWindow::appendMessage(petName, token, true) —— 流式追加
     *      PetWidget::showBubble(token, 0) —— 气泡同步显示（可选）
     */
    void chatTokenReceived(const QString &token);

    /**
     * @brief 流式响应完成信号
     * @param fullText 当前轮对话的完整 AI 回复文本
     *
     * 连接：
     * - ChatWindow::finishStreaming()  —— 固定流式内容
     * - SpeechPlayer::say(fullText)    —— TTS 播报完整回复
     * - ConversationManager::recordMessage(fullText, false) —— 记录 AI 回复
     */
    void chatDone(const QString &fullText);

    /**
     * @brief 聊天错误信号
     * @param error 人类可读的错误描述
     *
     * 连接：ChatWindow 在聊天区显示红色错误气泡
     *
     * 常见错误：
     * - "HTTP 503: Service Unavailable"（后端未启动）
     * - "Stream cancelled by user"（用户取消）
     * - "Network error: Connection refused"（网络不可达）
     */
    void chatError(const QString &error);

    /**
     * @brief Agent 事件信号（思考步骤、审批请求等非文本事件）
     * @param type 事件类型：
     *        "thinking"            → Agent 思考步骤
     *        "approval_required"   → 需要人工审批
     *        "tool_call"           → 工具调用
     *        "metadata"            → 运行元数据
     * @param data 事件数据（JSON 格式，内容因 type 而异）
     *
     * 连接：ChatWindow 根据 type 显示思考面板或审批栏
     */
    void agentEvent(const QString &type, const QJsonObject &data);

    // ── 连接状态（由 NetClient::pingHealth 发射）──────────

    /**
     * @brief 后端连接状态变更信号
     * @param connected true = 后端可达，false = 不可达
     *
     * 连接：
     * - MainWindow 托盘气泡提示"后端已连接"/"后端断开"
     * - PetWidget 显示连接状态图标
     */
    void connectionChanged(bool connected);

    // ── 会话变更 ──────────────────────────────────────────

    /**
     * @brief 当前活跃会话已变更信号
     * @param threadId 新活跃会话的线程 UUID
     * @param title 新活跃会话的标题
     *
     * 由 ConversationManager 转发。
     */
    void conversationChanged(const QString &threadId, const QString &title);

    /**
     * @brief 会话元数据列表已更新信号
     *
     * 由 ConversationManager 转发。
     * ChatWindow 连接此信号以刷新下拉框。
     */
    void conversationListUpdated();

    // ── 宠物状态（由 PetStatus 转发）───────────────────────

    /**
     * @brief 宠物饥饿警报信号
     *
     * 由 PetStatus::hungryAlert 转发。
     * MainWindow 连接 → 触发喂食提醒 + 气泡 + 动画。
     */
    void hungryAlert();

    /**
     * @brief 宠物无聊警报信号
     *
     * 由 PetStatus::boredomAlert 转发。
     * MainWindow 连接 → 触发互动提醒 + 自动广播。
     */
    void boredomAlert();

    /**
     * @brief 宠物情绪变化信号
     * @param mood 新的情绪状态
     *
     * 由 PetStatus::moodChanged 转发。
     * MainWindow 连接 → PetWidget::applyMood(mood)。
     */
    void moodChanged(SpineRenderer::PetState mood);

    // ── MCP 状态 ──────────────────────────────────────────

    /**
     * @brief MCP（Model Context Protocol）工具重载开始信号
     *
     * SettingsDialog 连接此信号以显示加载动画。
     */
    void mcpReloadStarted();

    /**
     * @brief MCP 工具重载完成信号
     * @param success true = 重载成功，false = 失败
     *
     * SettingsDialog 连接此信号以更新 MCP 状态显示。
     */
    void mcpReloadComplete(bool success);

private:
    /**
     * @brief 私有构造函数（单例模式）
     * @param parent 父 QObject 指针
     *
     * 通过 instance() 间接调用，外部不可直接构造。
     * 初始化成员变量为默认值。
     */
    explicit DataCenter(QObject *parent = nullptr);

    /**
     * @brief 私有析构函数
     *
     * 释放 NetClient、ConversationManager、PetStatus。
     * Qt 对象树自动管理子对象生命周期。
     */
    ~DataCenter();

    static DataCenter *s_instance;
    ///< 单例静态指针，由 instance() 管理
    ///< 首次调用 instance() 时创建，程序退出时由 Qt 对象树析构

    // ── 内部信号处理（DataCenter 连接自己的信号做数据维护）─

    /**
     * @brief 连接内部信号（DataCenter → DataCenter）
     *
     * 连接关系：
     * - chatDone        → ConversationManager::recordMessage（记录 AI 回复到会话）
     * - connectionChanged → 更新 m_connected（缓存连接状态）
     * - hungryAlert     → PetWidget 相关处理（通过 MainWindow 转发）
     * - boredAlert      → 自动触发一次广播（模拟宠物"主动说话"）
     * - moodChanged     → PetWidget::applyMood()
     *
     * 设计意图：DataCenter 作为 Model 层，对自己的信号做
     * 必要的数据维护（如记录消息），而不需要 MainWindow
     * 为数据持久化建立多余的连接。
     */
    void setupInternalConnections();

    // ── 内部组件 ──────────────────────────────────────────
    NetClient *m_netClient = nullptr;
    ///< 网络客户端实例（非单例，所有权归 DataCenter）
    ///< 通过 m_netClient->setDataCenter(this) 设置信号转发目标
    ///< 在 init() 中创建

    ConversationManager *m_conversationMgr = nullptr;
    ///< 会话管理器实例（所有权归 DataCenter）
    ///< 负责会话元数据的 CRUD 和持久化
    ///< 在 init() 中创建

    PetStatus *m_petStatus = nullptr;
    ///< 宠物状态机实例（所有权归 DataCenter）
    ///< 负责饥饿值/无聊值/情绪的模拟
    ///< 在 init() 中创建

    // ── 状态 ──────────────────────────────────────────────
    QString m_petName;
    ///< 宠物名称（从 config.json 加载）
    ///< 默认值："小咪"

    QString m_spinePath;
    ///< Spine 角色资源根目录路径
    ///< 示例："assets/spine/characters/"

    QString m_spineCharacter;
    ///< 当前 Spine 角色名称
    ///< 示例："cat_girl"

    QString m_mcpConfigPath;
    ///< MCP 配置文件路径（mcp_servers.json）
    ///< 从 config.json 加载

    bool m_connected = false;
    ///< 后端连接状态缓存（最后一次 pingHealth 的结果）
    ///< true = 后端可达，false = 不可达
    ///< 初始值 false，等待首次 pingHealth 更新
};
