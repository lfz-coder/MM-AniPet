/**
 * @file    MainWindow.cpp — AniPet 桌面宠物主窗口
 */

#include "MainWindow.h"

#include <QApplication>
#include <QCloseEvent>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QMenu>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QScreen>
#include <QStyle>
#include <QVBoxLayout>

#include "ThemeConstants.h"

MainWindow::MainWindow(QWidget *parent) : QWidget(parent)
{
    setWindowFlags(Qt::FramelessWindowHint | Qt::Tool | Qt::WindowStaysOnTopHint);
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_NoSystemBackground);

    auto *l = new QVBoxLayout(this);
    l->setContentsMargins(0, 0, 0, 0);
    l->addWidget(&m_pet);

    // 窗口淡入效果
    m_windowOpacity = new QGraphicsOpacityEffect(this);
    m_windowOpacity->setOpacity(0.0);
    setGraphicsEffect(m_windowOpacity);

    m_fadeAnim = new QPropertyAnimation(m_windowOpacity, "opacity", this);
    m_fadeAnim->setDuration(Theme::kAnimFadeIn);
    m_fadeAnim->setEasingCurve(QEasingCurve::OutCubic);
    m_fadeAnim->setStartValue(0.0);
    m_fadeAnim->setEndValue(1.0);

    QScreen *s = QApplication::primaryScreen();
    if (s) { move(s->availableGeometry().right()-250, s->availableGeometry().bottom()-400);
             m_pet.m_dragHandler.setBoundary(s->availableGeometry()); }

    setupConnections();
    setupTray();

    // 首次淡入
    QTimer::singleShot(100, this, [this]() {
        if (m_fadeAnim) m_fadeAnim->start();
    });

    m_panel.settings()->setAnimations(m_pet.getAnimationNames());

    // —— 启动预加载：先展示唤醒动画，延时连接后端 ——
    m_pet.showBubble(QStringLiteral("正在苏醒喵..."), 2500);
    QTimer::singleShot(800, this, [this]() {
        startBackend();
    });
}

MainWindow::~MainWindow() { stopBackend(); }

// ── 单窗口切换 ——————————————————————————————————————————————————
void MainWindow::showPanel(int tab)
{
    // 计算面板显示位置（宠物窗口右边 + 10px 间距）
    QPoint p = mapToGlobal(QPoint(width() + 10, 0));

    // 边界检测：确保面板不出屏幕
    QScreen *screen = QApplication::screenAt(pos());
    if (!screen) screen = QApplication::primaryScreen();
    if (screen) {
        QRect avail = screen->availableGeometry();
        int panelW = m_panel.width();
        int panelH = m_panel.height();

        // 右侧出屏 → 尝试左边放
        if (p.x() + panelW > avail.right()) {
            int leftX = pos().x() - panelW - 10;
            if (leftX >= avail.left())
                p.setX(leftX);
            else
                p.setX(avail.right() - panelW);
        }

        // 底部出屏 → 上移
        if (p.y() + panelH > avail.bottom())
            p.setY(avail.bottom() - panelH);
        // 顶部出屏 → 下移
        if (p.y() < avail.top())
            p.setY(avail.top());
    }

    m_panel.move(p);
    m_panel.showTab(tab);
    m_panel.show();
}

// ── setupConnections ———————————————————————————————————————————
void MainWindow::setupConnections()
{
    BackendClient *be = BackendClient::instance();
    ChatWindow *chat = m_panel.chat();
    SettingsDialog *cfg = m_panel.settings();
    KnowledgeWindow *kb = m_panel.knowledge();

    connect(&m_pet, &PetWidget::openChatRequested, this, [this]() { showPanel(0); });
    connect(&m_pet, &PetWidget::openSettingsRequested, this, [this]() { showPanel(1); });
    connect(&m_pet, &PetWidget::openKnowledgeRequested, this, [this]() { showPanel(2); });

    connect(&m_pet, &PetWidget::sleepRequested, this, [this, be]() {
        m_sleeping = !m_sleeping;
        if (m_sleeping) { m_pet.showBubble(QStringLiteral("晚安喵~"), 3000); m_speech.play(QStringLiteral("sleep")); m_broadcastTimer.stop(); }
        else { m_pet.showBubble(QStringLiteral("我醒啦喵~"), 3000); if (be->isConnected()) m_broadcastTimer.start(); }
    });
    connect(&m_pet, &PetWidget::exitRequested, this, &QWidget::close);

    // Chat → Backend
    connect(chat, &ChatWindow::messageSent, be, &BackendClient::sendChatMessage);
    connect(cfg, &SettingsDialog::settingsChanged, be, &BackendClient::updateConfig);

    // Settings spine 选择
    connect(cfg, &SettingsDialog::spineFileSelected, this,
            [this](const QString &a, const QString &j, const QString &p) {
        if (m_pet.loadSpineCharacter(a, j, p)) {
            m_spinePath = QFileInfo(a).absolutePath();
            m_panel.settings()->setAnimations(m_pet.getAnimationNames());
            m_pet.showBubble(QStringLiteral("加载成功喵~"), 2000);
        } else m_pet.showBubble(QStringLiteral("加载失败喵…"), 2000);
    });

    // 设置变更
    connect(cfg, &SettingsDialog::settingsChanged, this, [this, cfg](const QJsonObject &c) {
        if (c.contains(QStringLiteral("pet"))) {
            QString nm = c[QStringLiteral("pet")].toObject().value(QStringLiteral("name")).toString();
            if (!nm.isEmpty() && nm != m_petName) { m_petName = nm; m_panel.chat()->setPetName(nm); }
        }
        if (c.contains(QStringLiteral("spine"))) {
            QJsonObject s = c[QStringLiteral("spine")].toObject();
            QString sp = s.value(QStringLiteral("path")).toString();
            if (!sp.isEmpty() && sp != m_spinePath) {
                m_spinePath = sp;
                QString sc = cfg->spineCharacter().isEmpty() ? QStringLiteral("hongyan001_a") : cfg->spineCharacter();
                if (m_pet.loadSpineCharacter(sp+"/"+sc+".atlas", sp+"/"+sc+".json", sp+"/"+sc+".png"))
                    cfg->setAnimations(m_pet.getAnimationNames());
            }
        }
        if (c.contains(QStringLiteral("pet_moods"))) {
            QJsonObject ms = c[QStringLiteral("pet_moods")].toObject();
            static const SpineRenderer::PetState all[] = {
                SpineRenderer::Idle,SpineRenderer::Walk,SpineRenderer::Sleep,
                SpineRenderer::Happy,SpineRenderer::Sad,SpineRenderer::Hungry,
                SpineRenderer::Bored,SpineRenderer::Excited,SpineRenderer::Shy,SpineRenderer::Surprised,
            };
            for (auto m : all) {
                QString k;
                switch(m) {
                case SpineRenderer::Idle:k=QStringLiteral("idle");break;
                case SpineRenderer::Walk:k=QStringLiteral("walk");break;
                case SpineRenderer::Sleep:k=QStringLiteral("sleep");break;
                case SpineRenderer::Happy:k=QStringLiteral("happy");break;
                case SpineRenderer::Sad:k=QStringLiteral("sad");break;
                case SpineRenderer::Hungry:k=QStringLiteral("hungry");break;
                case SpineRenderer::Bored:k=QStringLiteral("bored");break;
                case SpineRenderer::Excited:k=QStringLiteral("excited");break;
                case SpineRenderer::Shy:k=QStringLiteral("shy");break;
                case SpineRenderer::Surprised:k=QStringLiteral("surprised");break;
                }
                if (ms.contains(k)) m_pet.setMoodAnimation(m, ms[k].toString());
            }
        }
    });

    // Backend WebSocket
    connect(be, &BackendClient::connected, this, [this]() { m_healthRetries=0; m_healthTimer.stop(); });
    connect(be, &BackendClient::healthOk, this, &MainWindow::onHealthOk);
    connect(be, &BackendClient::healthFailed, this, &MainWindow::onHealthFailed);
    connect(be, &BackendClient::greetingReceived, this, &MainWindow::onGreeting);
    connect(be, &BackendClient::broadcastReceived, this, &MainWindow::onBroadcast);
    connect(be, &BackendClient::statusReceived, this, &MainWindow::onBroadcast);
    connect(be, &BackendClient::chatTokenReceived, this, &MainWindow::onChatToken);
    connect(be, &BackendClient::chatDone, this, &MainWindow::onChatDone);
    connect(be, &BackendClient::chatDone, &m_speech, &SpeechPlayer::say);
    connect(be, &BackendClient::chatError, this, &MainWindow::onChatError);
    connect(be, &BackendClient::configReceived, this, &MainWindow::onConfigReceived);

    // PetStatus
    connect(&m_petStatus, &PetStatus::hungryAlert, this, &MainWindow::onHungryAlert);
    connect(&m_petStatus, &PetStatus::moodChanged, &m_pet, &PetWidget::applyMood);

    // Voice
    connect(&m_pet, &PetWidget::voiceToggled, &m_voiceManager, &VoiceManager::setEnabled);
    connect(&m_pet, &PetWidget::speechToggled, &m_speech, &SpeechPlayer::setEnabled);
    connect(&m_voiceManager, &VoiceManager::listeningStarted, this, [this]() { m_pet.setListening(true); });
    connect(&m_voiceManager, &VoiceManager::listeningStopped, this, [this]() { m_pet.setListening(false); });
    connect(&m_voiceManager, &VoiceManager::voiceCommandDetected, this, [this,be](const QString &q) {
        m_pet.showBubble(QStringLiteral("听到了: %1").arg(q), 2000);
        be->sendChatMessage(q);
    });

    // Knowledge → chat commands
    connect(kb, &KnowledgeWindow::chatCommandRequested, this, [be](const QString &cmd) { be->sendChatMessage(cmd); });

    // Agent 审批
    connect(chat, &ChatWindow::approvalApproved, this, [](const QString &id) {
        auto *n = new QNetworkAccessManager;
        auto *r = n->post(QNetworkRequest(QUrl(QStringLiteral("http://127.0.0.1:51910/api/agent/approve/")+id)), QByteArray());
        QObject::connect(r, &QNetworkReply::finished, n, &QObject::deleteLater);
    });
    connect(chat, &ChatWindow::approvalRejected, this, [](const QString &id) {
        auto *n = new QNetworkAccessManager;
        auto *r = n->post(QNetworkRequest(QUrl(QStringLiteral("http://127.0.0.1:51910/api/agent/reject/")+id)), QByteArray());
        QObject::connect(r, &QNetworkReply::finished, n, &QObject::deleteLater);
    });

    // Agent events → chat
    connect(be, &BackendClient::agentEvent, this, [this](const QString &t, const QJsonObject &d) {
        auto *c = m_panel.chat();
        if (t==QStringLiteral("agent_think")) c->appendProgress(QStringLiteral("🧠"),QStringLiteral("思考中..."),"#aaa");
        else if (t==QStringLiteral("agent_executing")) c->appendProgress(QStringLiteral("🔧"),QStringLiteral("执行: %1").arg(d["tool"].toString()),"#ffc107");
        else if (t==QStringLiteral("agent_executed")) c->appendProgress(QStringLiteral("✅"),QStringLiteral("完成: %1").arg(d["result"].toString().left(100)),"#28a745");
        else if (t==QStringLiteral("agent_confirm_required")) c->showApproval(d["approval_id"].toString(),d["tool"].toString(),QJsonDocument(d["params"].toObject()).toJson(QJsonDocument::Compact));
        else if (t==QStringLiteral("agent_done")) { c->appendProgress(QStringLiteral("✨"),QStringLiteral("任务完成: %1").arg(d["result"].toString().left(200)),"#e91e63"); m_speech.say(d["result"].toString().left(300)); }
        else if (t==QStringLiteral("agent_error")) c->appendProgress(QStringLiteral("❌"),d["error"].toString(),"#dc3545");
        else if (t==QStringLiteral("agent_blocked")) c->appendProgress(QStringLiteral("🚫"),QStringLiteral("阻止: %1").arg(d["tool"].toString()),"#ff6b6b");
    });

    // 抚摸
    connect(&m_pet, &PetWidget::petted, &m_petStatus, &PetStatus::pet);
    connect(&m_pet, &PetWidget::petted, this, [this]() { m_speech.play(QStringLiteral("petted")); });

    m_healthTimer.setInterval(500);
    connect(&m_healthTimer, &QTimer::timeout, this, &MainWindow::pollHealth);
    m_broadcastTimer.setInterval(30000);
    connect(&m_broadcastTimer, &QTimer::timeout, this, &MainWindow::requestBroadcast);
}

// ── setupTray ———————————————————————————————————————————————————
void MainWindow::setupTray()
{
    m_tray.setIcon(QApplication::style()->standardIcon(QStyle::SP_ComputerIcon));
    m_tray.setToolTip(QStringLiteral("小咪"));
    auto *m = new QMenu(this);
    m->addAction(QStringLiteral("显示/隐藏"), this, [this]() { setVisible(!isVisible()); });
    m->addAction(QStringLiteral("控制面板"), this, [this]() { showPanel(0); });
    m->addSeparator();
    m->addAction(QStringLiteral("退出"), this, &QWidget::close);
    m_tray.setContextMenu(m);
    connect(&m_tray, &QSystemTrayIcon::activated, this, [this](QSystemTrayIcon::ActivationReason r) {
        if (r==QSystemTrayIcon::Trigger) setVisible(!isVisible());
    });
    m_tray.show();
}

// ── Backend —————————————————————————————————————————————————————
void MainWindow::startBackend()
{
    QString ad = QCoreApplication::applicationDirPath();
    // 优先查找 backend/server.py（新架构），回退到 agent/main.py（旧架构）
    QString bd = QDir::cleanPath(QDir(ad).filePath(QStringLiteral("../../backend/")));
    QString mp = bd+"/server.py";
    if (!QFile::exists(mp)) {
        bd = QDir::cleanPath(QDir(ad).filePath(QStringLiteral("../../agent/")));
        mp = bd+"/main.py";
    }

    BackendClient::instance()->setBaseUrl(QStringLiteral("http://127.0.0.1:51910"));
    m_voiceManager.setBaseUrl(QStringLiteral("http://127.0.0.1:51910"));
    m_panel.knowledge()->setBaseUrl(QStringLiteral("http://127.0.0.1:51910"));

    if (QFile::exists(mp)) {
        m_backend.setProgram(QStringLiteral("python"));
        m_backend.setArguments({QFileInfo(mp).fileName()});  // server.py 或 main.py
        m_backend.setWorkingDirectory(bd);
        m_backend.start();
    }
    m_healthRetries = 0; m_healthTimer.start();
}

void MainWindow::stopBackend() {
    BackendClient::instance()->disconnectFromServer();
    if (m_backend.state()!=QProcess::NotRunning) { m_backend.waitForFinished(3000); if (m_backend.state()!=QProcess::NotRunning) { m_backend.terminate(); m_backend.waitForFinished(2000); if (m_backend.state()!=QProcess::NotRunning) m_backend.kill(); } }
}

void MainWindow::pollHealth() {
    // FIX: check before increment to avoid first-tick miscount
    if (m_healthRetries > 20) {
        m_healthTimer.stop();
        m_pet.showBubble(QStringLiteral("后端未连接…离线模式"), 5000);
        return;
    }
    m_healthRetries++;
    BackendClient::instance()->checkHealth();
}
void MainWindow::onHealthOk() { m_healthTimer.stop(); BackendClient::instance()->connectToServer(); BackendClient::instance()->fetchConfig(); }
void MainWindow::onHealthFailed() {}
void MainWindow::onGreeting(const QString &g) { m_pet.showBubble(g,4000); m_broadcastTimer.start(); requestBroadcast(); }
void MainWindow::onBroadcast(const QString &p) { if (!m_sleeping) { m_pet.showBubble(p,5000); BackendClient::instance()->markStatusDone(p); } }
void MainWindow::requestBroadcast() { BackendClient::instance()->fetchNextStatus(); }
void MainWindow::onChatToken(const QString &t) { m_panel.chat()->appendMessage(m_petName,t,true); }
void MainWindow::onChatDone(const QString &) { m_panel.chat()->finishStreaming(); }
void MainWindow::onChatError(const QString &e) { m_panel.chat()->appendMessage(m_petName,e); }

void MainWindow::onConfigReceived(const QJsonObject &c)
{
    QString pn = c.value(QStringLiteral("pet_name")).toString();
    if (!pn.isEmpty()) { m_petName=pn; m_panel.chat()->setPetName(pn); }
    auto *cfg = m_panel.settings();
    cfg->setPetName(pn);
    cfg->setIntervalRange(c.value(QStringLiteral("interval_min")).toInt(300), c.value(QStringLiteral("interval_max")).toInt(900));
    cfg->setProvider(c.value(QStringLiteral("ai_provider")).toString(QStringLiteral("anthropic")));
    cfg->setApiBase(c.value(QStringLiteral("ai_api_base")).toString());
    cfg->setSpinePath(c.value(QStringLiteral("spine_path")).toString());
    cfg->setSpineCharacter(c.value(QStringLiteral("spine_character")).toString());
    m_spinePath = c.value(QStringLiteral("spine_path")).toString();
    QString sc = c.value(QStringLiteral("spine_character")).toString();
    if (!m_spinePath.isEmpty() && !sc.isEmpty()) { m_pet.loadSpineCharacter(m_spinePath+"/"+sc+".atlas",m_spinePath+"/"+sc+".json",m_spinePath+"/"+sc+".png"); cfg->setAnimations(m_pet.getAnimationNames()); }
    QJsonObject ms = c.value(QStringLiteral("pet_moods")).toObject();
    if (!ms.isEmpty()) {
        QMap<SpineRenderer::PetState,QString> mm;
        auto lm = [&](const QString &k, SpineRenderer::PetState s) { if (ms.contains(k)) mm[s]=ms[k].toString(); };
        lm(QStringLiteral("idle"),SpineRenderer::Idle); lm(QStringLiteral("walk"),SpineRenderer::Walk);
        lm(QStringLiteral("sleep"),SpineRenderer::Sleep); lm(QStringLiteral("happy"),SpineRenderer::Happy);
        lm(QStringLiteral("sad"),SpineRenderer::Sad); lm(QStringLiteral("hungry"),SpineRenderer::Hungry);
        lm(QStringLiteral("bored"),SpineRenderer::Bored); lm(QStringLiteral("excited"),SpineRenderer::Excited);
        lm(QStringLiteral("shy"),SpineRenderer::Shy); lm(QStringLiteral("surprised"),SpineRenderer::Surprised);
        for (auto it=mm.cbegin(); it!=mm.cend(); ++it) m_pet.setMoodAnimation(it.key(),it.value());
        cfg->setMoodAnimations(mm);
    }
}

void MainWindow::onHungryAlert() { if (!m_sleeping) { m_pet.showBubble(QStringLiteral("我饿了喵~"),5000); m_speech.play(QStringLiteral("hungry")); } }
void MainWindow::closeEvent(QCloseEvent *e)
{
    e->ignore();  // 先忽略关闭事件
    fadeOutAndClose();
}

void MainWindow::fadeInWindow()
{
    if (!m_fadeAnim) return;
    m_fadeAnim->stop();
    m_fadeAnim->setStartValue(m_windowOpacity->opacity());
    m_fadeAnim->setEndValue(1.0);
    m_fadeAnim->setDuration(Theme::kAnimFadeIn);
    m_fadeAnim->setEasingCurve(QEasingCurve::OutCubic);
    m_fadeAnim->start();
}

void MainWindow::fadeOutAndClose()
{
    if (!m_fadeAnim) {
        closeEvent(nullptr);
        return;
    }
    m_fadeAnim->stop();
    m_fadeAnim->setStartValue(m_windowOpacity->opacity());
    m_fadeAnim->setEndValue(0.0);
    m_fadeAnim->setDuration(Theme::kAnimFadeOut);
    m_fadeAnim->setEasingCurve(QEasingCurve::InCubic);
    // 动画结束后真正关闭
    connect(m_fadeAnim, &QPropertyAnimation::finished, this, [this]() {
        stopBackend();
        m_tray.hide();
        QApplication::quit();
    });
    m_fadeAnim->start();
}
