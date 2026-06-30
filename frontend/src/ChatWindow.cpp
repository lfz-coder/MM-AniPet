/**
 * @file    ChatWindow.cpp
 * @brief   对话窗口 —— 实现
 * @details
 * 实现 Markdown 渲染的 AI 聊天窗口：
 * - 流式输出：逐 token 累积并在原位替换更新
 * - Q&A 分隔：发送者变更时自动插入分割线
 * - 气泡样式：用户/AI 左右分侧，不同配色
 * - 无边框窗口拖拽
 * @author  AniPet Team
 * @date    2025
 */

#include "ChatWindow.h"
#include "MarkdownParser.h"

#include <QBoxLayout>
#include <QGraphicsDropShadowEffect>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QScrollBar>
#include <QTime>

// ── 全局 CSS 样式常量 ——————————————————————————————————————————————
static const char *kTitleBarBg = R"(
    background: rgba(255,255,255,0.72); border-radius: 12px;
)";

static const char *kTitleStyle = R"(
    QLabel {
        background: transparent;
        font-size: 14px;
        font-weight: bold;
        color: #333;
        padding: 4px 0;
    }
)";

static const char *kCloseBtnStyle = R"(
    QPushButton {
        background: transparent; border: none;
        font-size: 18px; color: #999; padding: 2px 6px;
    }
    QPushButton:hover { color: #E91E63; }
)";

static const char *kLogStyle = R"(
    QTextEdit {
        background: rgba(255, 255, 255, 0.82);
        border: none; border-radius: 14px;
        padding: 10px; font-size: 13px; color: #222;
    }
    QScrollBar:vertical {
        width: 6px; background: transparent; border: none; margin: 4px 0;
    }
    QScrollBar::handle:vertical {
        background: rgba(0,0,0,0.15); border-radius: 3px; min-height: 20px;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0px;
    }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: none;
    }
)";

static const char *kInputStyle = R"(
    QLineEdit {
        background: rgba(255, 255, 255, 0.88);
        border: 1px solid #E0D6D2; border-radius: 18px;
        padding: 8px 16px; font-size: 13px; color: #333;
    }
    QLineEdit:focus { border-color: #E91E63; }
)";

static const char *kSendBtnStyle = R"(
    QPushButton {
        background: #E91E63; color: white; border: none;
        border-radius: 18px; padding: 8px 14px;
        font-size: 14px; font-weight: bold;
    }
    QPushButton:hover { background: #D81B60; }
    QPushButton:pressed { background: #C2185B; }
)";

// ── 构造函数 —————————————————————————————————————————————————————————
ChatWindow::ChatWindow(QWidget *parent)
    : QWidget(parent, Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::Window)
{
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_DeleteOnClose, false);

    setMinimumSize(360, 400);
    resize(420, 560);
    setWindowTitle(QStringLiteral("小咪 — 聊天"));

    auto *frame = new QVBoxLayout(this);
    frame->setContentsMargins(6, 6, 6, 6);
    frame->setSpacing(4);

    // —— 标题栏 ——————————————————————————————————————————————
    m_titleBar.setFixedHeight(32);
    auto *titleLayout = new QHBoxLayout(&m_titleBar);
    titleLayout->setContentsMargins(12, 0, 4, 0);

    m_titleLabel.setText(QStringLiteral("小咪 — 聊天"));
    m_titleLabel.setStyleSheet(kTitleStyle);
    titleLayout->addWidget(&m_titleLabel);
    titleLayout->addStretch();

    m_closeBtn.setText(QStringLiteral("✕"));
    m_closeBtn.setStyleSheet(kCloseBtnStyle);
    m_closeBtn.setFixedSize(28, 28);
    connect(&m_closeBtn, &QPushButton::clicked, this, &QWidget::hide);
    titleLayout->addWidget(&m_closeBtn);

    m_titleBar.setStyleSheet(kTitleBarBg);
    frame->addWidget(&m_titleBar);

    // —— 对话日志区 ————————————————————————————————————————
    m_chatLog.setReadOnly(true);
    m_chatLog.setStyleSheet(kLogStyle);
    m_chatLog.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_chatLog.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    frame->addWidget(&m_chatLog, 1);

    // —— 输入行 ————————————————————————————————————————————
    auto *inputRow = new QHBoxLayout;
    inputRow->setSpacing(8);

    m_input.setPlaceholderText(QStringLiteral("输入消息，Enter 发送…"));
    m_input.setStyleSheet(kInputStyle);
    m_input.setFixedHeight(36);
    inputRow->addWidget(&m_input, 1);

    m_sendBtn.setText(QStringLiteral("➤"));
    m_sendBtn.setStyleSheet(kSendBtnStyle);
    m_sendBtn.setFixedSize(36, 36);
    connect(&m_sendBtn, &QPushButton::clicked, this, &ChatWindow::sendInput);
    inputRow->addWidget(&m_sendBtn);

    frame->addLayout(inputRow);

    connect(&m_input, &QLineEdit::returnPressed, this, &ChatWindow::sendInput);

    // —— 窗口阴影 ——————————————————————————————————————————
    auto *shadow = new QGraphicsDropShadowEffect(this);
    shadow->setBlurRadius(24);
    shadow->setColor(QColor(0, 0, 0, 90));
    shadow->setOffset(0, 6);
    setGraphicsEffect(shadow);
}

// ── sendInput —— 发送用户输入 ————————————————————————————————————
void ChatWindow::sendInput()
{
    const QString msg = m_input.text().trimmed();
    if (msg.isEmpty()) return;

    appendMessage(QStringLiteral("你"), msg);
    emit messageSent(msg);
    m_input.clear();
}

// ── appendMessage —— 添加消息（支持流式增量更新）—————————————————
void ChatWindow::appendMessage(const QString &sender, const QString &text, bool isStreaming)
{
    bool isAI = (sender == m_petName || sender == QStringLiteral("小咪"));

    // ── 流式模式：累积文本并在原位置替换 ——————————————————
    if (isAI && isStreaming) {
        m_currentStream += text;

        QTextCursor cursor(m_chatLog.document());
        cursor.beginEditBlock();

        if (m_streamingActive && m_streamAnchor >= 0) {
            // 回到流式锚点，删除之前累积的内容
            cursor.setPosition(m_streamAnchor);
            cursor.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
            cursor.removeSelectedText();
        } else {
            // 锚定到文档末尾（用户问题气泡之后）
            cursor.movePosition(QTextCursor::End);
            m_streamAnchor = cursor.position();
        }

        m_streamingActive = true;

        QString mdHtml = MarkdownParser::toHtml(m_currentStream);
        insertBubble(sender, mdHtml);

        cursor.endEditBlock();

        QScrollBar *sb = m_chatLog.verticalScrollBar();
        if (sb) sb->setValue(sb->maximum());
        return;
    }

    // ── 普通消息 ——————————————————————————————————————————
    // 发送者变更时插入 Q&A 分隔线
    if (!m_lastSender.isEmpty() && m_lastSender != sender) {
        QTextCursor cursor(m_chatLog.document());
        cursor.movePosition(QTextCursor::End);
        cursor.insertHtml(QStringLiteral(
            "<div style='text-align:center;margin:8px 0 4px 0;'>"
            "  <span style='display:inline-block;width:60%;height:1px;"
            "        background:#E8DFDA;'></span>"
            "</div>"));
    }
    m_lastSender = sender;

    QString content;
    if (isAI)
        content = MarkdownParser::toHtml(text);
    else
        content = text.toHtmlEscaped().replace(QStringLiteral("\n"), QStringLiteral("<br>"));

    insertBubble(sender, content);

    QScrollBar *sb = m_chatLog.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

// ── insertBubble —— 插入一个对话气泡 ——————————————————————————————
void ChatWindow::insertBubble(const QString &sender, const QString &htmlContent)
{
    bool isAI = (sender == m_petName || sender == QStringLiteral("小咪"));

    QString timeStr = QTime::currentTime().toString(QStringLiteral("HH:mm"));
    QString senderLabel = isAI ? QStringLiteral("小咪") : QStringLiteral("你");
    QString avatarBg = isAI ? QStringLiteral("#E91E63") : QStringLiteral("#1976D2");
    QString bgColor = isAI ? QStringLiteral("#FCE4EC") : QStringLiteral("#E3F2FD");
    QString textColor = isAI ? QStringLiteral("#333") : QStringLiteral("#1565C0");
    QString align = isAI ? QStringLiteral("left") : QStringLiteral("right");
    QString maxWidth = isAI ? QStringLiteral("82%") : QStringLiteral("72%");
    QString margin = isAI
        ? QStringLiteral("margin:3px 48px 3px 0;")
        : QStringLiteral("margin:3px 0 3px 48px;");

    QTextCursor cursor(m_chatLog.document());
    cursor.movePosition(QTextCursor::End);

    // 头像圆点 + 发送者标签 + 时间 + 气泡内容
    cursor.insertHtml(QStringLiteral(
        "<div style='%1'>"
        "  <span style='display:inline-block;width:8px;height:8px;"
        "        background:%2;border-radius:4px;vertical-align:middle;'></span>"
        "  <span style='color:#888;font-size:10px;font-weight:bold;vertical-align:middle;'>"
        "    &nbsp;%3</span>"
        "  <span style='color:#bbb;font-size:9px;margin-left:6px;'>%4</span>"
        "  <div style='display:inline-block;background:%5;border-radius:14px;"
        "       padding:8px 12px;margin-top:2px;"
        "       color:%6;font-size:13px;word-wrap:break-word;"
        "       line-height:1.5;'>"
        "    %7"
        "  </div>"
        "</div>")
        .arg(margin,
             avatarBg,
             senderLabel,
             timeStr,
             bgColor,
             textColor,
             htmlContent));
}

// ── finishStreaming —— 结束流式输出，替换为最终 Markdown 渲染 —————
void ChatWindow::finishStreaming()
{
    if (m_streamingActive) {
        QString finalHtml = MarkdownParser::toHtml(m_currentStream);

        QTextCursor cursor(m_chatLog.document());
        cursor.beginEditBlock();

        if (m_streamAnchor >= 0) {
            cursor.setPosition(m_streamAnchor);
            cursor.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
            cursor.removeSelectedText();
        }

        insertBubble(m_petName.isEmpty() ? QStringLiteral("小咪") : m_petName, finalHtml);
        cursor.endEditBlock();
    }
    m_currentStream.clear();
    m_streamingActive = false;
    m_streamAnchor = -1;
}

void ChatWindow::setPetName(const QString &name)
{
    m_petName = name;
}

// ── 事件重载 ————————————————————————————————————————————————————————

void ChatWindow::closeEvent(QCloseEvent *event)
{
    event->ignore();
    hide();
}

void ChatWindow::keyPressEvent(QKeyEvent *event)
{
    if (event->key() == Qt::Key_Escape) {
        hide();
        return;
    }
    QWidget::keyPressEvent(event);
}

void ChatWindow::mousePressEvent(QMouseEvent *event)
{
    // 标题栏区域可拖拽
    if (event->button() == Qt::LeftButton) {
        QPoint p = event->pos();
        QRect titleRect = m_titleBar.geometry();
        if (p.y() < titleRect.bottom() + 4) {
            m_dragPos = event->globalPosition().toPoint() - frameGeometry().topLeft();
        }
    }
    QWidget::mousePressEvent(event);
}

void ChatWindow::mouseMoveEvent(QMouseEvent *event)
{
    if (!m_dragPos.isNull() && (event->buttons() & Qt::LeftButton)) {
        move(event->globalPosition().toPoint() - m_dragPos);
    }
    QWidget::mouseMoveEvent(event);
}
