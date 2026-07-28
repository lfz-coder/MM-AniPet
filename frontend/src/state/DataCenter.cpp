/**
 * @file    DataCenter.cpp
 * @brief   数据中心 —— MVC Model 层实现
 * @details
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\model\datacenter.cpp
 *
 * 核心职责：
 * 1. 持有 NetClient，对外暴露 Async 方法
 * 2. 所有信号在此声明，由 NetClient 通过 emit m_dataCenter->signal() 发射
 * 3. DataCenter 连接自己的信号做内部数据维护（记录消息、更新连接状态）
 * 4. 协调 ConversationManager 的会话持久化
 *
 * @author  AniPet Team
 * @date    2026
 */

#include "state/DataCenter.h"
#include "network/NetClient.h"
#include "state/ConversationManager.h"
#include "state/PetStatus.h"

#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>

// ============================================================================
// 单例
// ============================================================================
DataCenter *DataCenter::s_instance = nullptr;

DataCenter *DataCenter::instance()
{
    if (!s_instance) s_instance = new DataCenter;
    return s_instance;
}

DataCenter::DataCenter(QObject *parent)
    : QObject(parent)
{
    // 创建内部组件
    m_netClient = new NetClient(this);
    m_conversationMgr = new ConversationManager(this);
    m_petStatus = new PetStatus(this);

    // 转发 PetStatus 信号
    connect(m_petStatus, &PetStatus::hungryAlert,
            this, &DataCenter::hungryAlert);
    connect(m_petStatus, &PetStatus::boredomAlert,
            this, &DataCenter::boredomAlert);
    connect(m_petStatus, &PetStatus::moodChanged,
            this, &DataCenter::moodChanged);

    // 内部信号处理（对标 findFriend: DataCenter 连接自己的信号做数据维护）
    setupInternalConnections();
}

DataCenter::~DataCenter()
{
    // 所有子组件由 Qt parent-child 机制自动释放
}

// ============================================================================
// setupInternalConnections —— DataCenter 连接自己的信号做内部数据维护
// ============================================================================
void DataCenter::setupInternalConnections()
{
    // chatDone → 记录 AI 回复到会话管理器
    connect(this, &DataCenter::chatDone, this, [this](const QString &text) {
        m_conversationMgr->recordMessage(text, false);
    });

    // connectionChanged → 更新内部状态 + 启停定时器
    connect(this, &DataCenter::connectionChanged, this,
            [this](bool ok) {
        if (ok && !m_connected) {
            m_connected = true;
        } else if (!ok && m_connected) {
            m_connected = false;
        }
    });

    // 健康检测定时器（15 秒）
    QTimer *healthTimer = new QTimer(this);
    healthTimer->setInterval(15000);
    connect(healthTimer, &QTimer::timeout, this, [this]() {
        if (m_netClient)
            m_netClient->pingHealth();  // ★ 委托 NetClient，结果由 connectionChanged 信号返回
    });

    // 首次检测延迟 1 秒
    QTimer::singleShot(1000, this, [this]() {
        if (m_netClient)
            m_netClient->pingHealth();
    });

    // 连接成功后才开始周期检测
    connect(this, &DataCenter::connectionChanged, this,
            [healthTimer](bool ok) {
        if (ok && !healthTimer->isActive())
            healthTimer->start();
    });
}

// ============================================================================
// 初始化
// ============================================================================
void DataCenter::init(const QString &conversationDataPath)
{
    // 配置 NetClient 连接 LangGraph API
    m_netClient->setBaseUrl(QStringLiteral("http://127.0.0.1:2024"));
    m_netClient->setDataCenter(this);  // ★ 依赖注入（对标 findFriend）

    // 加载会话管理器
    m_conversationMgr->load(conversationDataPath);
    m_conversationMgr->setCurrentThreadId(m_netClient->threadId());
}

// ============================================================================
// 聊天 API（异步）
// ============================================================================
void DataCenter::sendChatMessageAsync(const QString &message)
{
    if (!m_connected) {
        emit chatError(QStringLiteral("后端未连接，请先在 agent 目录运行 langgraph dev"));
        return;
    }

    // 记录消息到会话管理器
    m_conversationMgr->recordMessage(message, true);
    emit conversationListUpdated();

    // 发送到后端（对标 findFriend: DataCenter 只调 NetClient）
    m_netClient->sendChatMessage(message);
}

void DataCenter::resumeRunAsync(const QJsonValue &command)
{
    m_netClient->resumeRun(command);
}

void DataCenter::cancelStreamAsync()
{
    m_netClient->cancelStream();
}

// ============================================================================
// 会话 API
// ============================================================================
void DataCenter::newConversationAsync()
{
    m_conversationMgr->save();
    m_netClient->createNewThread();
    m_conversationMgr->setCurrentThreadId(m_netClient->threadId());
    m_conversationMgr->addConversation(m_netClient->threadId(),
                                        QStringLiteral("新对话"));

    emit conversationChanged(m_netClient->threadId(), QStringLiteral("新对话"));
    emit conversationListUpdated();
}

void DataCenter::switchConversationAsync(int index)
{
    auto list = m_conversationMgr->listConversations();
    if (index < 0 || index >= list.size()) return;

    const auto &conv = list.at(index);
    m_netClient->cancelStream();
    m_conversationMgr->switchToConversation(conv.threadId);

    emit conversationChanged(conv.threadId, conv.title);
}

void DataCenter::recordMessageAsync(const QString &message, bool isUser)
{
    m_conversationMgr->recordMessage(message, isUser);
}

QString DataCenter::currentThreadId() const
{
    return m_conversationMgr->currentThreadId();
}

QStringList DataCenter::conversationTitles() const
{
    QStringList titles;
    for (const auto &m : m_conversationMgr->listConversations())
        titles.append(m.title);
    return titles;
}

int DataCenter::currentConversationIndex() const
{
    auto list = m_conversationMgr->listConversations();
    QString currentId = m_conversationMgr->currentThreadId();
    for (int i = 0; i < list.size(); ++i)
        if (list[i].threadId == currentId) return i;
    return 0;
}

QString DataCenter::conversationTitle() const
{
    auto meta = m_conversationMgr->meta(m_conversationMgr->currentThreadId());
    return meta.title.isEmpty() ? QStringLiteral("新对话") : meta.title;
}

// ============================================================================
// 连接检测（委托 NetClient）
// ============================================================================
void DataCenter::checkConnectionAsync()
{
    if (m_netClient)
        m_netClient->pingHealth();
}

// ============================================================================
// 宠物状态
// ============================================================================
void DataCenter::setPetName(const QString &name)
{
    if (name != m_petName && !name.isEmpty())
        m_petName = name;
}

// ============================================================================
// 配置加载
// ============================================================================
void DataCenter::loadLocalConfig(const QString &configPath)
{
    if (!QFile::exists(configPath)) return;

    QFile f(configPath);
    if (!f.open(QIODevice::ReadOnly)) return;

    QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    f.close();
    if (!doc.isObject()) return;

    QJsonObject c = doc.object();

    QString pn = c.value(QStringLiteral("pet_name")).toString();
    if (!pn.isEmpty()) m_petName = pn;

    m_spinePath = c.value(QStringLiteral("spine_path")).toString();
    m_spineCharacter = c.value(QStringLiteral("spine_character")).toString();
    m_mcpConfigPath = c.value(QStringLiteral("mcp_config_path")).toString();
}

// ============================================================================
// MCP 配置 API
// ============================================================================

void DataCenter::reloadMCPAsync()
{
    emit mcpReloadStarted();

    // 通过 agent 调用 reload_mcp_tools 工具触发后端重载
    const QString triggerMsg = QStringLiteral(
        "请调用 reload_mcp_tools 工具重新加载 MCP 配置");
    m_netClient->sendChatMessage(triggerMsg);
}
