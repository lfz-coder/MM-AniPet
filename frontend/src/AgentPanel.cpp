/**
 * @file    AgentPanel.cpp
 * @brief   Agent 任务面板 —— 实现
 * @details
 * 提供 AI Agent 任务交互界面：
 * - 任务输入与提交
 * - 进度日志实时显示
 * - 敏感操作审批栏
 * - 无边框窗口拖拽
 * @author  AniPet Team
 * @date    2025
 */

#include "AgentPanel.h"
#include "MarkdownParser.h"
#include <QCloseEvent>
#include <QVBoxLayout>
#include <QHBoxLayout>

// ── 日志区 CSS 样式（深色主题）─────────────────────────────────────
static const char *kLogCss = R"(
    QTextEdit {
        background: rgba(50, 48, 48, 0.93);
        border: none;
        border-radius: 12px;
        padding: 10px;
        font-size: 12px;
        color: #e0e0e0;
    }
    QScrollBar:vertical {
        width: 6px;
        background: transparent;
        border: none;
        margin: 4px 0;
    }
    QScrollBar::handle:vertical {
        background: rgba(255, 255, 255, 0.12);
        border-radius: 3px;
        min-height: 20px;
    }
    QScrollBar::add-line:vertical,
    QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical,
    QScrollBar::sub-page:vertical { background: none; }
)";

// ── 构造函数 ───────────────────────────────────────────────────────
AgentPanel::AgentPanel(QWidget *parent)
    : QWidget(parent, Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::Window)
{
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_NoSystemBackground);
    setAttribute(Qt::WA_DeleteOnClose, false);
    resize(420, 500);
    setMinimumSize(340, 360);
    setWindowTitle(QStringLiteral("小咪 Agent —— 任务"));

    auto *root = new QVBoxLayout(this);
    root->setContentsMargins(10, 10, 10, 10);
    root->setSpacing(6);

    // —— 标题栏 ——————————————————————————————————————————————
    auto *titleRow = new QHBoxLayout;
    auto *title = new QLabel(QStringLiteral("小咪 Agent"));
    title->setStyleSheet(
        "QLabel { background:rgba(255,255,255,0.75); border-radius:12px;"
        "padding:6px 14px; font-size:14px; font-weight:bold; color:#333; }");
    m_closeBtn.setText(QStringLiteral("✕"));
    m_closeBtn.setFixedSize(28, 28);
    m_closeBtn.setStyleSheet(
        "QPushButton { background:rgba(255,255,255,0.70); border-radius:14px;"
        "font-size:16px; font-weight:bold; color:#999; border:none; }"
        "QPushButton:hover { background:rgba(255,80,80,0.85); color:white; }");
    m_closeBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_closeBtn, &QPushButton::clicked, this, &QWidget::hide);
    titleRow->addWidget(title, 1);
    titleRow->addWidget(&m_closeBtn, 0, Qt::AlignTop);
    root->addLayout(titleRow);

    // —— 日志区 ——————————————————————————————————————————————
    m_log.setReadOnly(true);
    m_log.setStyleSheet(kLogCss);
    m_log.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_log.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    root->addWidget(&m_log, 1);

    // —— 审批栏（默认隐藏）——————————————————————————————————
    m_approvalBar.setContentsMargins(0, 0, 0, 0);
    auto *abLayout = new QHBoxLayout(&m_approvalBar);
    abLayout->setContentsMargins(0, 0, 0, 0);
    m_approvalLabel.setStyleSheet(
        "QLabel { background:rgba(255,243,205,0.92); border-radius:8px;"
        "padding:6px 10px; font-size:11px; color:#856404; }");
    m_approveBtn.setText(QStringLiteral("批准"));
    m_approveBtn.setStyleSheet(
        "QPushButton { background:#28a745; color:white; border:none;"
        "border-radius:8px; padding:6px 12px; font-size:11px; font-weight:bold; }"
        "QPushButton:hover { background:#218838; }");
    m_approveBtn.setCursor(Qt::PointingHandCursor);
    m_rejectBtn.setText(QStringLiteral("拒绝"));
    m_rejectBtn.setStyleSheet(
        "QPushButton { background:#dc3545; color:white; border:none;"
        "border-radius:8px; padding:6px 12px; font-size:11px; font-weight:bold; }"
        "QPushButton:hover { background:#c82333; }");
    m_rejectBtn.setCursor(Qt::PointingHandCursor);
    abLayout->addWidget(&m_approvalLabel, 1);
    abLayout->addWidget(&m_approveBtn);
    abLayout->addWidget(&m_rejectBtn);
    m_approvalBar.hide();
    root->addWidget(&m_approvalBar);

    connect(&m_approveBtn, &QPushButton::clicked, this, [this]() {
        emit approvalApproved(m_pendingApprovalId);
        clearApproval();
    });
    connect(&m_rejectBtn, &QPushButton::clicked, this, [this]() {
        emit approvalRejected(m_pendingApprovalId);
        clearApproval();
    });

    // —— 输入行 ——————————————————————————————————————————————
    auto *inputRow = new QHBoxLayout;
    m_input.setPlaceholderText(
        QStringLiteral("告诉小咪要做什么... 例如: 帮我清理Downloads里的临时文件"));
    m_input.setStyleSheet(
        "QLineEdit { background:rgba(255,255,255,0.90);"
        "border:1px solid rgba(0,0,0,0.08); border-radius:14px;"
        "padding:8px 14px; font-size:12px; color:#333; }"
        "QLineEdit:focus { border-color:#E91E63; }");
    inputRow->addWidget(&m_input, 1);
    m_sendBtn.setText(QStringLiteral("执行"));
    m_sendBtn.setStyleSheet(
        "QPushButton { background:#E91E63; color:white; border:none;"
        "border-radius:14px; padding:8px 16px; font-size:12px; font-weight:bold; }"
        "QPushButton:hover { background:#D81B60; }");
    m_sendBtn.setCursor(Qt::PointingHandCursor);
    inputRow->addWidget(&m_sendBtn);
    root->addLayout(inputRow);

    connect(&m_input, &QLineEdit::returnPressed, this, &AgentPanel::sendTask);
    connect(&m_sendBtn, &QPushButton::clicked, this, &AgentPanel::sendTask);

    // 窗口阴影效果
    auto *shadow = new QGraphicsDropShadowEffect(this);
    shadow->setBlurRadius(24);
    shadow->setColor(QColor(0, 0, 0, 100));
    shadow->setOffset(0, 4);
    setGraphicsEffect(shadow);
}

// ---------------------------------------------------------------------------
// sendTask —— 发送任务文本，清空输入框
// ---------------------------------------------------------------------------
void AgentPanel::sendTask()
{
    QString task = m_input.text().trimmed();
    if (task.isEmpty()) return;
    m_input.clear();
    appendProgress(QStringLiteral("\U0001F4CB"), task, "#ffffff");
    emit taskSubmitted(task);
}

// ---------------------------------------------------------------------------
// appendProgress —— 向日志区添加一条带图标的进度信息
// ---------------------------------------------------------------------------
void AgentPanel::appendProgress(const QString &icon, const QString &text,
                                const QString &color)
{
    m_log.append(
        QStringLiteral(
            "<div style='margin:3px 0;color:%1;font-size:12px;'>"
            "<b>%2</b> %3</div>")
            .arg(color, icon, text.toHtmlEscaped()));
    // 自动滚动到底部
    QScrollBar *sb = m_log.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

// ---------------------------------------------------------------------------
// showApproval —— 显示操作审批栏
// ---------------------------------------------------------------------------
void AgentPanel::showApproval(const QString &approvalId,
                              const QString &tool,
                              const QString &params)
{
    m_pendingApprovalId = approvalId;
    m_approvalLabel.setText(
        QStringLiteral("⚠ 需要批准: %1 (%2)")
            .arg(tool, params));
    m_approvalBar.show();
}

// ---------------------------------------------------------------------------
// clearApproval —— 隐藏审批栏并清空待审批 ID
// ---------------------------------------------------------------------------
void AgentPanel::clearApproval()
{
    m_pendingApprovalId.clear();
    m_approvalBar.hide();
}

// ── 事件重载 ————————————————————————————————————————————————————————

void AgentPanel::closeEvent(QCloseEvent *event)
{
    event->ignore();
    hide();
}

void AgentPanel::keyPressEvent(QKeyEvent *event)
{
    if (event->key() == Qt::Key_Escape) {
        hide();
        return;
    }
    QWidget::keyPressEvent(event);
}

void AgentPanel::mousePressEvent(QMouseEvent *event)
{
    // 标题栏区域（y < 44px）可拖拽
    if (event->button() == Qt::LeftButton
        && event->position().y() < 44) {
        m_dragging = true;
        m_dragOffset = event->globalPosition().toPoint()
                       - frameGeometry().topLeft();
        setCursor(Qt::ClosedHandCursor);
        return;
    }
    QWidget::mousePressEvent(event);
}

void AgentPanel::mouseMoveEvent(QMouseEvent *event)
{
    if (m_dragging) {
        move(event->globalPosition().toPoint() - m_dragOffset);
        return;
    }
    // 标题栏区域显示手型光标
    if (event->position().y() < 44)
        setCursor(Qt::OpenHandCursor);
    else
        setCursor(Qt::ArrowCursor);
    QWidget::mouseMoveEvent(event);
}

void AgentPanel::mouseReleaseEvent(QMouseEvent *event)
{
    if (event->button() == Qt::LeftButton && m_dragging) {
        m_dragging = false;
        setCursor(Qt::ArrowCursor);
        return;
    }
    QWidget::mouseReleaseEvent(event);
}
