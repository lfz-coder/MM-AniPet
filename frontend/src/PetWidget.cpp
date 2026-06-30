/**
 * @file    PetWidget.cpp
 * @brief   桌面宠物控件 —— 实现
 * @details
 * 实现宠物的全部交互功能：
 * - Spine 动画渲染与显示
 * - 气泡文字（普通对话、语音监听动画）
 * - 右键上下文菜单
 * - 文件拖放投喂
 * - 单击抚摸/双击对话
 * - 情绪→动画映射与反应动画
 * @author  lfz-coder
 * @date    2026
 */

#include "PetWidget.h"

#include <QPainter>
#include <QMouseEvent>
#include <QDragEnterEvent>
#include <QDropEvent>
#include <QMimeData>
#include <QFile>
#include <QFileInfo>
#include <QAction>
#include <QRandomGenerator>
#include <QScreen>
#include <QApplication>

/**
 * @brief 构造函数
 * @param parent 父控件指针，默认为 nullptr
 *
 * 初始化动画渲染、气泡计时器、拖拽处理器、语音监听动画
 * 以及右键上下文菜单。
 */
PetWidget::PetWidget(QWidget *parent)
    : QWidget(parent)
{
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_NoSystemBackground);
    setFixedSize(m_renderer.defaultSize());
    setAcceptDrops(true);

    // 气泡定时器（单次触发，到时清除文字）
    m_bubbleTimer.setSingleShot(true);
    connect(&m_bubbleTimer, &QTimer::timeout, this, [this]() {
        m_bubbleText.clear();
        update();
    });

    // Spine 新帧就绪 → 重绘
    connect(&m_renderer, &SpineRenderer::frameChanged, this, [this]() {
        update();
    });

    // DragHandler 连接
    connect(&m_dragHandler, &DragHandler::clickDetected,
            this, &PetWidget::onSingleClick);
    connect(&m_dragHandler, &DragHandler::doubleClickDetected,
            this, &PetWidget::openChatRequested);

    // 监听动画 —— 循环显示"小咪在听" → "小咪在听." → "小咪在听.." → "小咪在听..."
    m_listenAnimTimer.setSingleShot(false);
    connect(&m_listenAnimTimer, &QTimer::timeout, this, [this]() {
        m_listenDots = (m_listenDots + 1) % 4;
        QString dots;
        for (int i = 0; i < m_listenDots; i++)
            dots += QLatin1Char('.');
        m_bubbleText = QStringLiteral("小咪在听") + dots;
        update();
    });

    // 建立右键菜单
    setupMenu();
}

// ============================================================================
// loadSpineCharacter —— 加载 Spine 角色
// ============================================================================
/**
 * @brief 加载 Spine 角色资源并更新控件大小
 * @param atlasPath Spine atlas 文件路径
 * @param jsonPath Spine skeleton json 文件路径
 * @param pngPath Spine 纹理图片文件路径
 * @return 成功返回 true，否则返回 false
 */
bool PetWidget::loadSpineCharacter(const QString &atlasPath,
                                    const QString &jsonPath,
                                    const QString &pngPath)
{
    bool ok = m_renderer.loadCharacter(atlasPath.toUtf8().constData(),
                                       jsonPath.toUtf8().constData(),
                                       pngPath.toUtf8().constData());
    if (ok)
        setFixedSize(m_renderer.defaultSize());
    return ok;
}

// ============================================================================
// 情绪动画映射
// ============================================================================
/**
 * @brief 应用宠物情绪动画并设置状态
 * @param mood 要设置的情绪状态
 */
void PetWidget::applyMood(SpineRenderer::PetState mood)
{
    QString anim = m_moodAnimations.value(mood, QStringLiteral("start"));
    m_renderer.playAnimation(anim, true);
    m_renderer.setState(mood);
}

/**
 * @brief 设置情绪状态对应的动画名称
 * @param mood 情绪状态
 * @param animName 对应动画名称
 */
void PetWidget::setMoodAnimation(SpineRenderer::PetState mood, const QString &animName)
{
    m_moodAnimations[mood] = animName;
}

// ============================================================================
// showBubble —— 显示气泡文字（自动消失）
// ============================================================================
/**
 * @brief 显示宠物对话气泡并在指定时间后自动隐藏
 * @param text 要显示的文本内容
 * @param durationMs 显示时长，单位毫秒
 */
void PetWidget::showBubble(const QString &text, int durationMs)
{
    m_bubbleText = text;
    m_bubbleTimer.start(durationMs);
    update();
}

// ============================================================================
// setListening —— 设置语音监听状态（带动画）
// ============================================================================
/**
 * @brief 启用或禁用语音监听动画
 * @param active true 表示进入监听状态，false 表示退出监听状态
 */
void PetWidget::setListening(bool active)
{
    m_listening = active;
    if (active) {
        m_listenDots = 0;
        m_listenAnimTimer.start(400);
        m_bubbleTimer.stop();
        m_bubbleText = QStringLiteral("小咪在听");
    } else {
        m_listenAnimTimer.stop();
        m_bubbleText.clear();
        m_bubbleTimer.stop();
    }
    update();
}

/**
 * @brief 返回推荐控件大小
 * @return 推荐的控件大小
 */
QSize PetWidget::sizeHint() const
{
    return m_renderer.defaultSize();
}

// ============================================================================
// setupMenu —— 右键上下文菜单
// ============================================================================
/**
 * @brief 初始化右键菜单及其动作
 *
 * 菜单项包括对话、设置、语音唤醒、语音播报、任务、休眠和退出。
 */
void PetWidget::setupMenu()
{
    QAction *chatAction = m_menu.addAction(QStringLiteral("对话"));
    connect(chatAction, &QAction::triggered, this, &PetWidget::openChatRequested);

    QAction *settingsAction = m_menu.addAction(QStringLiteral("设置"));
    connect(settingsAction, &QAction::triggered, this, &PetWidget::openSettingsRequested);

    m_menu.addSeparator();

    QAction *voiceAction = m_menu.addAction(QStringLiteral("语音唤醒"));
    voiceAction->setCheckable(true);
    voiceAction->setChecked(true);
    connect(voiceAction, &QAction::toggled, this, &PetWidget::voiceToggled);

    QAction *speechAction = m_menu.addAction(QStringLiteral("语音播报"));
    speechAction->setCheckable(true);
    speechAction->setChecked(true);
    connect(speechAction, &QAction::toggled, this, &PetWidget::speechToggled);

    QAction *agentAction = m_menu.addAction(QStringLiteral("任务"));
    connect(agentAction, &QAction::triggered, this, &PetWidget::openAgentRequested);

    QAction *sleepAction = m_menu.addAction(QStringLiteral("休眠"));
    connect(sleepAction, &QAction::triggered, this, &PetWidget::sleepRequested);

    QAction *exitAction = m_menu.addAction(QStringLiteral("退出"));
    connect(exitAction, &QAction::triggered, this, &PetWidget::exitRequested);
}

// ============================================================================
// paintEvent —— 绘制 Spine 动画帧 + 气泡
// ============================================================================
/**
 * @brief 绘制宠物角色和对话气泡
 * @param event 绘制事件对象
 */
void PetWidget::paintEvent(QPaintEvent *event)
{
    Q_UNUSED(event);

    QPainter painter(this);
    painter.setRenderHint(QPainter::Antialiasing, true);

    // 1. 渲染宠物精灵
    QRect charRect = m_renderer.paint(&painter, rect());

    // 2. 绘制对话气泡
    if (!m_bubbleText.isEmpty()) {
        QFont font;
        font.setPointSize(10);
        painter.setFont(font);

        QFontMetrics fm(font);
        QRect textBounding = fm.boundingRect(
            QRect(0, 0, width() - 40, 100),
            Qt::AlignCenter | Qt::TextWordWrap,
            m_bubbleText);

        // 气泡矩形（含内边距），位于角色上方
        const int padH = 14;
        const int padV = 10;
        QRect bubbleRect(0, 0, textBounding.width() + padH * 2,
                         textBounding.height() + padV * 2);

        int bubbleY = charRect.top() - bubbleRect.height() - 4;
        if (bubbleY < 2) bubbleY = 2;
        bubbleRect.moveTop(bubbleY);
        bubbleRect.moveLeft((width() - bubbleRect.width()) / 2);

        // 水平方向边界约束
        if (bubbleRect.left() < 4)
            bubbleRect.moveLeft(4);
        if (bubbleRect.right() > width() - 4)
            bubbleRect.moveRight(width() - 4);

        // 监听状态下使用蓝色调
        if (m_listening) {
            painter.setPen(QPen(QColor(150, 180, 220), 1));
            painter.setBrush(QColor(200, 220, 255, 230));
        } else {
            painter.setPen(QPen(QColor(180, 180, 180), 1));
            painter.setBrush(QColor(255, 255, 255, 230));
        }
        painter.drawRoundedRect(bubbleRect, 12, 12);

        // 三角尾巴（指向角色）
        QPolygon tail;
        const int tailCenterX = bubbleRect.center().x();
        tail << QPoint(tailCenterX - 7, bubbleRect.bottom());
        tail << QPoint(tailCenterX + 7, bubbleRect.bottom());
        tail << QPoint(tailCenterX, bubbleRect.bottom() + 10);
        painter.setPen(Qt::NoPen);
        painter.drawPolygon(tail);

        // 绘制文字
        painter.setPen(QColor(40, 40, 40));
        painter.drawText(bubbleRect, Qt::AlignCenter | Qt::TextWordWrap, m_bubbleText);
    }
}

// ============================================================================
// 鼠标事件
// ============================================================================
/**
 * @brief 处理鼠标按下事件
 * @param event 鼠标事件对象
 *
 * 左键开始拖拽/点击检测，右键打开右键菜单。
 */
void PetWidget::mousePressEvent(QMouseEvent *event)
{
    if (event->button() == Qt::LeftButton) {
        m_dragHandler.handlePress(event->globalPosition().toPoint());
    } else if (event->button() == Qt::RightButton) {
        m_menu.exec(event->globalPosition().toPoint());
    }
    QWidget::mousePressEvent(event);
}

/**
 * @brief 处理鼠标移动事件
 * @param event 鼠标事件对象
 *
 * 在拖拽过程中更新父窗口位置，并保持在屏幕可见范围内。
 */
void PetWidget::mouseMoveEvent(QMouseEvent *event)
{
    QPoint delta;
    if (m_dragHandler.handleMove(event->globalPosition().toPoint(), &delta)) {
        QWidget *pw = parentWidget();
        if (pw) {
            QPoint newPos = pw->pos() + delta;
            QPoint clamped = m_dragHandler.clampToScreen(newPos);
            pw->move(clamped);
        }
    }
    QWidget::mouseMoveEvent(event);
}

/**
 * @brief 处理鼠标释放事件
 * @param event 鼠标事件对象
 */
void PetWidget::mouseReleaseEvent(QMouseEvent *event)
{
    if (event->button() == Qt::LeftButton) {
        m_dragHandler.handleRelease();
    }
    QWidget::mouseReleaseEvent(event);
}

// ============================================================================
// onSingleClick —— 单击：随机反应 + 抚摸
// ============================================================================
/**
 * @brief 处理单击反馈逻辑
 *
 * 播放反应动画、发出 petted 信号，并显示随机文字气泡。
 */
void PetWidget::onSingleClick()
{
    playReaction();
    emit petted();

    int idx = QRandomGenerator::global()->bounded(
        static_cast<int>(m_reactions.size()));
    showBubble(m_reactions.at(idx));
}

// ============================================================================
// playReaction —— 随机情绪反应（开心/兴奋/害羞/惊讶），2 秒后回到待机
// ============================================================================
/**
 * @brief 选择随机情绪动画进行短暂反应
 *
 * 动画播放完成后会延时 2 秒恢复到待机状态。
 */
void PetWidget::playReaction()
{
    static const QVector<SpineRenderer::PetState> reactionStates = {
        SpineRenderer::Happy,
        SpineRenderer::Excited,
        SpineRenderer::Shy,
        SpineRenderer::Surprised
    };

    int idx = QRandomGenerator::global()->bounded(
        static_cast<int>(reactionStates.size()));
    applyMood(reactionStates[idx]);

    // 2 秒后恢复到待机状态
    QTimer::singleShot(2000, this, [this]() {
        applyMood(SpineRenderer::Idle);
    });
}

// ============================================================================
// 拖放事件 —— 文件投喂
// ============================================================================
/**
 * @brief 处理拖放进入事件
 * @param event 拖放事件对象
 */
void PetWidget::dragEnterEvent(QDragEnterEvent *event)
{
    if (event->mimeData()->hasUrls()) {
        event->acceptProposedAction();
    }
}

/**
 * @brief 处理拖放释放事件，并尝试“吃掉”拖入的文件
 * @param event 拖放事件对象
 */
void PetWidget::dropEvent(QDropEvent *event)
{
    const auto urls = event->mimeData()->urls();
    if (urls.isEmpty()) return;

    QString path = urls.first().toLocalFile();
    if (path.isEmpty()) return;

    QFileInfo fi(path);
    if (!fi.exists()) return;

    // 将文件移入回收站 = 宠物"吃掉"文件
    QFile file(path);
    if (file.moveToTrash()) {
        showBubble(QStringLiteral("啊呜~ 吃饱了！(%1)").arg(fi.fileName()), 3000);
        emit fileFed();
    } else {
        showBubble(QStringLiteral("咬不动这个喵..."), 2000);
    }
}
