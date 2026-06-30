/**
 * @file    BackendClient.cpp
 * @brief   后端 HTTP/WebSocket 通信客户端 —— 实现
 * @details
 * 实现后端通信的单例模式与全部 API 调用：
 * - WebSocket 连接管理与指数退避重连
 * - REST API 封装（配置 CRUD、状态轮询、聊天发送）
 * - WebSocket 消息分发（chat_token、chat_done、broadcast、agent_*）
 * @author  lfz-coder
 * @date    2026
 */

#include "BackendClient.h"

#include <QJsonDocument>
#include <QJsonObject>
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
    // —— 绑定 WebSocket 信号 ————————————————————————————————
    connect(&m_ws, &QWebSocket::connected,
            this, &BackendClient::onWsConnected);
    connect(&m_ws, &QWebSocket::disconnected,
            this, &BackendClient::onWsDisconnected);
    connect(&m_ws, &QWebSocket::textMessageReceived,
            this, &BackendClient::onWsTextMessage);
    connect(&m_ws, &QWebSocket::errorOccurred,
            this, &BackendClient::onWsError);

    // 重连定时器（单次触发，每次断开后重新启动）
    m_reconnectTimer.setSingleShot(true);
    connect(&m_reconnectTimer, &QTimer::timeout,
            this, &BackendClient::attemptReconnect);
}

// ============================================================================
// URL 辅助方法
// ============================================================================
void BackendClient::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    while (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

QString BackendClient::wsUrl() const
{
    // 从 HTTP baseUrl 推导 WebSocket URL
    // 例: http://127.0.0.1:51910  →  ws://127.0.0.1:51910/ws
    QUrl httpUrl(m_baseUrl);
    QString scheme = (httpUrl.scheme() == QStringLiteral("https"))
                         ? QStringLiteral("wss")
                         : QStringLiteral("ws");
    return QStringLiteral("%1://%2:%3/ws")
        .arg(scheme)
        .arg(httpUrl.host())
        .arg(httpUrl.port());
}

// ============================================================================
// 连接管理
// ============================================================================
void BackendClient::connectToServer()
{
    m_intentionalClose = false;
    m_reconnectTimer.stop();
    m_ws.open(QUrl(wsUrl()));
}

void BackendClient::disconnectFromServer()
{
    m_intentionalClose = true;
    m_reconnectTimer.stop();

    // 发送关闭通知，让后端优雅清理资源
    if (m_ws.state() == QAbstractSocket::ConnectedState) {
        QJsonObject shutdownMsg;
        shutdownMsg[QStringLiteral("type")] = QStringLiteral("shutdown");
        m_ws.sendTextMessage(QString::fromUtf8(
            QJsonDocument(shutdownMsg).toJson(QJsonDocument::Compact)));
        m_ws.close();
    } else {
        m_ws.close();
    }
}

bool BackendClient::isConnected() const
{
    return m_ws.state() == QAbstractSocket::ConnectedState;
}

// ============================================================================
// WebSocket 回调
// ============================================================================
void BackendClient::onWsConnected()
{
    m_reconnectDelay = 1;   // 连接成功后重置退避计时
    emit connected();
}

void BackendClient::onWsDisconnected()
{
    emit disconnected();

    if (!m_intentionalClose) {
        m_reconnectTimer.start(m_reconnectDelay * 1000);
    }
}

void BackendClient::onWsError(QAbstractSocket::SocketError error)
{
    Q_UNUSED(error)
    emit errorOccurred(m_ws.errorString());
}

void BackendClient::onWsTextMessage(const QString &message)
{
    QJsonParseError parseError;
    QJsonDocument doc = QJsonDocument::fromJson(message.toUtf8(), &parseError);
    if (parseError.error != QJsonParseError::NoError) {
        return;
    }

    QJsonObject obj = doc.object();
    QString type = obj.value(QStringLiteral("type")).toString();

    // —— 按消息类型分发 —————————————————————————————————————
    if (type == QStringLiteral("chat_token")) {
        QString token = obj.value(QStringLiteral("token")).toString();
        emit chatTokenReceived(token);
    } else if (type == QStringLiteral("chat_done")) {
        QString fullText = obj.value(QStringLiteral("full_text")).toString();
        emit chatDone(fullText);
    } else if (type == QStringLiteral("broadcast")) {
        QString phrase = obj.value(QStringLiteral("text")).toString();
        emit broadcastReceived(phrase);
    } else if (type == QStringLiteral("greeting")) {
        QString greeting = obj.value(QStringLiteral("text")).toString();
        emit greetingReceived(greeting);
    } else if (type == QStringLiteral("error")) {
        QString errorMsg = obj.value(QStringLiteral("message")).toString();
        emit errorOccurred(errorMsg);
    } else if (type.startsWith(QStringLiteral("agent_"))) {
        emit agentEvent(type, obj);
    }
}

// ---------------------------------------------------------------------------
// attemptReconnect —— 指数退避重连：1→2→4→8→16→30（秒）
// ---------------------------------------------------------------------------
void BackendClient::attemptReconnect()
{
    m_ws.open(QUrl(wsUrl()));
    if (m_reconnectDelay < 30) {
        m_reconnectDelay *= 2;
    }
}

// ============================================================================
// HTTP 辅助方法
// ============================================================================
QNetworkReply *BackendClient::get(const QString &path)
{
    QNetworkRequest request(QUrl(m_baseUrl + path));
    request.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
    return m_http.get(request);
}

QNetworkReply *BackendClient::post(const QString &path, const QJsonObject &body)
{
    QNetworkRequest request(QUrl(m_baseUrl + path));
    request.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    return m_http.post(request, data);
}

QNetworkReply *BackendClient::put(const QString &path, const QJsonObject &body)
{
    QNetworkRequest request(QUrl(m_baseUrl + path));
    request.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    return m_http.put(request, data);
}

// ============================================================================
// 公共 HTTP API
// ============================================================================

// ---------------------------------------------------------------------------
// checkHealth —— 健康检查 GET /api/health
// ---------------------------------------------------------------------------
void BackendClient::checkHealth()
{
    QNetworkReply *reply = get(QStringLiteral("/api/health"));
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            emit healthOk();
        } else {
            emit healthFailed();
        }
    });
}

// ---------------------------------------------------------------------------
// fetchConfig —— 获取配置 GET /api/config
// ---------------------------------------------------------------------------
void BackendClient::fetchConfig()
{
    QNetworkReply *reply = get(QStringLiteral("/api/config"));
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            emit configReceived(doc.object());
        } else {
            emit errorOccurred(reply->errorString());
        }
    });
}

// ---------------------------------------------------------------------------
// updateConfig —— 更新配置 PUT /api/config
// ---------------------------------------------------------------------------
void BackendClient::updateConfig(const QJsonObject &changes)
{
    QNetworkReply *reply = put(QStringLiteral("/api/config"), changes);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            // 更新成功后重新拉取完整配置
            fetchConfig();
        } else {
            emit errorOccurred(reply->errorString());
        }
    });
}

// ---------------------------------------------------------------------------
// fetchNextStatus —— 获取下一条广播 GET /api/status/next
// ---------------------------------------------------------------------------
void BackendClient::fetchNextStatus()
{
    QNetworkReply *reply = get(QStringLiteral("/api/status/next"));
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            QString phrase = doc.object().value(QStringLiteral("phrase")).toString();
            emit statusReceived(phrase);
        } else {
            emit errorOccurred(reply->errorString());
        }
    });
}

// ---------------------------------------------------------------------------
// markStatusDone —— 标记广播已展示 POST /api/status/done
// ---------------------------------------------------------------------------
void BackendClient::markStatusDone(const QString &phrase)
{
    QJsonObject body;
    body[QStringLiteral("phrase")] = phrase;
    QNetworkReply *reply = post(QStringLiteral("/api/status/done"), body);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() != QNetworkReply::NoError) {
            emit errorOccurred(reply->errorString());
        }
    });
}

// ---------------------------------------------------------------------------
// sendChatMessage —— 发送聊天消息 POST /api/chat
// ---------------------------------------------------------------------------
void BackendClient::sendChatMessage(const QString &message)
{
    QJsonObject body;
    body[QStringLiteral("message")] = message;
    QNetworkReply *reply = post(QStringLiteral("/api/chat"), body);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() != QNetworkReply::NoError) {
            int statusCode = reply->attribute(
                QNetworkRequest::HttpStatusCodeAttribute).toInt();
            QByteArray responseBody = reply->readAll();
            QString detail;
            if (!responseBody.isEmpty()) {
                QJsonDocument doc = QJsonDocument::fromJson(responseBody);
                detail = doc.object().value(QStringLiteral("detail"))
                             .toString(QString::fromUtf8(responseBody));
            } else {
                detail = reply->errorString();
            }
            Q_UNUSED(statusCode)
            emit chatError(detail);
        }
        // 成功时 token 通过 WebSocket 推送，此处无需额外处理
    });
}
