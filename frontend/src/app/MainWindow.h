#pragma once

#include <QWidget>
#include <QSystemTrayIcon>
#include <QTimer>
#include <QNetworkAccessManager>
#include "pet/PetWidget.h"
#include "ui/ControlPanel.h"
#include "network/BackendClient.h"
#include "audio/SpeechPlayer.h"
#include "state/PetStatus.h"
#include "audio/VoiceManager.h"
#include "state/ConversationManager.h"
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>

class MainWindow : public QWidget
{
    Q_OBJECT

public:
    explicit MainWindow(QWidget *parent = nullptr);
    ~MainWindow();

protected:
    void closeEvent(QCloseEvent *event) override;

private slots:
    void onChatToken(const QString &token);
    void onChatDone(const QString &fullText);
    void onChatError(const QString &error);
    void checkConnection();

private:
    void showPanel(int tab);
    void setupTray();
    void setupConnections();
    void loadLocalConfig();
    void updateConnectionStatus(bool connected);

    // 会话管理
    void onNewConversation();
    void onSwitchConversation(int index);
    void refreshConversationList();

    PetWidget m_pet;
    ControlPanel m_panel;
    QSystemTrayIcon m_tray;
    SpeechPlayer m_speech;
    PetStatus m_petStatus;
    VoiceManager m_voiceManager;

    QNetworkAccessManager m_healthHttp;   ///< 健康检查 HTTP
    QTimer m_healthTimer;                 ///< 定时健康检查
    bool m_connected = false;

    QString m_petName = QStringLiteral("小咪");
    QString m_spinePath;

    QGraphicsOpacityEffect *m_windowOpacity = nullptr;  ///< 窗口淡入淡出效果
    QPropertyAnimation *m_fadeAnim = nullptr;            ///< 窗口透明度动画
    void fadeInWindow();                                 ///< 窗口淡入
    void fadeOutAndClose();                              ///< 窗口淡出后关闭
};
