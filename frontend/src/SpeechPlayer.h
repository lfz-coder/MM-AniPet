/**
 * @file    SpeechPlayer.h
 * @brief   语音播放器 —— WAV 音效 + TTS 文字转语音
 * @details
 * 提供两种语音输出方式：
 * - WAV 文件播放：预录制的音效片段（如叫声、笑声）
 * - TTS 文字转语音：使用 Qt TextToSpeech 引擎实时合成
 *
 * 第三方库依赖：Qt6::Multimedia（QMediaPlayer/QAudioOutput）、
 *               Qt6::TextToSpeech（QTextToSpeech）
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QMediaPlayer>
#include <QAudioOutput>
#include <QTextToSpeech>
#include <QDir>

/**
 * @class SpeechPlayer
 * @brief 语音播放器（WAV 音效 + TTS 合成）
 *
 * 管理宠物音效播放和文字转语音，支持启用/禁用切换。
 */
class SpeechPlayer : public QObject
{
    Q_OBJECT

public:
    explicit SpeechPlayer(QObject *parent = nullptr);

    /// 播放预录制 WAV 音效（按名称查找 voices/ 目录）
    void play(const QString &name);
    /// 使用 TTS 朗读文字
    void say(const QString &text);
    /// 设置语音播报开关
    void setEnabled(bool enabled);

private:
    QMediaPlayer *m_player = nullptr;   ///< 媒体播放器
    QAudioOutput *m_audioOut = nullptr; ///< 音频输出
    QTextToSpeech *m_tts = nullptr;     ///< TTS 引擎
    bool m_enabled = true;              ///< 是否启用语音
    QDir m_voiceDir;                    ///< 音效文件目录
};
