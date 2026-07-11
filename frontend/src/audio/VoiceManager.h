/**
 * @file    VoiceManager.h
 * @brief   语音唤醒管理器 —— 预留接口（待本地 STT 集成）
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QTimer>

/**
 * @class VoiceManager
 * @brief 语音唤醒管理器
 *
 * 当前为预留接口。语音识别需要本地 STT 方案（如 Whisper、Vosk）
 * 或独立语音服务，不在 LangGraph API 范围内。
 */
class VoiceManager : public QObject
{
    Q_OBJECT

public:
    explicit VoiceManager(QObject *parent = nullptr);

public slots:
    void setEnabled(bool enabled);

signals:
    void listeningStarted();
    void listeningStopped();
    void voiceCommandDetected(const QString &query);
    void errorOccurred(const QString &msg);

private:
    QTimer m_pollTimer;
    bool m_enabled = true;
};
