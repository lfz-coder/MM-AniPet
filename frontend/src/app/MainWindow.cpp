/**
 * @file    MainWindow.cpp — AniPet 桌面宠物主窗口
 * @details
 * 前端独立运行，通过 BackendClient 连接 LangGraph API（langgraph dev 启动）。
 * 不再管理后端进程 — 用户手动运行 `cd agent && langgraph dev`。
 */

#include "MainWindow.h"

#include <QApplication>
#include <QCloseEvent>
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMenu>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QScreen>
#include <QStyle>
#include <QVBoxLayout>

#include "util/ThemeConstants.h"
#include "state/ConversationManager.h"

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

    // —— 配置 BackendClient 连接 LangGraph API ——
    BackendClient *be = BackendClient::instance();
    be->setBaseUrl(QStringLiteral("http://127.0.0.1:2024"));

    setupConnections();
    setupTray();

    // —— 后端连接检测（启动后 1 秒首次检查，之后每 15 秒）——
    QTimer::singleShot(1000, this, &MainWindow::checkConnection);
    m_healthTimer.setInterval(15000);
    connect(&m_healthTimer, &QTimer::timeout, this, &MainWindow::checkConnection);

    // 首次淡入
    QTimer::singleShot(100, this, [this]() {
        if (m_fadeAnim) m_fadeAnim->start();
    });

    // —— 加载会话管理器 ——
    auto *cm = ConversationManager::instance();
    cm->load(QCoreApplication::applicationDirPath() + QStringLiteral("/conversations.json"));

    // —— 加载本地配置（Spine 角色等）——
    loadLocalConfig();
    m_panel.settings()->setAnimations(m_pet.getAnimationNames());

    // 启动提示
    m_pet.showBubble(QStringLiteral("正在检查后端连接..."), 3000);
}

MainWindow::~MainWindow()
{
    // 无需停止进程 — langgraph dev 由用户独立管理
}

// ── 加载本地配置 —————————————————————————————————————————————
void MainWindow::loadLocalConfig()
{
    // 查找 config.json：可执行文件目录 > 上级 frontend/ 目录
    QString configPath = QCoreApplication::applicationDirPath() + QStringLiteral("/config.json");
    if (!QFile::exists(configPath)) {
        // 开发模式：从源码目录加载
        configPath = QDir::cleanPath(QCoreApplication::applicationDirPath()
                        + QStringLiteral("/../../frontend/config.json"));
    }
    if (!QFile::exists(configPath)) return;

    QFile f(configPath);
    if (!f.open(QIODevice::ReadOnly)) return;

    QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    f.close();
    if (!doc.isObject()) return;

    QJsonObject c = doc.object();

    // 宠物名称
    QString pn = c.value(QStringLiteral("pet_name")).toString();
    if (!pn.isEmpty()) {
        m_petName = pn;
        m_panel.chat()->setPetName(pn);
        m_panel.settings()->setPetName(pn);
    }

    // Spine 角色
    m_spinePath = c.value(QStringLiteral("spine_path")).toString();
    QString sc = c.value(QStringLiteral("spine_character")).toString();
    if (!m_spinePath.isEmpty() && !sc.isEmpty()) {
        if (m_pet.loadSpineCharacter(
                m_spinePath + "/" + sc + ".atlas",
                m_spinePath + "/" + sc + ".json",
                m_spinePath + "/" + sc + ".png")) {
            m_panel.settings()->setAnimations(m_pet.getAnimationNames());
        }
    }
    m_panel.settings()->setSpinePath(m_spinePath);
    m_panel.settings()->setSpineCharacter(sc);

    // 广播间隔
    m_panel.settings()->setIntervalRange(
        c.value(QStringLiteral("interval_min")).toInt(300),
        c.value(QStringLiteral("interval_max")).toInt(900));

    // 情绪映射
    QJsonObject ms = c.value(QStringLiteral("pet_moods")).toObject();
    if (!ms.isEmpty()) {
        auto cfg = m_panel.settings();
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
}

// ── 连接检测 ——————————————————————————————————————————————————
void MainWindow::checkConnection()
{
    QNetworkRequest req(QUrl(QStringLiteral("http://127.0.0.1:2024/ok")));
    QNetworkReply *reply = m_healthHttp.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        bool ok = (reply->error() == QNetworkReply::NoError);
        if (ok && !m_connected) {
            updateConnectionStatus(true);
            m_healthTimer.start();
        } else if (!ok && m_connected) {
            updateConnectionStatus(false);
        } else if (!ok) {
            m_pet.showBubble(QStringLiteral("后端未连接喵...\n请运行 langgraph dev"), 4000);
        }
    });
}

void MainWindow::updateConnectionStatus(bool connected)
{
    m_connected = connected;
    if (connected) {
        m_pet.showBubble(QStringLiteral("已连接到后端 ✅\n可以开始聊天啦~"), 3000);
    }
}

// ── 单窗口切换 ——————————————————————————————————————————————————
void MainWindow::showPanel(int tab)
{
    QPoint p = mapToGlobal(QPoint(width() + 10, 0));

    QScreen *screen = QApplication::screenAt(pos());
    if (!screen) screen = QApplication::primaryScreen();
    if (screen) {
        QRect avail = screen->availableGeometry();
        int panelW = m_panel.width();
        int panelH = m_panel.height();

        if (p.x() + panelW > avail.right()) {
            int leftX = pos().x() - panelW - 10;
            if (leftX >= avail.left())
                p.setX(leftX);
            else
                p.setX(avail.right() - panelW);
        }

        if (p.y() + panelH > avail.bottom())
            p.setY(avail.bottom() - panelH);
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

    // PetWidget → 打开面板
    connect(&m_pet, &PetWidget::openChatRequested, this, [this]() { showPanel(0); });
    connect(&m_pet, &PetWidget::openSettingsRequested, this, [this]() { showPanel(1); });
    connect(&m_pet, &PetWidget::openKnowledgeRequested, this, [this]() { showPanel(2); });

    // 休眠/唤醒
    connect(&m_pet, &PetWidget::sleepRequested, this, [this, be]() {
        static bool sleeping = false;
        sleeping = !sleeping;
        if (sleeping) {
            m_pet.showBubble(QStringLiteral("晚安喵~"), 3000);
            m_speech.play(QStringLiteral("sleep"));
        } else {
            m_pet.showBubble(QStringLiteral("我醒啦喵~"), 3000);
        }
    });
    connect(&m_pet, &PetWidget::exitRequested, this, &QWidget::close);

    // Chat → Backend（思考状态提示 + 会话记录）
    auto *cm = ConversationManager::instance();
    connect(chat, &ChatWindow::messageSent, this, [this, chat, be, cm](const QString &msg) {
        if (!m_connected) {
            chat->appendMessage(m_petName, QStringLiteral("后端未连接，请先在 agent 目录运行 langgraph dev"));
            return;
        }
        chat->appendThinking(QStringLiteral("💭"), QStringLiteral("正在思考..."), Theme::kAccent);
        // 记录消息到会话管理器
        cm->recordMessage(msg, true);
        refreshConversationList();
        be->sendChatMessage(msg);
    });

    // 会话管理信号
    connect(chat, &ChatWindow::newConversationRequested, this, &MainWindow::onNewConversation);
    connect(chat, &ChatWindow::switchConversationRequested, this, &MainWindow::onSwitchConversation);

    // Agent 审批 → 恢复 LangGraph 中断
    connect(chat, &ChatWindow::approvalApproved, this, [be](const QString &) {
        be->resumeRun(true);
    });
    connect(chat, &ChatWindow::approvalRejected, this, [be](const QString &) {
        be->resumeRun(false);
    });

    // Settings spine 选择
    connect(cfg, &SettingsDialog::spineFileSelected, this,
            [this](const QString &a, const QString &j, const QString &p) {
        if (m_pet.loadSpineCharacter(a, j, p)) {
            m_spinePath = QFileInfo(a).absolutePath();
            m_panel.settings()->setAnimations(m_pet.getAnimationNames());
            m_pet.showBubble(QStringLiteral("加载成功喵~"), 2000);
        } else m_pet.showBubble(QStringLiteral("加载失败喵…"), 2000);
    });

    // Settings → 本地应用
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

    // Backend SSE 流式事件
    connect(be, &BackendClient::chatTokenReceived, this, &MainWindow::onChatToken);
    connect(be, &BackendClient::chatDone, this, &MainWindow::onChatDone);
    connect(be, &BackendClient::chatDone, &m_speech, &SpeechPlayer::say);
    connect(be, &BackendClient::chatError, this, &MainWindow::onChatError);

    // PetStatus（纯前端状态机）
    connect(&m_petStatus, &PetStatus::hungryAlert, this, [this]() {
        m_pet.showBubble(QStringLiteral("我饿了喵~"), 5000);
        m_speech.play(QStringLiteral("hungry"));
    });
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

    // Agent 事件 → 琥珀色思考面板
    connect(be, &BackendClient::agentEvent, this, [this](const QString &t, const QJsonObject &d) {
        auto *c = m_panel.chat();
        if (t==QStringLiteral("agent_think")) c->appendThinking(QStringLiteral("🧠"),QStringLiteral("模型推理中..."),Theme::kAccent);
        else if (t==QStringLiteral("agent_executing")) c->appendThinking(QStringLiteral("🔧"),QStringLiteral("调用工具: %1").arg(d["tool"].toString()),Theme::kWarning);
        else if (t==QStringLiteral("agent_executed")) c->appendThinking(QStringLiteral("✅"),QStringLiteral("工具完成: %1").arg(d["result"].toString().left(80)),QStringLiteral("#66BB6A"));
        else if (t==QStringLiteral("agent_confirm_required")) { c->showApproval(d["approval_id"].toString(),d["tool"].toString(),QJsonDocument(d["params"].toObject()).toJson(QJsonDocument::Compact)); }
        else if (t==QStringLiteral("agent_done")) { c->appendThinking(QStringLiteral("✨"),QStringLiteral("任务完成"),Theme::kAccent); m_speech.say(d["result"].toString().left(300)); }
        else if (t==QStringLiteral("agent_error")) c->appendThinking(QStringLiteral("❌"),d["error"].toString(),Theme::kDanger);
        else if (t==QStringLiteral("agent_blocked")) c->appendThinking(QStringLiteral("🚫"),QStringLiteral("阻止: %1").arg(d["tool"].toString()),Theme::kDanger);
    });

    // 抚摸
    connect(&m_pet, &PetWidget::petted, &m_petStatus, &PetStatus::pet);
    connect(&m_pet, &PetWidget::petted, this, [this]() { m_speech.play(QStringLiteral("petted")); });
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

// ── 聊天事件 ———————————————————————————————————————————————————
void MainWindow::onChatToken(const QString &t) { m_panel.chat()->appendMessage(m_petName,t,true); }
void MainWindow::onChatDone(const QString &)  {
    ConversationManager::instance()->recordMessage(QString(), false);
    m_panel.chat()->finishThinking();
    m_panel.chat()->finishStreaming();
}
void MainWindow::onChatError(const QString &e) { m_panel.chat()->appendMessage(m_petName,e); }

// ── 关闭事件 ———————————————————————————————————————————————————
void MainWindow::closeEvent(QCloseEvent *e)
{
    e->ignore();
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
        QApplication::quit();
        return;
    }
    m_fadeAnim->stop();
    m_fadeAnim->setStartValue(m_windowOpacity->opacity());
    m_fadeAnim->setEndValue(0.0);
    m_fadeAnim->setDuration(Theme::kAnimFadeOut);
    m_fadeAnim->setEasingCurve(QEasingCurve::InCubic);
    connect(m_fadeAnim, &QPropertyAnimation::finished, this, [this]() {
        m_tray.hide();
        QApplication::quit();
    });
    m_fadeAnim->start();
}

// ── 会话管理 ———————————————————————————————————————————————————
void MainWindow::onNewConversation()
{
    auto *cm = ConversationManager::instance();
    cm->newConversation();
    m_panel.chat()->clearChat();
    m_panel.chat()->setConversationTitle(QStringLiteral("新对话"));
    refreshConversationList();
}

void MainWindow::onSwitchConversation(int index)
{
    auto *cm = ConversationManager::instance();
    auto *be = BackendClient::instance();
    auto list = cm->listConversations();
    if (index < 0 || index >= list.size()) return;

    const auto &conv = list.at(index);
    cm->switchToConversation(conv.threadId);
    be->cancelStream();
    // 清屏，LangGraph 平台自动从 thread state 恢复历史，下次消息会带上
    m_panel.chat()->clearChat();
    m_panel.chat()->setConversationTitle(conv.title);
    refreshConversationList();
}

void MainWindow::refreshConversationList()
{
    auto *cm = ConversationManager::instance();
    auto list = cm->listConversations();
    QStringList titles;
    int currentIdx = 0;
    QString currentId = cm->currentThreadId();
    for (int i = 0; i < list.size(); ++i) {
        titles.append(list[i].title);
        if (list[i].threadId == currentId) currentIdx = i;
    }
    m_panel.chat()->setConversationList(titles, currentIdx);
    m_panel.chat()->setConversationTitle(cm->meta(currentId).title);
}
