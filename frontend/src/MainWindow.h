#pragma once

#include <QWidget>
#include <QProcess>
#include <QSystemTrayIcon>
#include <QTimer>
#include "PetWidget.h"
#include "ControlPanel.h"
#include "BackendClient.h"
#include "SpeechPlayer.h"
#include "PetStatus.h"
#include "VoiceManager.h"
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
    void onHealthOk();
    void onHealthFailed();
    void onGreeting(const QString &greeting);
    void onBroadcast(const QString &phrase);
    void onChatToken(const QString &token);
    void onChatDone(const QString &fullText);
    void onChatError(const QString &error);
    void onConfigReceived(const QJsonObject &config);
    void onHungryAlert();

private:
    void showPanel(int tab);
    void startBackend();
    void stopBackend();
    void setupTray();
    void setupConnections();
    void pollHealth();
    void requestBroadcast();

    PetWidget m_pet;
    ControlPanel m_panel;
    QSystemTrayIcon m_tray;
    QProcess m_backend;
    QTimer m_healthTimer;
    QTimer m_broadcastTimer;
    SpeechPlayer m_speech;
    PetStatus m_petStatus;
    VoiceManager m_voiceManager;

    int m_healthRetries = 0;
    bool m_sleeping = false;
    QString m_petName = QStringLiteral("小咪");
    QString m_spinePath;

    QGraphicsOpacityEffect *m_windowOpacity = nullptr;  ///< 窗口淡入淡出效果
    QPropertyAnimation *m_fadeAnim = nullptr;            ///< 窗口透明度动画
    void fadeInWindow();                                 ///< 窗口淡入
    void fadeOutAndClose();                              ///< 窗口淡出后关闭
};
