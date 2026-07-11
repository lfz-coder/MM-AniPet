/**
 * @file    ConversationManager.cpp
 * @brief   会话管理器 —— 实现
 */

#include "state/ConversationManager.h"
#include "network/BackendClient.h"

#include <QFile>
#include <QJsonDocument>
#include <QJsonArray>
#include <QCoreApplication>
#include <algorithm>

ConversationManager *ConversationManager::s_instance = nullptr;

ConversationManager *ConversationManager::instance()
{
    if (!s_instance) s_instance = new ConversationManager;
    return s_instance;
}

ConversationManager::ConversationManager(QObject *parent) : QObject(parent)
{
    m_currentThreadId = BackendClient::instance()->threadId();
}

// ── 持久化 ——————————————————————————————————————————————————
void ConversationManager::load(const QString &path)
{
    m_dataPath = path;
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return;
    QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    f.close();
    QJsonArray arr = doc.array();
    m_conversations.clear();
    for (const auto &v : arr) {
        QJsonObject o = v.toObject();
        ConversationMeta m;
        m.threadId = o["thread_id"].toString();
        m.title = o["title"].toString();
        m.createdAt = QDateTime::fromString(o["created_at"].toString(), Qt::ISODate);
        m.lastAccessedAt = QDateTime::fromString(o["last_access"].toString(), Qt::ISODate);
        m.messageCount = o["msg_count"].toInt();
        m_conversations.append(m);
    }
    // 按最后访问时间降序排列
    std::sort(m_conversations.begin(), m_conversations.end(),
              [](const ConversationMeta &a, const ConversationMeta &b) {
                  return a.lastAccessedAt > b.lastAccessedAt;
              });
}

void ConversationManager::save()
{
    if (m_dataPath.isEmpty()) return;
    QJsonArray arr;
    for (const auto &m : m_conversations) {
        QJsonObject o;
        o["thread_id"] = m.threadId;
        o["title"] = m.title;
        o["created_at"] = m.createdAt.toString(Qt::ISODate);
        o["last_access"] = m.lastAccessedAt.toString(Qt::ISODate);
        o["msg_count"] = m.messageCount;
        arr.append(o);
    }
    QFile f(m_dataPath);
    f.open(QIODevice::WriteOnly);
    f.write(QJsonDocument(arr).toJson(QJsonDocument::Indented));
    f.close();
}

// ── 会话操作 ———————————————————————————————————————————————
QString ConversationManager::currentThreadId() const
{
    return m_currentThreadId;
}

QStringList ConversationManager::allThreadIds() const
{
    QStringList ids;
    for (const auto &m : m_conversations) ids.append(m.threadId);
    return ids;
}

ConversationMeta ConversationManager::meta(const QString &threadId) const
{
    for (const auto &m : m_conversations)
        if (m.threadId == threadId) return m;
    return {};
}

QList<ConversationMeta> ConversationManager::listConversations() const
{
    return m_conversations;
}

void ConversationManager::newConversation()
{
    // 保存当前会话（如果已有消息）
    if (!m_currentThreadId.isEmpty()) save();

    // 创建新线程
    BackendClient::instance()->createNewThread();
    m_currentThreadId = BackendClient::instance()->threadId();

    ConversationMeta meta;
    meta.threadId = m_currentThreadId;
    meta.createdAt = QDateTime::currentDateTime();
    meta.lastAccessedAt = QDateTime::currentDateTime();
    meta.title = QStringLiteral("新对话");
    m_conversations.prepend(meta);

    save();
    emit conversationChanged(m_currentThreadId, meta.title);
    emit conversationListUpdated();
}

void ConversationManager::switchToConversation(const QString &threadId)
{
    if (threadId == m_currentThreadId) return;

    // 更新访问时间
    for (auto &m : m_conversations) {
        if (m.threadId == threadId) {
            m.lastAccessedAt = QDateTime::currentDateTime();
            break;
        }
    }

    // 切换线程（直接改内部 ID — 简单但有效）
    auto *be = BackendClient::instance();
    be->cancelStream();
    // 通过 createNewThread + 手动设置 threadId 方式切换
    // 注：LangGraph 平台会自动从 thread state 恢复历史消息
    m_currentThreadId = threadId;

    save();
    emit conversationChanged(threadId, meta(threadId).title);
}

void ConversationManager::recordMessage(const QString &message, bool isUser)
{
    // 找到或创建当前会话的元数据
    ConversationMeta *current = nullptr;
    for (auto &m : m_conversations) {
        if (m.threadId == m_currentThreadId) { current = &m; break; }
    }
    if (!current) {
        ConversationMeta meta;
        meta.threadId = m_currentThreadId;
        meta.createdAt = QDateTime::currentDateTime();
        meta.title = message.left(30);  // 首条消息作为标题
        m_conversations.prepend(meta);
        current = &m_conversations.first();
        emit conversationListUpdated();
    }

    current->lastAccessedAt = QDateTime::currentDateTime();
    current->messageCount++;
    // 如果是用户首条消息，更新标题
    if (isUser && current->messageCount <= 2) {
        current->title = message.left(30);
        emit conversationChanged(m_currentThreadId, current->title);
    }

    save();
    pruneIfNeeded();
}

// ── 淘汰策略 ———————————————————————————————————————————————
double ConversationManager::scoreOf(const ConversationMeta &m) const
{
    double daysSince = m.lastAccessedAt.daysTo(QDateTime::currentDateTime());
    if (daysSince < 0) daysSince = 0;
    // 最近活跃 + 内容丰富 = 高保留价值
    return 10.0 / (daysSince + 1.0) + m.messageCount * 0.2;
}

void ConversationManager::pruneIfNeeded()
{
    if (m_conversations.size() <= MAX_CONVERSATIONS) return;

    // 计算所有会话的得分，淘汰最低分的
    // 但始终保留当前会话
    QList<std::pair<double, QString>> scored;
    for (const auto &m : m_conversations) {
        if (m.threadId == m_currentThreadId) continue; // 不淘汰当前
        scored.append({scoreOf(m), m.threadId});
    }

    std::sort(scored.begin(), scored.end());

    int toRemove = m_conversations.size() - MAX_CONVERSATIONS;
    for (int i = 0; i < toRemove && i < scored.size(); ++i) {
        m_conversations.erase(
            std::remove_if(m_conversations.begin(), m_conversations.end(),
                [&](const ConversationMeta &m) { return m.threadId == scored[i].second; }),
            m_conversations.end());
    }

    save();
    emit conversationListUpdated();
}
