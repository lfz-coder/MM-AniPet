/**
 * @file    MainWindow.h
 * @brief   AniPet 桌面宠物主窗口 —— MVC 架构中的组装层
 * @details
 * MainWindow 不再是"上帝对象"，只负责：
 * 1. 组装 UI 组件（PetWidget + ControlPanel）
 * 2. 连接 View 信号 ↔ DataCenter（Model）信号
 * 3. 托盘图标管理
 * 4. 窗口淡入淡出动画
 *
 * 所有业务逻辑（网络、状态、会话）统一走 DataCenter。
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\mainwidget.h
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QWidget>
#include <QSystemTrayIcon>
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>

#include "pet/PetWidget.h"
#include "ui/ControlPanel.h"
#include "audio/SpeechPlayer.h"
#include "audio/VoiceManager.h"

class MainWindow : public QWidget
{
    Q_OBJECT

public:
    explicit MainWindow(QWidget *parent = nullptr);
    ~MainWindow();

protected:
    void closeEvent(QCloseEvent *event) override;

private:
    void showPanel(int tab);
    void setupTray();
    void setupConnections();
    void initDataCenter();
    void loadSpineFromConfig();

    void fadeInWindow();
    void fadeOutAndClose();

    // ── UI 组件（MainWindow 直接持有）────────────────────
    PetWidget m_pet;
    ControlPanel m_panel;
    QSystemTrayIcon m_tray;
    SpeechPlayer m_speech;
    VoiceManager m_voiceManager;

    // ── 动画 ─────────────────────────────────────────────
    QGraphicsOpacityEffect *m_windowOpacity = nullptr;
    QPropertyAnimation *m_fadeAnim = nullptr;

    // ── 缓存（配置相关）─────────────────────────────────
    QString m_petName = QStringLiteral("小咪");
    QString m_spinePath;
};
