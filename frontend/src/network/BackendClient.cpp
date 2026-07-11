/**
 * @file    BackendClient.cpp
 * @brief   LangGraph Platform API 客户端 —— 实现
 * @details
 * 通过 LangGraph Platform REST API + SSE 流式获取 agent 响应。
 * 协议：POST /runs/stream  →  SSE（Server-Sent Events）
 * @author  AniPet Team
 * @date    2026
 */

#include "BackendClient.h"

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QNetworkRequest>
#include <QUrl>

// ============================================================================
// 单例
// ============================================================================
BackendClient *BackendClient::s_instance = nullptr;

BackendClient *BackendClient::instance()
{
    if (!s_instance) {
        s_instance = new BackendClient;
    }
    return s_instance;
}

BackendClient::BackendClient(QObject *parent)
    : QObject(parent)
{
    // 生成纯 UUID 作为 thread_id（LangGraph 要求 UUID 格式）
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

// ============================================================================
// URL
// ============================================================================
void BackendClient::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    while (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void BackendClient::createNewThread()
{
    cancelStream();
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

void BackendClient::ensureThreadCreated()
{
    // 发送一个微小的 POST 确保线程在 LangGraph 平台注册
    QJsonObject body;
    body[QStringLiteral("thread_id")] = m_threadId;
    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/threads")));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    QNetworkReply *reply = m_http.post(req,
        QJsonDocument(body).toJson(QJsonDocument::Compact));
    // fire-and-forget（不阻塞，不等待）
    connect(reply, &QNetworkReply::finished, reply, &QNetworkReply::deleteLater);
}

// ============================================================================
// cancelStream —— 取消当前 SSE 流
// ============================================================================
void BackendClient::resumeRun(bool approved)
{
    cancelStream();

    // LangGraph Platform resume: POST 带 command.resume 字段
    QJsonObject body;
    body[QStringLiteral("assistant_id")] = QStringLiteral("agent");

    QJsonObject command;
    command[QStringLiteral("resume")] = approved ? QJsonValue(QStringLiteral("approved")) : QJsonValue();
    body[QStringLiteral("command")] = command;

    QJsonObject configurable;
    configurable[QStringLiteral("thread_id")] = m_threadId;
    QJsonObject config;
    config[QStringLiteral("configurable")] = configurable;
    body[QStringLiteral("config")] = config;

    QJsonArray streamMode;
    streamMode.append(QStringLiteral("messages"));
    streamMode.append(QStringLiteral("events"));
    body[QStringLiteral("stream_mode")] = streamMode;

    QString endpoint = QStringLiteral("/threads/%1/runs/stream").arg(m_threadId);
    QNetworkRequest req(QUrl(m_baseUrl + endpoint));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    req.setRawHeader("Accept", "text/event-stream");

    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    m_currentReply = m_http.post(req, data);

    m_accumulatedText.clear();
    m_streaming = true;

    connect(m_currentReply, &QNetworkReply::readyRead,
            this, &BackendClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &BackendClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this,
            [this](QNetworkReply::NetworkError) {});
}

void BackendClient::cancelStream()
{
    if (m_currentReply) {
        m_currentReply->abort();
        m_currentReply->deleteLater();
        m_currentReply = nullptr;
    }
    m_sseBuffer.clear();
    m_currentEvent.clear();
    m_currentData.clear();
    m_streaming = false;
}

// ============================================================================
// sendChatMessage —— 发送聊天消息（SSE 流式）
// ============================================================================
void BackendClient::sendChatMessage(const QString &message)
{
    // 取消上一个未完成的流
    cancelStream();

    // 构建 LangGraph Platform 请求体
    // POST /runs/stream
    // Body: { "assistant_id": "agent",
    //         "input": {"messages": [{"role":"user","content":"..."}]},
    //         "config": {"configurable": {"thread_id": "..."}},
    //         "stream_mode": ["messages","events"] }
    QJsonArray msgs;
    QJsonObject userMsg;
    userMsg[QStringLiteral("role")] = QStringLiteral("user");
    userMsg[QStringLiteral("content")] = message;
    msgs.append(userMsg);

    QJsonObject input;
    input[QStringLiteral("messages")] = msgs;

    QJsonObject configurable;
    configurable[QStringLiteral("thread_id")] = m_threadId;

    QJsonObject config;
    config[QStringLiteral("configurable")] = configurable;

    QJsonArray streamMode;
    streamMode.append(QStringLiteral("messages"));
    streamMode.append(QStringLiteral("events"));

    QJsonObject body;
    body[QStringLiteral("assistant_id")] = QStringLiteral("agent");
    body[QStringLiteral("input")] = input;
    body[QStringLiteral("config")] = config;
    body[QStringLiteral("stream_mode")] = streamMode;

    // 发送 POST 请求（thread 端点 = 自动持久化 + 跨轮记忆）
    ensureThreadCreated();
    QString endpoint = QStringLiteral("/threads/%1/runs/stream").arg(m_threadId);
    QNetworkRequest req(QUrl(m_baseUrl + endpoint));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    req.setRawHeader("Accept", "text/event-stream");

    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    m_currentReply = m_http.post(req, data);

    m_accumulatedText.clear();
    m_streaming = true;

    connect(m_currentReply, &QNetworkReply::readyRead,
            this, &BackendClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &BackendClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this, [this](QNetworkReply::NetworkError e) {
        Q_UNUSED(e);
    });
}

// ============================================================================
// onReplyReadyRead —— 增量读取 SSE 数据
// ============================================================================
void BackendClient::onReplyReadyRead()
{
    if (!m_currentReply) return;
    QByteArray chunk = m_currentReply->readAll();
    processSseChunk(chunk);
}

// ============================================================================
// onReplyFinished —— SSE 流结束
// ============================================================================
void BackendClient::onReplyFinished()
{
    if (!m_currentReply) return;

    // 处理最后未完成的数据
    if (!m_sseBuffer.isEmpty()) {
        processSseChunk(QByteArrayLiteral("\n\n"));
    }

    // 如果有累积文本，发出 chatDone
    if (!m_accumulatedText.isEmpty()) {
        emit chatDone(m_accumulatedText);
    }

    // 检查是否有错误
    if (m_currentReply->error() != QNetworkReply::NoError &&
        m_currentReply->error() != QNetworkReply::OperationCanceledError) {
        QByteArray errBody = m_currentReply->readAll();
        emit chatError(QString::fromUtf8(errBody));
    }

    m_currentReply->deleteLater();
    m_currentReply = nullptr;
    m_streaming = false;
}

// ============================================================================
// processSseChunk —— SSE 增量解析
// ============================================================================
void BackendClient::processSseChunk(const QByteArray &chunk)
{
    m_sseBuffer.append(chunk);

    // 按 \r\n\r\n 分割完整事件（HTTP SSE 标准）
    while (true) {
        int idx = m_sseBuffer.indexOf("\r\n\r\n");
        if (idx < 0) break;

        QByteArray eventBlock = m_sseBuffer.left(idx);
        m_sseBuffer.remove(0, idx + 4);

        // 解析 event: 和 data: 字段
        QString eventType;
        QString dataContent;

        const QList<QByteArray> lines = eventBlock.split('\n');
        for (const QByteArray &rawLine : lines) {
            QByteArray line = rawLine;
            if (line.endsWith('\r'))
                line.chop(1);

            if (line.startsWith("event:")) {
                eventType = QString::fromUtf8(line.mid(6)).trimmed();
            } else if (line.startsWith("data:")) {
                QByteArray d = line.mid(5);
                if (d.startsWith(' ')) d.remove(0, 1);
                if (!dataContent.isEmpty())
                    dataContent += QLatin1Char('\n');
                dataContent += QString::fromUtf8(d);
            }
        }

        if (!eventType.isEmpty() || !dataContent.isEmpty()) {
            processSseEvent(eventType, dataContent);
        }
    }
}

// ============================================================================
// processSseEvent —— 分发 SSE 事件
// ============================================================================
void BackendClient::processSseEvent(const QString &eventType, const QString &data)
{
    // ── metadata: 忽略（run_id 等信息） ────────────────────
    if (eventType == QStringLiteral("metadata")) {
        return;
    }

    // ── messages/metadata: 模型元数据，忽略 ─────────────────
    if (eventType.startsWith(QStringLiteral("messages/metadata"))) {
        return;
    }

    // ── messages/partial: 只取文本 token（工具调用由 events/* 统一处理，避免重复）──
    if (eventType == QStringLiteral("messages/partial")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonArray msgs = doc.array();
        if (msgs.isEmpty()) return;

        QJsonObject msg = msgs.first().toObject();
        QString content = msg.value(QStringLiteral("content")).toString();
        if (!content.isEmpty()) {
            m_accumulatedText = content;
            emit chatTokenReceived(content);
        }
        // 工具调用统一由 events/* 处理，这里不再重复 emit
        return;
    }

    // ── messages/complete: 消息完成 ────────────────────────
    if (eventType == QStringLiteral("messages/complete")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonArray msgs = doc.array();
        if (!msgs.isEmpty()) {
            QJsonObject msg = msgs.first().toObject();
            QString content = msg.value(QStringLiteral("content")).toString();
            if (!content.isEmpty()) {
                m_accumulatedText = content;
                emit chatDone(content);
                return;
            }
        }
        if (!m_accumulatedText.isEmpty()) {
            emit chatDone(m_accumulatedText);
        }
        return;
    }

    // ── interrupt: 中断审批 ───────────────────────────────
    if (eventType == QStringLiteral("interrupt")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        QJsonObject obj = err.error == QJsonParseError::NoError ? doc.object() : QJsonObject();
        QJsonObject evtData;
        // 提取中断信息
        QString interruptId = obj.value(QStringLiteral("id")).toString();
        if (interruptId.isEmpty()) interruptId = QStringLiteral("approve-%1").arg(m_threadId);
        // 从中断数据中提取工具名和参数
        QJsonValue interruptValue = obj.value(QStringLiteral("value"));
        QString toolInfo;
        if (!interruptValue.isUndefined()) {
            toolInfo = QJsonDocument(interruptValue.toObject()).toJson(QJsonDocument::Compact);
        }
        evtData[QStringLiteral("approval_id")] = interruptId;
        evtData[QStringLiteral("tool")] = obj.value(QStringLiteral("name")).toString(QStringLiteral("tool_approval"));
        evtData[QStringLiteral("params")] = toolInfo;
        emit agentEvent(QStringLiteral("agent_confirm_required"), evtData);
        return;
    }

    // ── events: 工具调用等运行时事件 ──────────────────────
    if (eventType == QStringLiteral("events")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonObject evt = doc.object();
        QString eventName = evt.value(QStringLiteral("event")).toString();
        QString toolName = evt.value(QStringLiteral("name")).toString();

        if (eventName == QStringLiteral("on_chat_model_start")) {
            emit agentEvent(QStringLiteral("agent_think"), QJsonObject());
        } else if (eventName == QStringLiteral("on_tool_start")) {
            QJsonObject d;
            d[QStringLiteral("tool")] = toolName;
            QJsonObject inputData = evt.value(QStringLiteral("data")).toObject()
                                    .value(QStringLiteral("input")).toObject();
            d[QStringLiteral("params")] = QString::fromUtf8(
                QJsonDocument(inputData).toJson(QJsonDocument::Compact));
            emit agentEvent(QStringLiteral("agent_executing"), d);
        } else if (eventName == QStringLiteral("on_tool_end")) {
            QJsonObject d;
            d[QStringLiteral("tool")] = toolName;
            QString output = evt.value(QStringLiteral("data")).toObject()
                             .value(QStringLiteral("output")).toString();
            d[QStringLiteral("result")] = output.left(200);
            emit agentEvent(QStringLiteral("agent_executed"), d);
        }
        return;
    }

    // ── error ─────────────────────────────────────────────
    if (eventType == QStringLiteral("error")) {
        emit chatError(data);
        return;
    }

    // 未知事件 — 安全忽略
}
