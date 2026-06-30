/**
 * @file    SpeechPlayer.cpp
 * @brief   语音播放器 —— 实现
 * @details
 * 使用 Qt6::Multimedia 播放预录制 WAV 音效，
 * 使用 Qt6::TextToSpeech 进行文字转语音合成。
 * @author  AniPet Team
 * @date    2025
 */

#include "SpeechPlayer.h"
#include <QCoreApplication>
#include <QDir>

SpeechPlayer::SpeechPlayer(QObject *parent)
    : QObject(parent)
{
    // 音效文件目录：<可执行文件目录>/voices/
    m_voiceDir = QDir(QCoreApplication::applicationDirPath()
                          .append(QStringLiteral("/voices")));

    // 初始化媒体播放器（用于 WAV 音效）
    m_player = new QMediaPlayer(this);
    m_audioOut = new QAudioOutput(this);
    m_player->setAudioOutput(m_audioOut);
    m_audioOut->setVolume(1.0f);

    // 初始化 TTS 引擎
    m_tts = new QTextToSpeech(this);
}

// ---------------------------------------------------------------------------
// play —— 按名称播放预录制 WAV 音效
// ---------------------------------------------------------------------------
void SpeechPlayer::play(const QString &name)
{
    if (!m_enabled) return;

    QString filePath = m_voiceDir.filePath(name + QStringLiteral(".wav"));
    if (QFile::exists(filePath)) {
        m_player->setSource(QUrl::fromLocalFile(filePath));
        m_player->play();
    }
}

// ---------------------------------------------------------------------------
// say —— 使用 TTS 引擎朗读文字
// ---------------------------------------------------------------------------
void SpeechPlayer::say(const QString &text)
{
    if (!m_enabled || text.isEmpty()) return;
    m_tts->say(text);
}

void SpeechPlayer::setEnabled(bool enabled)
{
    m_enabled = enabled;
    if (!enabled) {
        m_player->stop();
        m_tts->stop();
    }
}
