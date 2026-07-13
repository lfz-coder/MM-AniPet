/**
 * @file    NetClient.cpp
 * @brief   LangGraph Platform API 客户端 —— MVC Network 层实现
 * @details
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\network\netclient.cpp
 *
 * 职责：纯网络通信（HTTP POST + SSE 解析）
 * - 不持有业务数据
 * - 通过 emit m_dataCenter->signal() 通知 UI（对标 findFriend）
 * - 由 DataCenter 持有和调用
 *
 * @author  AniPet Team
 * @date    2026
 */

#include "NetClient.h"
#include "state/DataCenter.h"

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QNetworkRequest>
#include <QUrl>

// ============================================================================
// 构造
// ============================================================================
NetClient::NetClient(QObject *parent)
    : QObject(parent)
{
    // 生成纯 UUID 作为 thread_id（LangGraph 要求 UUID 格式）
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

// ============================================================================
// URL
// ============================================================================
void NetClient::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    while (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void NetClient::createNewThread()
{
    cancelStream();
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

void NetClient::ensureThreadCreated()
{
    QJsonObject body;
    body[QStringLiteral("thread_id")] = m_threadId;
    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/threads")));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    QNetworkReply *reply = m_http.post(req,
        QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, reply, &QNetworkReply::deleteLater);
}

// ============================================================================
// pingHealth —— 健康检查 → emit DataCenter 信号
// ============================================================================
void NetClient::pingHealth()
{
    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/ok")));
    QNetworkReply *reply = m_http.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        bool ok = (reply->error() == QNetworkReply::NoError);
        if (m_dataCenter)
            emit m_dataCenter->connectionChanged(ok);   // ★ emit DataCenter 信号
    });
}

// ============================================================================
// cancelStream —— 取消当前 SSE 流
// ============================================================================
void NetClient::cancelStream()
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
// resumeRun —— 恢复中断的审批流程
// ============================================================================
void NetClient::resumeRun(bool approved)
{
    cancelStream();

    QJsonObject body;
    body[QStringLiteral("assistant_id")] = QStringLiteral("agent");

    QJsonObject command;
    command[QStringLiteral("resume")] = approved
        ? QJsonValue(QStringLiteral("approved")) : QJsonValue();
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
            this, &NetClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &NetClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this,
            [this](QNetworkReply::NetworkError) {});
}

// ============================================================================
// sendChatMessage —— 发送聊天消息（SSE 流式）
// ============================================================================
void NetClient::sendChatMessage(const QString &message)
{
    cancelStream();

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
            this, &NetClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &NetClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this,
            [this](QNetworkReply::NetworkError e) { Q_UNUSED(e); });
}

// ============================================================================
// onReplyReadyRead —— 增量读取 SSE 数据
// ============================================================================
void NetClient::onReplyReadyRead()
{
    if (!m_currentReply) return;
    QByteArray chunk = m_currentReply->readAll();
    processSseChunk(chunk);
}

// ============================================================================
// onReplyFinished —— SSE 流结束
// ============================================================================
void NetClient::onReplyFinished()
{
    if (!m_currentReply) return;

    if (!m_sseBuffer.isEmpty())
        processSseChunk(QByteArrayLiteral("\n\n"));

    if (!m_accumulatedText.isEmpty()) {
        if (m_dataCenter)
            emit m_dataCenter->chatDone(m_accumulatedText);  // ★ emit DataCenter 信号
    }

    if (m_currentReply->error() != QNetworkReply::NoError &&
        m_currentReply->error() != QNetworkReply::OperationCanceledError) {
        QByteArray errBody = m_currentReply->readAll();
        if (m_dataCenter)
            emit m_dataCenter->chatError(QString::fromUtf8(errBody));
    }

    m_currentReply->deleteLater();
    m_currentReply = nullptr;
    m_streaming = false;
}

// ============================================================================
// processSseChunk —— SSE 增量解析
// ============================================================================
void NetClient::processSseChunk(const QByteArray &chunk)
{
    m_sseBuffer.append(chunk);

    while (true) {
        int idx = m_sseBuffer.indexOf("\r\n\r\n");
        if (idx < 0) break;

        QByteArray eventBlock = m_sseBuffer.left(idx);
        m_sseBuffer.remove(0, idx + 4);

        QString eventType;
        QString dataContent;

        const QList<QByteArray> lines = eventBlock.split('\n');
        for (const QByteArray &rawLine : lines) {
            QByteArray line = rawLine;
            if (line.endsWith('\r')) line.chop(1);

            if (line.startsWith("event:"))
                eventType = QString::fromUtf8(line.mid(6)).trimmed();
            else if (line.startsWith("data:")) {
                QByteArray d = line.mid(5);
                if (d.startsWith(' ')) d.remove(0, 1);
                if (!dataContent.isEmpty())
                    dataContent += QLatin1Char('\n');
                dataContent += QString::fromUtf8(d);
            }
        }

        if (!eventType.isEmpty() || !dataContent.isEmpty())
            processSseEvent(eventType, dataContent);
    }
}

// ============================================================================
// processSseEvent —— 分发 SSE 事件 → emit DataCenter 信号（对标 findFriend）
// ============================================================================
void NetClient::processSseEvent(const QString &eventType, const QString &data)
{
    // ── metadata / messages/metadata: 忽略 ───────────────
    if (eventType == QStringLiteral("metadata")) return;
    if (eventType.startsWith(QStringLiteral("messages/metadata"))) return;

    // ── messages/partial: 流式 token ──────────────────────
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
            if (m_dataCenter)
                emit m_dataCenter->chatTokenReceived(content);  // ★ emit DataCenter 信号
        }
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
                if (m_dataCenter)
                    emit m_dataCenter->chatDone(content);  // ★ emit DataCenter 信号
                return;
            }
        }
        if (!m_accumulatedText.isEmpty()) {
            if (m_dataCenter)
                emit m_dataCenter->chatDone(m_accumulatedText);
        }
        return;
    }

    // ── interrupt: 中断审批 ───────────────────────────────
    if (eventType == QStringLiteral("interrupt")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        QJsonObject obj = err.error == QJsonParseError::NoError
                              ? doc.object() : QJsonObject();
        QJsonObject evtData;
        QString interruptId = obj.value(QStringLiteral("id")).toString();
        if (interruptId.isEmpty())
            interruptId = QStringLiteral("approve-%1").arg(m_threadId);
        QJsonValue interruptValue = obj.value(QStringLiteral("value"));
        QString toolInfo;
        if (!interruptValue.isUndefined())
            toolInfo = QJsonDocument(interruptValue.toObject())
                           .toJson(QJsonDocument::Compact);
        evtData[QStringLiteral("approval_id")] = interruptId;
        evtData[QStringLiteral("tool")] =
            obj.value(QStringLiteral("name"))
                .toString(QStringLiteral("tool_approval"));
        evtData[QStringLiteral("params")] = toolInfo;
        if (m_dataCenter)
            emit m_dataCenter->agentEvent(
                QStringLiteral("agent_confirm_required"), evtData);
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
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_think"), QJsonObject());
        } else if (eventName == QStringLiteral("on_tool_start")) {
            QJsonObject d;
            d[QStringLiteral("tool")] = toolName;
            QJsonObject inputData = evt.value(QStringLiteral("data")).toObject()
                                    .value(QStringLiteral("input")).toObject();
            d[QStringLiteral("params")] = QString::fromUtf8(
                QJsonDocument(inputData).toJson(QJsonDocument::Compact));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_executing"), d);
        } else if (eventName == QStringLiteral("on_tool_end")) {
            QJsonObject d;
            d[QStringLiteral("tool")] = toolName;
            QString output = evt.value(QStringLiteral("data")).toObject()
                             .value(QStringLiteral("output")).toString();
            d[QStringLiteral("result")] = output.left(200);
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_executed"), d);
        }
        return;
    }

    // ── error ─────────────────────────────────────────────
    if (eventType == QStringLiteral("error")) {
        if (m_dataCenter)
            emit m_dataCenter->chatError(data);
        return;
    }
}
