/**
 * @file    ConversationManager.h
 * @brief   会话管理器 —— 多会话存储、切换、优雅淘汰
 * @details
 * MVC 角色：Model 层的辅助组件，由 DataCenter 持有。
 * 纯数据管理（元数据 + JSON 持久化），不再直接访问 NetClient。
 *
 * 淘汰策略（Sliding Window + Score）：
 *   score = 10.0 / (days_since_access + 1) + message_count * 0.2
 *   既保留最近的活跃会话，也奖励内容丰富但有深度的对话
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QString>
#include <QDateTime>
#include <QJsonObject>
#include <QJsonArray>
#include <QList>

struct ConversationMeta {
    QString threadId;
    QString title;              ///< 第一条用户消息作为标题
    QDateTime createdAt;
    QDateTime lastAccessedAt;
    int messageCount = 0;
};

class ConversationManager : public QObject
{
    Q_OBJECT

public:
    explicit ConversationManager(QObject *parent = nullptr);

    /// 加载/保存会话元数据文件
    void load(const QString &path);
    void save();

    // —— 会话操作 ——————————————————————————————————————
    QString currentThreadId() const { return m_currentThreadId; }
    void setCurrentThreadId(const QString &id) { m_currentThreadId = id; }
    QStringList allThreadIds() const;
    ConversationMeta meta(const QString &threadId) const;
    QList<ConversationMeta> listConversations() const;

    void addConversation(const QString &threadId, const QString &title);
    void switchToConversation(const QString &threadId);
    void recordMessage(const QString &message, bool isUser);

    // —— 淘汰策略 ——————————————————————————————————————
    static constexpr int MAX_CONVERSATIONS = 20;
    void pruneIfNeeded();                       ///< 超过阈值时淘汰低分会话

signals:
    void conversationChanged(const QString &threadId, const QString &title);
    void conversationListUpdated();

private:
    double scoreOf(const ConversationMeta &m) const;

    QList<ConversationMeta> m_conversations;
    QString m_currentThreadId;
    QString m_dataPath;
};
