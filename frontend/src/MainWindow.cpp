/**
 * @file    MainWindow.cpp
 * @brief   AniPet 桌面宠物主窗口控制器 —— 实现
 * @details
 * 实现完整的桌面宠物应用逻辑：
 * - 无边框置顶窗口创建与定位
 * - 后端 Python 进程生命周期管理
 * - 各子系统信号连接（对话、设置、语音、Agent、状态机）
 * - 系统托盘图标与右键菜单
 * - 健康检查与自动重连
 * - 鼠标追逐游戏
 * @author  AniPet Team
 * @date    2025
 */

#include "MainWindow.h"

#include <QApplication>
#include <QCloseEvent>
#include <QCursor>
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QMenu>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QScreen>
#include <QStyle>
#include <QVBoxLayout>
#include <cmath>

// ============================================================================
// 构造函数
// ============================================================================
MainWindow::MainWindow(QWidget *parent)
    : QWidget(parent)
{
    // 无边框、置顶、透明背景 —— 桌面宠物标准配置
    setWindowFlags(Qt::FramelessWindowHint | Qt::Tool | Qt::WindowStaysOnTopHint);
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_NoSystemBackground);

    // 布局（零边距，仅包含宠物控件）
    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->addWidget(&m_pet);

    // 定位到主屏幕右下角
    QScreen *screen = QApplication::primaryScreen();
    if (screen) {
        QRect geom = screen->availableGeometry();
        move(geom.right() - 250, geom.bottom() - 400);

        // 设置拖拽边界（防止宠物被拖出屏幕）
        m_pet.m_dragHandler.setBoundary(geom);
    }

    // 连接所有信号并启动组件
    setupConnections();
    setupTray();

    // 加载默认 Spine 角色（后端配置下发后会覆盖）
    m_pet.loadSpineCharacter(
        QStringLiteral("E:/GameResource/Spine/Resources/hongyan001_a.atlas"),
        QStringLiteral("E:/GameResource/Spine/Resources/hongyan001_a.json"),
        QStringLiteral("E:/GameResource/Spine/Resources/hongyan001_a.png"));
    m_settings.setAnimations(m_pet.getAnimationNames());

    startBackend();
}

// ============================================================================
// 析构函数
// ============================================================================
MainWindow::~MainWindow()
{
    stopBackend();
}

// ============================================================================
// setupConnections —— 连接所有组件之间的信号
// ============================================================================
void MainWindow::setupConnections()
{
    BackendClient *backend = BackendClient::instance();

    // —— Pet → MainWindow 动作 —————————————————————————————
    connect(&m_pet, &PetWidget::openChatRequested, this, [this]() {
        // 对话窗口定位在宠物右侧
        QPoint chatPos = mapToGlobal(QPoint(width() + 10, 0));
        m_chat.move(chatPos);
        m_chat.show();
    });

    connect(&m_pet, &PetWidget::openSettingsRequested, this, [this]() {
        QPoint settingsPos = mapToGlobal(QPoint(width() + 10, 0));
        m_settings.move(settingsPos);
        m_settings.show();
    });

    connect(&m_pet, &PetWidget::sleepRequested, this, [this, backend]() {
        m_sleeping = !m_sleeping;
        if (m_sleeping) {
            m_pet.showBubble(QStringLiteral("晚安喵~"), 3000);
            m_speech.play(QStringLiteral("sleep"));
            m_broadcastTimer.stop();
        } else {
            m_pet.showBubble(QStringLiteral("我醒啦喵~"), 3000);
            if (backend->isConnected())
                m_broadcastTimer.start();
        }
    });

    connect(&m_pet, &PetWidget::exitRequested, this, &QWidget::close);

    // —— Chat → Backend ————————————————————————————————————
    connect(&m_chat, &ChatWindow::messageSent, backend,
            &BackendClient::sendChatMessage);

    // —— Settings → Backend ——————————————————————————————
    connect(&m_settings, &SettingsDialog::settingsChanged, backend,
            &BackendClient::updateConfig);

    // 设置变更时的本地处理（宠物名称/Spine角色/情绪映射）
    connect(&m_settings, &SettingsDialog::settingsChanged, this,
            [this](const QJsonObject &changes) {
                if (changes.contains(QStringLiteral("pet"))) {
                    QString newName = changes[QStringLiteral("pet")]
                        .toObject().value(QStringLiteral("name")).toString();
                    if (!newName.isEmpty() && newName != m_petName) {
                        m_petName = newName;
                        m_chat.setPetName(newName);
                        m_pet.showBubble(
                            QStringLiteral("我以后就叫%1啦，喵~").arg(newName), 4000);
                    }
                }

                // Spine 路径变更时重新加载角色
                if (changes.contains(QStringLiteral("spine"))) {
                    QJsonObject s = changes[QStringLiteral("spine")].toObject();
                    QString spinePath = s.value(QStringLiteral("path")).toString();
                    if (!spinePath.isEmpty() && spinePath != m_spinePath) {
                        m_spinePath = spinePath;
                        QString spineChar = m_settings.spineCharacter().isEmpty()
                            ? QStringLiteral("hongyan001_a") : m_settings.spineCharacter();
                        QString atlas = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".atlas");
                        QString json  = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".json");
                        QString png   = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".png");
                        if (m_pet.loadSpineCharacter(atlas, json, png)) {
                            m_settings.setAnimations(m_pet.getAnimationNames());
                        }
                    }
                }

                // 应用情绪动画映射
                if (changes.contains(QStringLiteral("pet_moods"))) {
                    QJsonObject moods = changes[QStringLiteral("pet_moods")].toObject();
                    static const SpineRenderer::PetState allMoods[] = {
                        SpineRenderer::Idle, SpineRenderer::Walk, SpineRenderer::Sleep,
                        SpineRenderer::Happy, SpineRenderer::Sad,
                        SpineRenderer::Hungry, SpineRenderer::Bored,
                        SpineRenderer::Excited, SpineRenderer::Shy, SpineRenderer::Surprised,
                    };
                    for (auto mood : allMoods) {
                        QString key;
                        switch (mood) {
                        case SpineRenderer::Idle:      key = QStringLiteral("idle"); break;
                        case SpineRenderer::Walk:      key = QStringLiteral("walk"); break;
                        case SpineRenderer::Sleep:     key = QStringLiteral("sleep"); break;
                        case SpineRenderer::Happy:     key = QStringLiteral("happy"); break;
                        case SpineRenderer::Sad:       key = QStringLiteral("sad"); break;
                        case SpineRenderer::Hungry:    key = QStringLiteral("hungry"); break;
                        case SpineRenderer::Bored:     key = QStringLiteral("bored"); break;
                        case SpineRenderer::Excited:   key = QStringLiteral("excited"); break;
                        case SpineRenderer::Shy:       key = QStringLiteral("shy"); break;
                        case SpineRenderer::Surprised: key = QStringLiteral("surprised"); break;
                        }
                        if (moods.contains(key))
                            m_pet.setMoodAnimation(mood, moods[key].toString());
                    }
                }
            });

    // —— Backend WebSocket 信号 ——————————————————————————
    connect(backend, &BackendClient::connected, this, [this]() {
        m_healthRetries = 0;
        m_healthTimer.stop();
    });

    connect(backend, &BackendClient::healthOk, this, &MainWindow::onHealthOk);
    connect(backend, &BackendClient::healthFailed, this, &MainWindow::onHealthFailed);
    connect(backend, &BackendClient::greetingReceived, this, &MainWindow::onGreeting);
    connect(backend, &BackendClient::broadcastReceived, this, &MainWindow::onBroadcast);
    connect(backend, &BackendClient::statusReceived, this, &MainWindow::onBroadcast);
    connect(backend, &BackendClient::chatTokenReceived, this, &MainWindow::onChatToken);
    connect(backend, &BackendClient::chatDone, this, &MainWindow::onChatDone);
    // 动态 AI 聊天文本 → TTS 朗读
    connect(backend, &BackendClient::chatDone, &m_speech, &SpeechPlayer::say);
    // 欢迎语使用预录制音效
    connect(backend, &BackendClient::greetingReceived, this, [this](const QString &) {
        m_speech.play(QStringLiteral("greeting"));
    });
    connect(backend, &BackendClient::chatError, this, &MainWindow::onChatError);
    connect(backend, &BackendClient::configReceived, this, &MainWindow::onConfigReceived);

    // —— PetStatus → 宠物反应 ———————————————————————————
    connect(&m_petStatus, &PetStatus::hungryAlert,
            this, &MainWindow::onHungryAlert);
    connect(&m_petStatus, &PetStatus::boredomAlert,
            this, &MainWindow::onBoredomAlert);
    connect(&m_petStatus, &PetStatus::moodChanged,
            &m_pet, &PetWidget::applyMood);

    // —— VoiceManager —————————————————————————————————————
    connect(&m_pet, &PetWidget::voiceToggled, &m_voiceManager, &VoiceManager::setEnabled);
    connect(&m_pet, &PetWidget::speechToggled, &m_speech, &SpeechPlayer::setEnabled);

    connect(&m_voiceManager, &VoiceManager::listeningStarted, this, [this]() {
        m_pet.setListening(true);
    });

    connect(&m_voiceManager, &VoiceManager::listeningStopped, this, [this]() {
        m_pet.setListening(false);
    });

    connect(&m_voiceManager, &VoiceManager::voiceCommandDetected, this,
            [this, backend](const QString &query) {
        m_pet.showBubble(QStringLiteral("听到了: %1").arg(query), 2000);
        backend->sendChatMessage(query);
        if (m_chat.isVisible())
            m_chat.appendMessage(m_petName, query);
    });

    connect(&m_voiceManager, &VoiceManager::errorOccurred, this,
            [this](const QString &msg) {
        m_pet.showBubble(QStringLiteral("语音: %1").arg(msg), 3000);
    });

    // —— AgentPanel ——————————————————————————————————————
    connect(&m_pet, &PetWidget::openAgentRequested, this, [this]() {
        QPoint p = mapToGlobal(QPoint(width() + 10, 0));
        m_agentPanel.move(p);
        m_agentPanel.show();
    });

    connect(&m_agentPanel, &AgentPanel::taskSubmitted, this,
            [backend](const QString &task) {
        QNetworkRequest req(QUrl("http://127.0.0.1:51910/api/agent/run"));
        req.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
        QJsonObject body;
        body["task"] = task;
        QNetworkReply *reply = backend->nam()->post(
            req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        Q_UNUSED(reply);
    });

    connect(&m_agentPanel, &AgentPanel::approvalApproved, this,
            [](const QString &id) {
        QNetworkRequest req(
            QUrl(QStringLiteral("http://127.0.0.1:51910/api/agent/approve/")
                 + id));
        auto *nam = new QNetworkAccessManager;
        QNetworkReply *reply = nam->post(req, QByteArray());
        QObject::connect(reply, &QNetworkReply::finished, nam,
                         &QObject::deleteLater);
    });

    connect(&m_agentPanel, &AgentPanel::approvalRejected, this,
            [](const QString &id) {
        QNetworkRequest req(
            QUrl(QStringLiteral("http://127.0.0.1:51910/api/agent/reject/")
                 + id));
        auto *nam = new QNetworkAccessManager;
        QNetworkReply *reply = nam->post(req, QByteArray());
        QObject::connect(reply, &QNetworkReply::finished, nam,
                         &QObject::deleteLater);
    });

    // —— Agent 事件分发 —————————————————————————————————
    connect(backend, &BackendClient::agentEvent, this,
            [this](const QString &type, const QJsonObject &data) {
        if (type == QStringLiteral("agent_think")) {
            m_agentPanel.appendProgress(
                QStringLiteral("🧠"), QStringLiteral("小咪思考中..."), "#aaa");
        } else if (type == QStringLiteral("agent_executing")) {
            m_agentPanel.appendProgress(
                QStringLiteral("🔧"),
                QStringLiteral("执行: %1").arg(data["tool"].toString()),
                "#ffc107");
        } else if (type == QStringLiteral("agent_executed")) {
            m_agentPanel.appendProgress(
                QStringLiteral("✅"),
                QStringLiteral("完成: %1")
                    .arg(data["result"].toString().left(100)),
                "#28a745");
        } else if (type == QStringLiteral("agent_confirm_required")) {
            m_agentPanel.showApproval(
                data["approval_id"].toString(),
                data["tool"].toString(),
                QJsonDocument(data["params"].toObject())
                    .toJson(QJsonDocument::Compact));
        } else if (type == QStringLiteral("agent_done")) {
            m_agentPanel.appendProgress(
                QStringLiteral("✨"),
                QStringLiteral("任务完成: %1")
                    .arg(data["result"].toString().left(200)),
                "#e91e63");
            m_speech.say(data["result"].toString().left(300));
        } else if (type == QStringLiteral("agent_error")) {
            m_agentPanel.appendProgress(
                QStringLiteral("❌"), data["error"].toString(), "#dc3545");
        } else if (type == QStringLiteral("agent_blocked")) {
            m_agentPanel.appendProgress(
                QStringLiteral("🚫"),
                QStringLiteral("阻止: %1").arg(data["tool"].toString()),
                "#ff6b6b");
        } else if (type == QStringLiteral("agent_skill_step")) {
            m_agentPanel.appendProgress(
                QStringLiteral("📋"),
                QStringLiteral("步骤 %1: %2")
                    .arg(data["step"].toInt() + 1)
                    .arg(data["description"].toString().left(80)),
                "#87ceeb");
        } else if (type == QStringLiteral("agent_approved")) {
            m_agentPanel.appendProgress(
                data["approved"].toBool() ? QStringLiteral("👍")
                                          : QStringLiteral("👎"),
                QStringLiteral("%1: %2")
                    .arg(data["approved"].toBool()
                         ? QStringLiteral("已批准")
                         : QStringLiteral("已拒绝"))
                    .arg(data["tool"].toString()),
                data["approved"].toBool() ? "#28a745" : "#dc3545");
        }
    });

    // 拖放文件投喂
    connect(&m_pet, &PetWidget::fileFed, &m_petStatus, &PetStatus::feed);
    connect(&m_pet, &PetWidget::fileFed, this, [this]() {
        m_speech.play(QStringLiteral("happy"));
    });

    // 单击抚摸 → 改善情绪、降低无聊值
    connect(&m_pet, &PetWidget::petted, &m_petStatus, &PetStatus::pet);
    connect(&m_pet, &PetWidget::petted, this, [this]() {
        m_speech.play(QStringLiteral("petted"));
    });

    // 鼠标追逐定时器
    m_mouseChaseTimer.setInterval(200);
    connect(&m_mouseChaseTimer, &QTimer::timeout, this, &MainWindow::chaseMouse);

    // —— 定时器 ———————————————————————————————————————————
    m_healthTimer.setInterval(500);
    connect(&m_healthTimer, &QTimer::timeout, this, &MainWindow::pollHealth);

    m_broadcastTimer.setInterval(30000);
    connect(&m_broadcastTimer, &QTimer::timeout, this, &MainWindow::requestBroadcast);
}

// ============================================================================
// setupTray —— 系统托盘图标与上下文菜单
// ============================================================================
void MainWindow::setupTray()
{
    // 使用内置图标作为回退
    QIcon icon = QApplication::style()->standardIcon(QStyle::SP_ComputerIcon);
    m_tray.setIcon(icon);
    m_tray.setToolTip(QStringLiteral("小咪"));

    auto *menu = new QMenu(this);

    QAction *showHideAction = menu->addAction(QStringLiteral("显示/隐藏"));
    connect(showHideAction, &QAction::triggered, this, [this]() {
        setVisible(!isVisible());
    });

    QAction *settingsAction = menu->addAction(QStringLiteral("设置"));
    connect(settingsAction, &QAction::triggered, this, [this]() {
        m_settings.show();
    });

    menu->addSeparator();

    QAction *exitAction = menu->addAction(QStringLiteral("退出"));
    connect(exitAction, &QAction::triggered, this, &QWidget::close);

    m_tray.setContextMenu(menu);

    // 左键单击托盘图标 → 切换显示/隐藏
    connect(&m_tray, &QSystemTrayIcon::activated, this,
            [this](QSystemTrayIcon::ActivationReason reason) {
                if (reason == QSystemTrayIcon::Trigger) {
                    setVisible(!isVisible());
                }
            });

    m_tray.show();
}

// ============================================================================
// startBackend —— 启动 Python 后端进程
// ============================================================================
void MainWindow::startBackend()
{
    // 解析后端目录：可执行文件位于 <build>/anipet，后端位于 ../../backend/
    QString backendDir = QDir(QCoreApplication::applicationDirPath())
                             .filePath(QStringLiteral("../../backend/"));
    backendDir = QDir::cleanPath(backendDir);

    QString mainPy = backendDir + QStringLiteral("/main.py");

    // 验证 main.py 是否存在
    if (!QFile::exists(mainPy)) {
        m_pet.showBubble(QStringLiteral("找不到后端服务喵..."), 5000);
        return;
    }

    m_backend.setProgram(QStringLiteral("python"));
    m_backend.setArguments({QStringLiteral("main.py")});
    m_backend.setWorkingDirectory(backendDir);
    m_backend.start();

    // 配置 HTTP 基础 URL 并启用语音
    BackendClient::instance()->setBaseUrl(QStringLiteral("http://127.0.0.1:51910"));
    m_voiceManager.setBaseUrl(QStringLiteral("http://127.0.0.1:51910"));
    m_voiceManager.setEnabled(true);

    // 重置健康检查重试计数并开始轮询
    m_healthRetries = 0;
    m_healthTimer.start();
}

// ============================================================================
// stopBackend —— 优雅关闭 Python 后端
// ============================================================================
void MainWindow::stopBackend()
{
    BackendClient::instance()->disconnectFromServer();

    if (m_backend.state() != QProcess::NotRunning) {
        m_backend.waitForFinished(3000);
        if (m_backend.state() != QProcess::NotRunning) {
            m_backend.terminate();
            m_backend.waitForFinished(2000);
            if (m_backend.state() != QProcess::NotRunning) {
                m_backend.kill();
            }
        }
    }
}

// ============================================================================
// pollHealth —— 健康检查轮询（每 500ms，最多 20 次）
// ============================================================================
void MainWindow::pollHealth()
{
    m_healthRetries++;
    if (m_healthRetries > 20) {
        m_healthTimer.stop();
        m_pet.showBubble(QStringLiteral("后端启动超时喵...进入离线模式"), 5000);
        return;
    }
    BackendClient::instance()->checkHealth();
}

// ============================================================================
// onHealthOk —— 后端 HTTP 健康，建立 WebSocket
// ============================================================================
void MainWindow::onHealthOk()
{
    m_healthTimer.stop();
    BackendClient::instance()->connectToServer();
    BackendClient::instance()->fetchConfig();
}

void MainWindow::onHealthFailed()
{
    // 重试由 m_healthTimer 驱动，此处无需额外操作
}

// ============================================================================
// onGreeting —— WebSocket 欢迎消息
// ============================================================================
void MainWindow::onGreeting(const QString &greeting)
{
    m_pet.showBubble(greeting, 4000);

    // 启动周期性广播
    m_broadcastTimer.start();

    // 立即请求一次广播
    requestBroadcast();
}

// ============================================================================
// onBroadcast —— 显示广播气泡（非休眠状态下）
// ============================================================================
void MainWindow::onBroadcast(const QString &phrase)
{
    if (!m_sleeping) {
        m_pet.showBubble(phrase, 5000);
        BackendClient::instance()->markStatusDone(phrase);
    }
}

// ============================================================================
// requestBroadcast —— 请求下一条空闲短语
// ============================================================================
void MainWindow::requestBroadcast()
{
    BackendClient::instance()->fetchNextStatus();
}

// ============================================================================
// onChatToken —— 流式 Token 追加
// ============================================================================
void MainWindow::onChatToken(const QString &token)
{
    m_chat.appendMessage(m_petName, token, true);
}

// ============================================================================
// onChatDone —— 流式聊天完成
// ============================================================================
void MainWindow::onChatDone(const QString &fullText)
{
    Q_UNUSED(fullText);
    m_chat.finishStreaming();
}

// ============================================================================
// onChatError —— 聊天出错
// ============================================================================
void MainWindow::onChatError(const QString &error)
{
    m_chat.appendMessage(m_petName, error);
}

// ============================================================================
// onConfigReceived —— 从后端配置填充设置面板
// ============================================================================
void MainWindow::onConfigReceived(const QJsonObject &config)
{
    QString petName = config.value(QStringLiteral("pet_name")).toString();
    if (!petName.isEmpty()) {
        m_petName = petName;
        m_chat.setPetName(petName);
    }
    m_settings.setPetName(petName);
    m_settings.setIntervalRange(
        config.value(QStringLiteral("interval_min")).toInt(300),
        config.value(QStringLiteral("interval_max")).toInt(900));
    m_settings.setProvider(config.value(QStringLiteral("ai_provider")).toString(QStringLiteral("anthropic")));
    m_settings.setApiBase(config.value(QStringLiteral("ai_api_base")).toString());
    m_settings.setSpinePath(config.value(QStringLiteral("spine_path")).toString());
    m_settings.setSpineCharacter(config.value(QStringLiteral("spine_character")).toString());

    // 加载 Spine 角色
    m_spinePath = config.value(QStringLiteral("spine_path")).toString();
    QString spinePath = m_spinePath;
    QString spineChar = config.value(QStringLiteral("spine_character")).toString();
    if (!spinePath.isEmpty() && !spineChar.isEmpty()) {
        QString atlas = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".atlas");
        QString json  = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".json");
        QString png   = spinePath + QLatin1Char('/') + spineChar + QStringLiteral(".png");
        m_pet.loadSpineCharacter(atlas, json, png);
        m_settings.setAnimations(m_pet.getAnimationNames());
    }

    // 加载情绪动画映射
    QJsonObject moods = config.value(QStringLiteral("pet_moods")).toObject();
    if (!moods.isEmpty()) {
        QMap<SpineRenderer::PetState, QString> moodMap;
        auto loadMood = [&](const QString &key, SpineRenderer::PetState mood) {
            if (moods.contains(key))
                moodMap[mood] = moods[key].toString();
        };
        loadMood(QStringLiteral("idle"), SpineRenderer::Idle);
        loadMood(QStringLiteral("walk"), SpineRenderer::Walk);
        loadMood(QStringLiteral("sleep"), SpineRenderer::Sleep);
        loadMood(QStringLiteral("happy"), SpineRenderer::Happy);
        loadMood(QStringLiteral("sad"), SpineRenderer::Sad);
        loadMood(QStringLiteral("hungry"), SpineRenderer::Hungry);
        loadMood(QStringLiteral("bored"), SpineRenderer::Bored);
        loadMood(QStringLiteral("excited"), SpineRenderer::Excited);
        loadMood(QStringLiteral("shy"), SpineRenderer::Shy);
        loadMood(QStringLiteral("surprised"), SpineRenderer::Surprised);

        for (auto it = moodMap.cbegin(); it != moodMap.cend(); ++it)
            m_pet.setMoodAnimation(it.key(), it.value());
        m_settings.setMoodAnimations(moodMap);
    }
}

// ============================================================================
// onHungryAlert —— 宠物饿了
// ============================================================================
void MainWindow::onHungryAlert()
{
    if (m_sleeping) return;
    m_pet.showBubble(QStringLiteral("我饿了喵~ 给我喂点吃的吧！"), 5000);
    m_speech.play(QStringLiteral("hungry"));
}

// ============================================================================
// onBoredomAlert —— 宠物无聊了，开始鼠标追逐
// ============================================================================
void MainWindow::onBoredomAlert()
{
    if (m_sleeping || m_petStatus.isStealingMouse()) return;
    m_petStatus.setStealingMouse(true);
    m_mouseChaseTimer.start();
    m_pet.showBubble(QStringLiteral("好无聊喵... 来陪我玩！"), 3000);
    m_speech.play(QStringLiteral("playful"));
}

// ============================================================================
// chaseMouse —— 向光标位置移动宠物窗口
// ============================================================================
void MainWindow::chaseMouse()
{
    if (!m_petStatus.isStealingMouse() || m_sleeping || !isVisible()) {
        m_mouseChaseTimer.stop();
        return;
    }

    QPoint cursorPos = QCursor::pos();
    QPoint myPos = pos() + QPoint(width() / 2, height() / 2);

    QPoint diff = cursorPos - myPos;
    int dist = (int)std::hypot(diff.x(), diff.y());
    if (dist < 30) {
        // 抓到光标！
        m_mouseChaseTimer.stop();
        m_petStatus.setStealingMouse(false);
        m_pet.showBubble(QStringLiteral("抓到你了喵~"), 2000);
        m_speech.play(QStringLiteral("excited"));
        return;
    }

    // 以慢速向光标移动
    float speed = 4.0f;
    int dx = (int)(diff.x() * speed / dist);
    int dy = (int)(diff.y() * speed / dist);
    move(pos() + QPoint(dx, dy));
}

// ============================================================================
// closeEvent —— 清理并退出
// ============================================================================
void MainWindow::closeEvent(QCloseEvent *event)
{
    stopBackend();
    m_tray.hide();
    event->accept();
    QApplication::quit();
}
