/**
 * @file    VoiceManager.h
 * @brief   语音唤醒管理器 —— 轮询后端语音识别结果
 * @details
 * 定时轮询后端语音识别 API，检测用户的语音指令。
 * 检测到有效语音命令后通过信号传递给 MainWindow，
 * 由 MainWindow 转发到聊天系统。
 *
 * 第三方库依赖：Qt6::Network（QNetworkAccessManager）
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QNetworkAccessManager>
#include <QTimer>

/**
 * @class VoiceManager
 * @brief 语音唤醒轮询管理器
 *
 * 以固定频率轮询后端 /api/voice/query 接口，
 * 检测到语音指令后发出 voiceCommandDetected 信号。
 */
class VoiceManager : public QObject
{
    Q_OBJECT

public:
    explicit VoiceManager(QObject *parent = nullptr);

    /// 设置后端 API 基础 URL
    void setBaseUrl(const QString &url);

public slots:
    /// 启用/禁用语音唤醒
    void setEnabled(bool enabled);

signals:
    void listeningStarted();                        ///< 开始监听
    void listeningStopped();                        ///< 停止监听
    void voiceCommandDetected(const QString &query); ///< 检测到语音指令
    void errorOccurred(const QString &msg);          ///< 发生错误

private slots:
    void pollVoice();  ///< 轮询语音识别结果（每 2 秒）

private:
    QNetworkAccessManager m_http;   ///< HTTP 客户端
    QString m_baseUrl;              ///< 后端基础 URL
    QTimer m_pollTimer;             ///< 轮询定时器
    bool m_enabled = true;          ///< 是否启用
};
