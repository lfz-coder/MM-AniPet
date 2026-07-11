/**
 * @file    BackendClient.h
 * @brief   LangGraph Platform API 客户端（SSE 流式通信 + 线程持久化）
 * @details
 * 通过 LangGraph Platform 的 REST API 与 agent 通信：
 * - POST /threads/{thread_id}/runs/stream  → SSE 流式聊天 + 自动状态持久化
 * - 自动管理 thread_id 以保持多轮对话记忆
 * - 解析 SSE 事件：messages（流式 token）、events（工具调用）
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

class BackendClient : public QObject
{
    Q_OBJECT

public:
    static BackendClient *instance();

    void setBaseUrl(const QString &url);

    // —— 核心 API ———————————————————————————————————————————
    void sendChatMessage(const QString &message);       ///< 发送聊天消息（SSE 流式响应）
    void cancelStream();                                 ///< 取消当前流
    void createNewThread();                              ///< 创建新会话线程（UUID）
    void resumeRun(bool approved);                      ///< 恢复中断的审批流程

    bool isStreaming() const { return m_streaming; }
    QNetworkAccessManager *nam() { return &m_http; }
    QString threadId() const { return m_threadId; }

signals:
    void chatTokenReceived(const QString &token);
    void chatDone(const QString &fullText);
    void chatError(const QString &error);
    void agentEvent(const QString &type, const QJsonObject &data);

private slots:
    void onReplyReadyRead();
    void onReplyFinished();

private:
    explicit BackendClient(QObject *parent = nullptr);
    static BackendClient *s_instance;

    void processSseChunk(const QByteArray &chunk);
    void processSseEvent(const QString &eventType, const QString &data);
    void ensureThreadCreated();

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
