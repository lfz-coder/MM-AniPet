/**
 * @file    ConversationManager.h
 * @brief   会话管理器 —— 多会话存储、切换、优雅淘汰
 * @details
 * 管理多个对话线程（thread_id）的元数据：
 * - 自动保存每个会话的标题、时间戳、消息数
 * - 支持新建会话、切换会话、列出历史会话
 * - 超过阈值时按优雅加权评分淘汰旧会话
 *
 * 淘汰策略（Sliding Window + Score）：
 *   score = 10.0 / (days_since_access + 1) + message_count * 0.2
 *   既保留最近的活跃会话，也奖励内容丰富但有深度的对话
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
    static ConversationManager *instance();

    /// 加载/保存会话元数据文件
    void load(const QString &path);
    void save();

    // —— 会话操作 ——————————————————————————————————————
    QString currentThreadId() const;
    QStringList allThreadIds() const;
    ConversationMeta meta(const QString &threadId) const;
    QList<ConversationMeta> listConversations() const;

    void newConversation();                     ///< 创建新会话
    void switchToConversation(const QString &threadId); ///< 切换到已有会话
    void recordMessage(const QString &message, bool isUser); ///< 记录一条消息

    // —— 淘汰策略 ——————————————————————————————————————
    static constexpr int MAX_CONVERSATIONS = 20;
    void pruneIfNeeded();                       ///< 超过阈值时淘汰低分会话

signals:
    void conversationChanged(const QString &threadId, const QString &title);
    void conversationListUpdated();

private:
    explicit ConversationManager(QObject *parent = nullptr);
    static ConversationManager *s_instance;

    double scoreOf(const ConversationMeta &m) const;

    QList<ConversationMeta> m_conversations;
    QString m_currentThreadId;
    QString m_dataPath;
};
