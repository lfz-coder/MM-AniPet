/**
 * @file    MainWindow.h
 * @brief   AniPet 桌面宠物主窗口控制器
 * @details
 * 管理桌面宠物的生命周期，包括：
 * - 无边框、置顶窗口的创建与定位
 * - 后端 Python 进程的启动与停止
 * - 各子系统（对话、设置、语音、Agent）之间的信号协调
 * - 系统托盘图标与右键菜单
 * @author lfz-coder
 * @date   2026
 */

#pragma once

#include <QWidget>
#include <QProcess>
#include <QSystemTrayIcon>
#include <QTimer>
#include "PetWidget.h"
#include "ChatWindow.h"
#include "SettingsDialog.h"
#include "BackendClient.h"
#include "SpeechPlayer.h"
#include "PetStatus.h"
#include "VoiceManager.h"
#include "AgentPanel.h"

/**
 * @class MainWindow
 * @brief 应用程序主窗口
 *
 * 作为整个桌面宠物的核心控制器，负责：
 * - 创建无边框、透明背景的宠物窗口
 * - 管理后端 Python 服务的生命周期
 * - 连接各模块信号（对话、设置、语音、Agent 状态机）
 * - 处理系统托盘交互
 */
class MainWindow : public QWidget
{
    Q_OBJECT

public:
    explicit MainWindow(QWidget *parent = nullptr);
    ~MainWindow();

protected:
    void closeEvent(QCloseEvent *event) override;

private slots:
    void onHealthOk();
    void onHealthFailed();
    void onGreeting(const QString &greeting);
    void onBroadcast(const QString &phrase);
    void onChatToken(const QString &token);
    void onChatDone(const QString &fullText);
    void onChatError(const QString &error);
    void onConfigReceived(const QJsonObject &config);

private slots:
    void onHungryAlert();
    void onBoredomAlert();
    void chaseMouse();

private:
    void startBackend();
    void stopBackend();
    void setupTray();
    void setupConnections();
    void pollHealth();
    void requestBroadcast();

    // —— 子组件 ————————————————————————————————————————————
    PetWidget m_pet;                ///< 桌面宠物控件（Spine 动画渲染）
    ChatWindow m_chat;              ///< 对话窗口
    SettingsDialog m_settings;      ///< 设置对话框
    QSystemTrayIcon m_tray;         ///< 系统托盘图标
    QProcess m_backend;             ///< 后端 Python 进程
    QTimer m_healthTimer;           ///< 健康检查定时器
    QTimer m_broadcastTimer;        ///< 广播请求定时器
    SpeechPlayer m_speech;          ///< 语音播放器（WAV + TTS）
    PetStatus m_petStatus;          ///< 宠物状态机（饥饿/无聊/情绪）
    VoiceManager m_voiceManager;    ///< 语音唤醒管理器
    AgentPanel m_agentPanel;        ///< Agent 任务面板
    QTimer m_mouseChaseTimer;       ///< 鼠标追逐定时器

    // —— 状态 ——————————————————————————————————————————————
    int m_healthRetries = 0;        ///< 健康检查重试次数
    bool m_sleeping = false;        ///< 是否处于休眠状态
    QString m_petName = QStringLiteral("小咪");  ///< 宠物名称
    QString m_spinePath;            ///< Spine 资源路径
};
