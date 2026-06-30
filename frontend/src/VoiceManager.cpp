/**
 * @file    VoiceManager.cpp
 * @brief   语音唤醒管理器 —— 实现
 * @details
 * 每 2 秒轮询后端 /api/voice/query 接口，
 * 检测到有效语音命令后通过信号传递。
 * @author  AniPet Team
 * @date    2025
 */

#include "VoiceManager.h"
#include <QNetworkRequest>
#include <QNetworkReply>
#include <QJsonDocument>
#include <QJsonObject>
#include <QUrl>

VoiceManager::VoiceManager(QObject *parent)
    : QObject(parent)
{
    m_pollTimer.setInterval(2000); // 每 2 秒轮询一次
    connect(&m_pollTimer, &QTimer::timeout, this, &VoiceManager::pollVoice);
}

void VoiceManager::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    while (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void VoiceManager::setEnabled(bool enabled)
{
    m_enabled = enabled;
    if (enabled) {
        m_pollTimer.start();
        emit listeningStarted();
    } else {
        m_pollTimer.stop();
        emit listeningStopped();
    }
}

// ---------------------------------------------------------------------------
// pollVoice —— 轮询后端语音识别结果
// ---------------------------------------------------------------------------
void VoiceManager::pollVoice()
{
    if (!m_enabled) return;

    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/api/voice/query")));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    QNetworkReply *reply = m_http.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            QJsonDocument doc = QJsonDocument::fromJson(reply->readAll());
            QJsonObject obj = doc.object();
            QString query = obj.value(QStringLiteral("query")).toString();
            if (!query.isEmpty())
                emit voiceCommandDetected(query);
        }
        // 轮询阶段的错误静默忽略（后端可能尚未启动语音服务）
    });
}
