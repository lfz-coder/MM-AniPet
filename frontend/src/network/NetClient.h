/**
 * @file    NetClient.h
 * @brief   LangGraph Platform API 客户端（SSE 流式通信 + 线程持久化）
 * @details
 * MVC 角色：Network 层（对标 findFriend 的 network::NetClient）
 * - 由 DataCenter 持有（非单例）
 * - SSE 事件通过 emit m_dataCenter->signal() 通知 UI
 * - 对照参考：E:\findFriend\wChat\Client\ChatClient\network\netclient.h
 *
 * 启动方式：cd agent && langgraph dev  （默认端口 2024）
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

class NetClient : public QObject
{
    Q_OBJECT

public:
    explicit NetClient(QObject *parent = nullptr);

    void setDataCenter(DataCenter *dc) { m_dataCenter = dc; }
    void setBaseUrl(const QString &url);

    // —— 核心 API ———————————————————————————————————————————
    void sendChatMessage(const QString &message);       ///< 发送聊天消息（SSE 流式）
    void cancelStream();                                 ///< 取消当前流
    void createNewThread();                              ///< 创建新会话线程（UUID）
    void resumeRun(bool approved);                      ///< 恢复中断的审批流程
    void pingHealth();                                   ///< 健康检查 GET /ok

    bool isStreaming() const { return m_streaming; }
    QString threadId() const { return m_threadId; }
    void setThreadId(const QString &id) { m_threadId = id; }

private slots:
    void onReplyReadyRead();
    void onReplyFinished();

private:
    void processSseChunk(const QByteArray &chunk);
    void processSseEvent(const QString &eventType, const QString &data);
    void ensureThreadCreated();

    DataCenter *m_dataCenter = nullptr;
    QNetworkAccessManager m_http;
    QString m_baseUrl;
    QString m_threadId;

    QNetworkReply *m_currentReply = nullptr;
    QByteArray m_sseBuffer;
    QString m_currentEvent;
    QString m_currentData;
    QString m_accumulatedText;
    bool m_streaming = false;
};
