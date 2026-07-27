/**
 * @file    DataCenter.h
 * @brief   数据中心 —— MVC 架构中的 Model 层
 * @details
 * 统一管理所有应用状态，是 UI（View）与网络层（NetClient）之间的唯一中介：
 * - 持有 NetClient 实例（非单例，对标 findFriend 的 NetClient）
 * - 持有 ConversationManager（会话持久化）
 * - 持有 PetStatus（宠物状态机）
 * - 所有异步操作遵循 findFriend 命名风格：XxxAsync()
 * - 所有信号在此声明，由 NetClient 通过 emit m_dataCenter->signal() 发射
 *
 * 数据流：View → DataCenter::XxxAsync() → NetClient → HTTP/SSE
 *        NetClient 响应 → emit m_dataCenter->chatDone() → View 更新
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

class DataCenter : public QObject
{
    Q_OBJECT

public:
    static DataCenter *instance();

    // ── 初始化 ──────────────────────────────────────────────
    void init(const QString &conversationDataPath);

    // ── 聊天 API（异步）────────────────────────────────────
    void sendChatMessageAsync(const QString &message);
    void resumeRunAsync(bool approved);
    void cancelStreamAsync();

    // ── 会话 API ───────────────────────────────────────────
    void newConversationAsync();
    void switchConversationAsync(int index);
    void recordMessageAsync(const QString &message, bool isUser);
    QString currentThreadId() const;
    QStringList conversationTitles() const;
    int currentConversationIndex() const;
    QString conversationTitle() const;

    // ── 连接检测 ───────────────────────────────────────────
    void checkConnectionAsync();
    bool isConnected() const { return m_connected; }

    // ── 宠物状态 ───────────────────────────────────────────
    QString petName() const { return m_petName; }
    void setPetName(const QString &name);

    // ── 配置 ──────────────────────────────────────────────
    void loadLocalConfig(const QString &configPath);
    QString spinePath() const { return m_spinePath; }
    QString spineCharacter() const { return m_spineCharacter; }

    // ── MCP 配置 ───────────────────────────────────────────
    void setMCPConfigPath(const QString &path) { m_mcpConfigPath = path; }
    QString mcpConfigPath() const { return m_mcpConfigPath; }
    void reloadMCPAsync();  ///< 触发后端 MCP 工具重载

    // ── 组件访问（供 MainWindow 组装用）───────────────────
    NetClient *netClient() { return m_netClient; }
    ConversationManager *conversationManager() { return m_conversationMgr; }
    PetStatus *petStatus() { return m_petStatus; }

signals:
    // ── 聊天流式信号（由 NetClient 发射）──────────────────
    void chatTokenReceived(const QString &token);
    void chatDone(const QString &fullText);
    void chatError(const QString &error);
    void agentEvent(const QString &type, const QJsonObject &data);

    // ── 连接状态（由 NetClient::pingHealth 发射）──────────
    void connectionChanged(bool connected);

    // ── 会话变更 ──────────────────────────────────────────
    void conversationChanged(const QString &threadId, const QString &title);
    void conversationListUpdated();

    // ── 宠物状态（转发自 PetStatus）───────────────────────
    void hungryAlert();
    void boredomAlert();
    void moodChanged(SpineRenderer::PetState mood);

    // ── MCP 状态 ──────────────────────────────────────────
    void mcpReloadStarted();
    void mcpReloadComplete(bool success);

private:
    explicit DataCenter(QObject *parent = nullptr);
    ~DataCenter();
    static DataCenter *s_instance;

    // ── 内部信号处理（DataCenter 连接自己的信号做数据维护）─
    void setupInternalConnections();

    // ── 内部组件 ──────────────────────────────────────────
    NetClient *m_netClient = nullptr;
    ConversationManager *m_conversationMgr = nullptr;
    PetStatus *m_petStatus = nullptr;

    // ── 状态 ──────────────────────────────────────────────
    QString m_petName;
    QString m_spinePath;
    QString m_spineCharacter;
    QString m_mcpConfigPath;
    bool m_connected = false;
};
