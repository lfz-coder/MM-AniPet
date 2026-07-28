/**
 * @file    SpeechPlayer.h
 * @brief   语音播放器 —— WAV 音效播放 + TTS 文字转语音合成
 * @details
 * 为桌面宠物提供完整的语音输出能力，包含两种互补的语音通道：
 *
 * 【WAV 音效通道】
 * - 播放预录制的 .wav 音效文件（如宠物叫声、笑声、叹息等）
 * - 音效文件统一存放在可执行文件同级的 voices/ 目录下
 * - 通过 play(name) 按文件名（不含扩展名）查找并播放对应音效
 * - 底层使用 Qt6::Multimedia 模块（QMediaPlayer + QAudioOutput）
 *
 * 【TTS 合成通道】
 * - 使用 Qt6::TextToSpeech 引擎将任意文本实时合成为语音
 * - 通过 say(text) 触发朗读，适用于 AI 对话回复的语音播报
 * - 依赖操作系统级别的 TTS 引擎（Windows: SAPI5, macOS: NSSpeechSynthesizer）
 *
 * 【开关控制】
 * - m_enabled 标志位统一控制两个通道的启用/禁用
 * - 当 m_enabled == false 时，play() 和 say() 均静默返回，不产生任何音频输出
 *
 * 第三方库依赖：
 *   Qt6::Multimedia  —— QMediaPlayer（音频解码）、QAudioOutput（音频设备输出）
 *   Qt6::TextToSpeech —— QTextToSpeech（操作系统 TTS 引擎调用）
 *
 * 使用示例：
 * @code
 *   SpeechPlayer sp;
 *   sp.play("meow");        // 播放 voices/meow.wav
 *   sp.say("你好，主人！");  // TTS 朗读
 *   sp.setEnabled(false);   // 静音
 * @endcode
 *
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
 * @brief 语音播放器（WAV 音效 + TTS 合成，双通道输出）
 *
 * 统一管理桌面宠物的所有音频输出。内部持有 QMediaPlayer
 * （用于 WAV 音效）和 QTextToSpeech（用于 TTS 合成），
 * 通过 m_enabled 标志位提供全局静音开关。
 *
 * 使用方式：
 * 1. 构造后即可直接调用 play() / say()
 * 2. 无需手动管理媒体播放器生命周期，本类拥有所有权
 * 3. 音效文件默认查找路径为 QDir::currentPath() + "/voices/"
 */
class SpeechPlayer : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造语音播放器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作包括：
     * - 创建 QMediaPlayer 实例并绑定 QAudioOutput（设置默认音量）
     * - 创建 QTextToSpeech 实例（使用系统默认引擎）
     * - 设置 m_voiceDir 指向应用程序所在目录下的 voices/ 子目录
     *
     * 注意：构造函数不会阻塞，TTS 引擎初始化是异步的。
     */
    explicit SpeechPlayer(QObject *parent = nullptr);

    /**
     * @brief 播放预录制的 WAV 音效文件
     * @param name 音效名称（不含 .wav 扩展名），对应 voices/ 目录下的 <name>.wav 文件
     *
     * 工作流程：
     * 1. 检查 m_enabled 标志，若为 false 则静默返回
     * 2. 在 m_voiceDir 中查找 "<name>.wav" 文件
     * 3. 若文件存在，通过 QMediaPlayer::setSource() 加载并播放
     * 4. 若文件不存在，静默跳过（不报错，防止因缺失音效文件而中断运行）
     *
     * 使用场景：
     * - play("meow") → 播放猫叫声
     * - play("happy") → 播放开心音效
     * - play("alert") → 播放提醒音效
     *
     * 注意：每次调用会中断当前正在播放的音效（如果正在播放），
     * 因为 QMediaPlayer 同一时间只能播放一个媒体源。
     */
    void play(const QString &name);

    /**
     * @brief 使用 TTS 引擎将文字合成为语音并朗读
     * @param text 待朗读的文本内容（支持中文、英文等多语言，取决于系统 TTS 引擎）
     *
     * 工作流程：
     * 1. 检查 m_enabled 标志，若为 false 则静默返回
     * 2. 调用 QTextToSpeech::say(text) 将文本送入 TTS 引擎队列
     * 3. TTS 引擎异步合成并播放，不会阻塞调用线程
     *
     * 使用场景：
     * - say("早上好，今天天气不错哦~")  → AI 问候语播报
     * - say("该休息一下了喵！")         → 提醒类播报
     * - say("这个问题我是这样想的...")   → AI 回答播报
     *
     * 注意：QTextToSpeech 内部维护消息队列，连续调用 say() 会导致
     * 语音排队播放而非打断。若需打断当前语音，可先调用 QTextToSpeech::stop()。
     * 不同操作系统 TTS 引擎的音色、语速、支持语言各有差异，
     * 可通过 QTextToSpeech::setVoice() / setRate() 进行调整。
     */
    void say(const QString &text);

    /**
     * @brief 设置全局语音播报开关
     * @param enabled true = 启用语音输出（默认），false = 静音（play 和 say 均不做任何操作）
     *
     * 该开关同时影响 WAV 音效通道和 TTS 合成通道。
     * 设置为 false 后，所有 play() 和 say() 调用将静默跳过，
     * 不会播放任何音频。
     *
     * 使用场景：
     * - 用户点击"静音"按钮 → setEnabled(false)
     * - 用户在设置面板切换语音播报 → setEnabled(true/false)
     * - 宠物进入休眠模式时自动静音 → setEnabled(false)
     *
     * 注意：设置为 false 不会停止当前正在播放的音频，
     * 只会阻止后续的播放请求。如需立即中断播放，需额外调用
     * m_player->stop() 和 m_tts->stop()。
     */
    void setEnabled(bool enabled);

private:
    QMediaPlayer *m_player = nullptr;
    ///< Qt 多媒体播放器实例
    ///< 用于加载和播放 WAV 音效文件，支持异步播放
    ///< 通过 setSource(QUrl) 设置音频源，play() 开始播放

    QAudioOutput *m_audioOut = nullptr;
    ///< Qt 音频输出设备抽象
    ///< 绑定到 m_player，控制音量、静音等输出属性
    ///< 在构造函数中与 m_player 关联

    QTextToSpeech *m_tts = nullptr;
    ///< Qt TTS 文字转语音引擎实例
    ///< 使用操作系统默认 TTS 后端（Windows: SAPI5, macOS: NSSpeechSynthesizer）
    ///< 支持 say() 异步朗读，内部维护朗读队列

    bool m_enabled = true;
    ///< 语音播报总开关标志位
    ///< true = 正常播放（默认值），false = 全局静音
    ///< 在 play() 和 say() 入口处检查，设为 false 时两个通道均静默返回

    QDir m_voiceDir;
    ///< WAV 音效文件搜索目录
    ///< 默认指向应用程序当前工作目录下的 voices/ 子目录
    ///< play(name) 在此目录中查找 "<name>.wav" 文件
};
