/**
 * @file    VoiceManager.h
 * @brief   语音唤醒管理器 —— 键盘热键唤醒 + 预留本地 STT 集成接口
 * @details
 * 管理桌面宠物的语音/键盘唤醒功能，当前阶段使用键盘热键（F2）作为
 * 主要唤醒方式，同时预留了本地语音识别（STT）的完整信号接口。
 *
 * 【当前实现（键盘唤醒）】
 * - 监听全局热键事件（F2 键），触发语音指令输入流程
 * - 通过定时轮询（m_pollTimer）作为占位检测机制
 * - 语音指令文本通过 voiceCommandDetected 信号传递给 DataCenter
 *
 * 【预留接口（STT 语音识别）】
 * - listeningStarted / listeningStopped → 语音监听生命周期信号
 * - voiceCommandDetected → 识别结果输出信号
 * - errorOccurred → 识别错误通知信号
 * - 后续可对接本地 STT 引擎：
 *   · whisper.cpp（OpenAI Whisper 的 C++ 移植，本地离线识别）
 *   · Vosk（轻量级离线语音识别，支持中文）
 *   · 系统自带语音识别 API（Windows Speech API / macOS Speech Framework）
 *
 * 【数据流架构】
 *   用户按键/语音 → VoiceManager → voiceCommandDetected(query)
 *   → DataCenter::sendChatMessageAsync(query) → NetClient → LangGraph 后端
 *
 * 注：完整的麦克风采集 + VAD（Voice Activity Detection）+ STT
 * 流水线不在 LangGraph API 范围内，需额外集成。
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QTimer>

/**
 * @class VoiceManager
 * @brief 语音唤醒管理器（热键 + 预留 STT 接口）
 *
 * 当前阶段以键盘热键（F2）为主要交互方式触发语音输入，
 * 同时预留完整的 STT 语音识别信号接口，便于后续升级到
 * 真正的语音唤醒。
 *
 * 生命周期：
 * 1. 构造 → 启用（m_enabled = true）→ 开始监听
 * 2. 按键 / 语音检测 → emit voiceCommandDetected(query)
 * 3. 外部处理完成后继续监听下一轮
 * 4. setEnabled(false) → 暂停监听
 */
class VoiceManager : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造语音唤醒管理器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作：
     * - 启动 m_pollTimer 定时器，按固定间隔轮询检测条件
     * - 设置 m_enabled = true 作为默认启用状态
     *
     * 注意：当前实现不包含实际音频设备初始化，
     * 仅做定时器级别的占位轮询。
     */
    explicit VoiceManager(QObject *parent = nullptr);

public slots:
    /**
     * @brief 设置语音唤醒功能的启用/禁用状态
     * @param enabled true = 启用唤醒监听（默认），false = 暂停监听
     *
     * 行为细节：
     * - 设为 true 时：启动 m_pollTimer 定时器，开始轮询检测，
     *   并发出发送 listeningStarted() 信号通知 UI 更新状态
     * - 设为 false 时：停止 m_pollTimer 定时器，释放相关资源，
     *   并发出发送 listeningStopped() 信号
     *
     * 使用场景：
     * - 用户点击麦克风按钮切换唤醒状态
     * - 宠物进入休眠模式时自动禁用
     * - 宠物正在说话时暂时禁用（避免自触发）
     */
    void setEnabled(bool enabled);

signals:
    /**
     * @brief 语音监听已启动信号
     *
     * 在 setEnabled(true) 成功启动定时器后发射。
     * UI 层可连接此信号更新麦克风图标为"监听中"状态（如绿色脉冲动画）。
     */
    void listeningStarted();

    /**
     * @brief 语音监听已停止信号
     *
     * 在 setEnabled(false) 停止定时器后发射。
     * UI 层可连接此信号恢复麦克风图标为"未激活"状态。
     */
    void listeningStopped();

    /**
     * @brief 检测到语音/键盘命令信号
     * @param query 识别出的用户查询文本（已去除前后空白）
     *
     * 发射时机：
     * - 当前实现：用户按下 F2 热键后，通过输入对话框获取文本
     * - 未来 STT 实现：语音识别引擎返回最终识别结果时
     *
     * 接收者：DataCenter 连接此信号，将 query 转发给 NetClient 发送到后端。
     */
    void voiceCommandDetected(const QString &query);

    /**
     * @brief 语音服务发生错误信号
     * @param msg 人类可读的错误描述信息
     *
     * 发射时机：
     * - 音频设备无法访问（如麦克风被其他应用占用）
     * - STT 引擎初始化失败
     * - 识别过程异常超时
     *
     * UI 层可连接此信号以 Toast 或气泡形式提示用户。
     */
    void errorOccurred(const QString &msg);

private:
    QTimer m_pollTimer;
    ///< 轮询检测定时器
    ///< 当前作为占位实现：按固定间隔检查是否有待处理的语音命令
    ///< 后续 STT 集成后，此定时器可能替换为音频缓冲区就绪回调

    bool m_enabled = true;
    ///< 语音唤醒总开关
    ///< true = 唤醒功能启用（默认），定时器运行中
    ///< false = 唤醒功能禁用，定时器停止，所有检测暂停
};
