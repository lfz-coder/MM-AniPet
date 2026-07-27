/**
 * @file    MainWindow.cpp
 * @brief   AniPet 桌面宠物主窗口 —— MVC 组装层实现
 * @details
 *
 * MainWindow 现在只做"组装"：创建 UI 组件 → 连接信号到 DataCenter → 完成。
 * 网络、状态、会话持久化全部由 DataCenter 统一管理。
 *
 * @author  lfz_coder
 * @date    2026
 */

#include "MainWindow.h"
#include "state/DataCenter.h"
#include "state/ConversationManager.h"
#include "state/PetStatus.h"
#include "network/NetClient.h"
#include "util/ThemeConstants.h"

#include <QApplication>
#include <QCloseEvent>
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMenu>
#include <QScreen>
#include <QStyle>
#include <QTimer>
#include <QVBoxLayout>

// ============================================================================
// 构造 / 析构
// ============================================================================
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
    if (s) {
        move(s->availableGeometry().right() - 250,
             s->availableGeometry().bottom() - 400);
        m_pet.m_dragHandler.setBoundary(s->availableGeometry());
    }

    // ── 初始化 DataCenter（Model 层）────────────────────
    initDataCenter();

    // ── 组装信号连接 ────────────────────────────────────
    setupConnections();
    setupTray();

    // 首次淡入
    QTimer::singleShot(100, this, [this]() {
        if (m_fadeAnim) m_fadeAnim->start();
    });

    // 加载 Spine 角色
    loadSpineFromConfig();
    m_panel.settings()->setAnimations(m_pet.getAnimationNames());

    // 启动连接检测
    QTimer::singleShot(1000, DataCenter::instance(), &DataCenter::checkConnectionAsync);

    // 启动提示
    m_pet.showBubble(QStringLiteral("正在检查后端连接..."), 3000);
}

MainWindow::~MainWindow()
{
    // 所有子组件由 Qt parent-child 或 DataCenter 管理
}

// ============================================================================
// initDataCenter —— 初始化 Model 层
// ============================================================================
void MainWindow::initDataCenter()
{
    DataCenter *dc = DataCenter::instance();

    // 初始化 DataCenter（NetClient URL + 会话持久化路径）
    dc->init(QCoreApplication::applicationDirPath() + QStringLiteral("/conversations.json"));

    // 加载本地配置
    QString configPath = QCoreApplication::applicationDirPath()
                         + QStringLiteral("/config.json");
    if (!QFile::exists(configPath)) {
        configPath = QDir::cleanPath(QCoreApplication::applicationDirPath()
                        + QStringLiteral("/../../frontend/config.json"));
    }
    dc->loadLocalConfig(configPath);

    // 同步宠物名称
    QString pn = dc->petName();
    if (!pn.isEmpty()) {
        m_petName = pn;
        m_panel.chat()->setPetName(pn);
        m_panel.settings()->setPetName(pn);
    }

    // 同步 Spine 路径
    m_spinePath = dc->spinePath();

    // 初始加载已有会话列表
    QStringList titles = dc->conversationTitles();
    if (!titles.isEmpty())
        m_panel.chat()->setConversationList(titles, dc->currentConversationIndex());

    // 同步间隔配置
    QFile f(configPath);
    if (f.open(QIODevice::ReadOnly)) {
        QJsonObject c = QJsonDocument::fromJson(f.readAll()).object();
        f.close();
        m_panel.settings()->setIntervalRange(
            c.value(QStringLiteral("interval_min")).toInt(300),
            c.value(QStringLiteral("interval_max")).toInt(900));
        m_panel.settings()->setSpinePath(dc->spinePath());
        m_panel.settings()->setSpineCharacter(dc->spineCharacter());
    }
}

// ============================================================================
// loadSpineFromConfig
// ============================================================================
void MainWindow::loadSpineFromConfig()
{
    DataCenter *dc = DataCenter::instance();
    QString path = dc->spinePath();
    QString character = dc->spineCharacter();
    if (!path.isEmpty() && !character.isEmpty()) {
        if (m_pet.loadSpineCharacter(
                path + "/" + character + ".atlas",
                path + "/" + character + ".json",
                path + "/" + character + ".png")) {
            m_panel.settings()->setAnimations(m_pet.getAnimationNames());
        }
    }
}

// ============================================================================
// setupConnections —— View ↔ DataCenter 信号连接（组装层）
// ============================================================================
void MainWindow::setupConnections()
{
    DataCenter *dc = DataCenter::instance();
    SettingsDialog *cfg = m_panel.settings();
    PetStatus *ps = dc->petStatus();

    // ── PetWidget → 打开面板 ────────────────────────────
    connect(&m_pet, &PetWidget::openChatRequested,
            this, [this]() { showPanel(0); });
    connect(&m_pet, &PetWidget::openSettingsRequested,
            this, [this]() { showPanel(1); });
    connect(&m_pet, &PetWidget::openKnowledgeRequested,
            this, [this]() { showPanel(2); });

    // ── 休眠/唤醒 ──────────────────────────────────────
    connect(&m_pet, &PetWidget::sleepRequested, this, [this]() {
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

    // ── DataCenter → SpeechPlayer（agent_done 语音播报）─
    connect(dc, &DataCenter::agentEvent, this,
            [this](const QString &t, const QJsonObject &d) {
        if (t == QStringLiteral("agent_done"))
            m_speech.say(d["result"].toString().left(300));
    });

    // ── DataCenter → MainWindow（连接状态）──────────────
    connect(dc, &DataCenter::connectionChanged, this,
            [this, cfg](bool ok) {
        if (ok) {
            m_pet.showBubble(
                QStringLiteral("已连接到后端 ✅\n可以开始聊天啦~"), 3000);
            cfg->setMCPStatus(QStringLiteral("已连接"), true);
        } else {
            m_pet.showBubble(
                QStringLiteral("后端未连接喵...\n请运行 langgraph dev"), 4000);
            cfg->setMCPStatus(QStringLiteral("断开"), false);
        }
    });

    // ── MCP 重载 → 气泡提示 ──────────────────────────────
    connect(dc, &DataCenter::mcpReloadStarted, this, [this]() {
        m_pet.showBubble(QStringLiteral("正在重载 MCP 工具..."), 4000);
    });

    connect(dc, &DataCenter::mcpReloadComplete, this,
            [this](bool success) {
        if (success)
            m_pet.showBubble(QStringLiteral("MCP 工具重载完成！"), 3000);
        else
            m_pet.showBubble(QStringLiteral("MCP 重载失败，请检查配置"), 4000);
    });

    // ── DataCenter → SpeechPlayer ──────────────────────
    connect(dc, &DataCenter::chatDone, &m_speech, &SpeechPlayer::say);

    // ── PetStatus（通过 DataCenter 访问）───────────────
    connect(dc, &DataCenter::hungryAlert, this, [this]() {
        m_pet.showBubble(QStringLiteral("我饿了喵~"), 5000);
        m_speech.play(QStringLiteral("hungry"));
    });
    connect(dc, &DataCenter::moodChanged, &m_pet, &PetWidget::applyMood);

    // ── PetWidget 交互 → PetStatus ────────────────────
    connect(&m_pet, &PetWidget::petted, ps, &PetStatus::pet);
    connect(&m_pet, &PetWidget::petted, this, [this]() {
        m_speech.play(QStringLiteral("petted"));
    });

    // ── Voice → DataCenter ────────────────────────────
    connect(&m_pet, &PetWidget::voiceToggled,
            &m_voiceManager, &VoiceManager::setEnabled);
    connect(&m_pet, &PetWidget::speechToggled,
            &m_speech, &SpeechPlayer::setEnabled);
    connect(&m_voiceManager, &VoiceManager::listeningStarted,
            this, [this]() { m_pet.setListening(true); });
    connect(&m_voiceManager, &VoiceManager::listeningStopped,
            this, [this]() { m_pet.setListening(false); });
    connect(&m_voiceManager, &VoiceManager::voiceCommandDetected,
            this, [dc](const QString &q) {
        dc->sendChatMessageAsync(q);
    });

    // ── Settings → 本地应用 ───────────────────────────
    connect(cfg, &SettingsDialog::spineFileSelected, this,
            [this](const QString &a, const QString &j, const QString &p) {
        if (m_pet.loadSpineCharacter(a, j, p)) {
            m_spinePath = QFileInfo(a).absolutePath();
            m_panel.settings()->setAnimations(m_pet.getAnimationNames());
            m_pet.showBubble(QStringLiteral("加载成功喵~"), 2000);
        } else {
            m_pet.showBubble(QStringLiteral("加载失败喵…"), 2000);
        }
    });

    connect(cfg, &SettingsDialog::settingsChanged, this,
            [this, cfg, dc](const QJsonObject &c) {
        if (c.contains(QStringLiteral("pet"))) {
            QString nm = c[QStringLiteral("pet")].toObject()
                          .value(QStringLiteral("name")).toString();
            if (!nm.isEmpty() && nm != m_petName) {
                m_petName = nm;
                DataCenter::instance()->setPetName(nm);
                m_panel.chat()->setPetName(nm);
            }
        }
        if (c.contains(QStringLiteral("spine"))) {
            QJsonObject s = c[QStringLiteral("spine")].toObject();
            QString sp = s.value(QStringLiteral("path")).toString();
            if (!sp.isEmpty() && sp != m_spinePath) {
                m_spinePath = sp;
                QString sc = cfg->spineCharacter().isEmpty()
                    ? QStringLiteral("hongyan001_a") : cfg->spineCharacter();
                if (m_pet.loadSpineCharacter(
                        sp + "/" + sc + ".atlas",
                        sp + "/" + sc + ".json",
                        sp + "/" + sc + ".png"))
                    cfg->setAnimations(m_pet.getAnimationNames());
            }
        }
        if (c.contains(QStringLiteral("pet_moods"))) {
            QJsonObject ms = c[QStringLiteral("pet_moods")].toObject();
            static const SpineRenderer::PetState all[] = {
                SpineRenderer::Idle, SpineRenderer::Walk, SpineRenderer::Sleep,
                SpineRenderer::Happy, SpineRenderer::Sad, SpineRenderer::Hungry,
                SpineRenderer::Bored, SpineRenderer::Excited,
                SpineRenderer::Shy, SpineRenderer::Surprised,
            };
            for (auto m : all) {
                QString k;
                switch (m) {
                case SpineRenderer::Idle:    k = QStringLiteral("idle"); break;
                case SpineRenderer::Walk:    k = QStringLiteral("walk"); break;
                case SpineRenderer::Sleep:   k = QStringLiteral("sleep"); break;
                case SpineRenderer::Happy:   k = QStringLiteral("happy"); break;
                case SpineRenderer::Sad:     k = QStringLiteral("sad"); break;
                case SpineRenderer::Hungry:  k = QStringLiteral("hungry"); break;
                case SpineRenderer::Bored:   k = QStringLiteral("bored"); break;
                case SpineRenderer::Excited: k = QStringLiteral("excited"); break;
                case SpineRenderer::Shy:     k = QStringLiteral("shy"); break;
                case SpineRenderer::Surprised:k = QStringLiteral("surprised"); break;
                }
                if (ms.contains(k))
                    m_pet.setMoodAnimation(m, ms[k].toString());
            }
        }
        if (c.contains(QStringLiteral("mcp"))) {
            QJsonObject m = c[QStringLiteral("mcp")].toObject();
            QString cp = m.value(QStringLiteral("config_path")).toString();
            if (!cp.isEmpty())
                dc->setMCPConfigPath(cp);
        }
    });

    // ── SettingsDialog MCP 重载 → DataCenter ──────────
    connect(cfg, &SettingsDialog::mcpReloadRequested, this, [dc]() {
        dc->reloadMCPAsync();
    });
}

// ============================================================================
// showPanel —— 在宠物右侧显示控制面板
// ============================================================================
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

// ============================================================================
// setupTray —— 系统托盘
// ============================================================================
void MainWindow::setupTray()
{
    m_tray.setIcon(QApplication::style()->standardIcon(QStyle::SP_ComputerIcon));
    m_tray.setToolTip(QStringLiteral("小咪"));
    auto *m = new QMenu(this);
    m->addAction(QStringLiteral("显示/隐藏"), this,
                 [this]() { setVisible(!isVisible()); });
    m->addAction(QStringLiteral("控制面板"), this, [this]() { showPanel(0); });
    m->addSeparator();
    m->addAction(QStringLiteral("退出"), this, &QWidget::close);
    m_tray.setContextMenu(m);
    connect(&m_tray, &QSystemTrayIcon::activated, this,
            [this](QSystemTrayIcon::ActivationReason r) {
        if (r == QSystemTrayIcon::Trigger)
            setVisible(!isVisible());
    });
    m_tray.show();
}

// ============================================================================
// 关闭事件
// ============================================================================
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
