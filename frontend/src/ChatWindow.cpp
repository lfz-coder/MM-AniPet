#include "ChatWindow.h"
#include "MarkdownParser.h"
#include "ThemeConstants.h"
#include <QBoxLayout>
#include <QGraphicsDropShadowEffect>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QScrollBar>
#include <QTime>

// ── 本地 QSS 片段（引用 Theme token） ──────────────────────────
static QString chatLogStyle() {
    return QStringLiteral(
        "QTextEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:8px;font-size:%4px;color:%5;}"
        "QScrollBar:vertical{width:5px;background:transparent;border:none;margin:3px 0;}"
        "QScrollBar::handle:vertical{background:%6;border-radius:3px;min-height:20px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
    ).arg(Theme::kBgCard, Theme::kBorder)
     .arg(Theme::kRadiusLg)
     .arg(Theme::kFontBody)
     .arg(Theme::kTextPrimary, Theme::kTextMuted);
}

static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:7px 12px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder)
     .arg(Theme::kRadiusPill)
     .arg(Theme::kFontBody)
     .arg(Theme::kTextPrimary, Theme::kAccent);
}

static QString sendBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:7px 16px;"
        "font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent)
     .arg(Theme::kRadiusPill)
     .arg(Theme::kFontBody)
     .arg(Theme::kAccentHover);
}

ChatWindow::ChatWindow(QWidget *parent) : QWidget(parent)
{
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(Theme::kSpacingSm, Theme::kSpacingSm,
                            Theme::kSpacingSm, Theme::kSpacingSm - 2);
    lay->setSpacing(Theme::kSpacingSm - 2);

    // 对话区 + 阴影
    m_chatLog.setReadOnly(true);
    m_chatLog.setStyleSheet(chatLogStyle());
    m_chatLog.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_chatLog.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);

    m_shadow = new QGraphicsDropShadowEffect(this);
    m_shadow->setBlurRadius(Theme::kShadow1Blur);
    m_shadow->setOffset(0, Theme::kShadow1Offset);
    m_shadow->setColor(QColor(0, 0, 0, Theme::kShadowAlpha));
    m_chatLog.setGraphicsEffect(m_shadow);

    lay->addWidget(&m_chatLog, 1);

    // 审批栏
    m_approvalBar.setContentsMargins(0, 0, 0, 0);
    auto *ab = new QHBoxLayout(&m_approvalBar);
    ab->setContentsMargins(0, 0, 0, 0);
    m_approvalLabel.setStyleSheet(
        QStringLiteral("background:%1;border-radius:%2px;padding:5px 10px;"
                       "font-size:%3px;color:%4;")
        .arg(Theme::kBgHover, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption)
        .arg(Theme::kTextSecondary));
    m_approvalLabel.setWordWrap(true);
    m_approveBtn.setText(QStringLiteral("✓ 批准"));
    m_approveBtn.setStyleSheet(
        QStringLiteral("QPushButton{background:%1;color:white;border:none;"
                       "border-radius:%2px;padding:5px 12px;font-size:%3px;font-weight:bold;}"
                       "QPushButton:hover{background:#4CAF50;}")
        .arg(Theme::kSuccess, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption));
    m_approveBtn.setCursor(Qt::PointingHandCursor);
    m_rejectBtn.setText(QStringLiteral("✗ 拒绝"));
    m_rejectBtn.setStyleSheet(
        QStringLiteral("QPushButton{background:%1;color:white;border:none;"
                       "border-radius:%2px;padding:5px 12px;font-size:%3px;font-weight:bold;}"
                       "QPushButton:hover{background:#D32F2F;}")
        .arg(Theme::kDanger, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption));
    m_rejectBtn.setCursor(Qt::PointingHandCursor);
    ab->addWidget(&m_approvalLabel, 1);
    ab->addWidget(&m_approveBtn);
    ab->addWidget(&m_rejectBtn);
    m_approvalBar.hide();
    lay->addWidget(&m_approvalBar);

    connect(&m_approveBtn, &QPushButton::clicked, this, [this]() {
        emit approvalApproved(m_pendingApprovalId); clearApproval(); });
    connect(&m_rejectBtn, &QPushButton::clicked, this, [this]() {
        emit approvalRejected(m_pendingApprovalId); clearApproval(); });

    // 输入行
    auto *ir = new QHBoxLayout;
    ir->setSpacing(Theme::kSpacingSm - 2);
    m_input.setPlaceholderText(QStringLiteral("想说点什么…"));
    m_input.setStyleSheet(inputStyle());
    m_input.setFixedHeight(34);
    ir->addWidget(&m_input, 1);
    m_sendBtn.setText(QStringLiteral("发送"));
    m_sendBtn.setStyleSheet(sendBtnStyle());
    m_sendBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_sendBtn, &QPushButton::clicked, this, &ChatWindow::sendInput);
    ir->addWidget(&m_sendBtn);
    lay->addLayout(ir);

    connect(&m_input, &QLineEdit::returnPressed, this, &ChatWindow::sendInput);
}

void ChatWindow::appendProgress(const QString &icon, const QString &text,
                                 const QString &color)
{
    QString bg;
    if (color == QStringLiteral("#aaa"))
        bg = Theme::kBgPrimary;
    else if (color == QStringLiteral("#ffc107"))
        bg = Theme::kBgHover;
    else if (color == QStringLiteral("#28a745"))
        bg = QStringLiteral("#E8F5E9");
    else if (color == QStringLiteral("#dc3545"))
        bg = QStringLiteral("#FFEBEE");
    else if (color == QStringLiteral("#e91e63"))
        bg = Theme::kAccentSoft;
    else
        bg = Theme::kBgPrimary;

    QTextCursor c(m_chatLog.document());
    c.movePosition(QTextCursor::End);
    c.insertHtml(QStringLiteral(
        "<div style='margin:2px 0;padding:4px 10px;background:%1;"
        "border-radius:%2px;font-size:%3px;color:%4;'>"
        "<b>%5</b> %6</div>")
        .arg(bg, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption)
        .arg(Theme::kTextSecondary, icon, text.toHtmlEscaped()));
    QScrollBar *sb = m_chatLog.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

void ChatWindow::showApproval(const QString &id, const QString &tool,
                               const QString &params)
{
    m_pendingApprovalId = id;
    m_approvalLabel.setText(
        QStringLiteral("⚠ 需要批准: %1  %2").arg(tool, params.left(80)));
    m_approvalBar.show();
    appendProgress(QStringLiteral("⏳"),
                   QStringLiteral("等待批准: %1").arg(tool),
                   QStringLiteral("#ffc107"));
}

void ChatWindow::clearApproval()
{
    m_pendingApprovalId.clear();
    m_approvalBar.hide();
}

void ChatWindow::sendInput()
{
    QString m = m_input.text().trimmed();
    if (m.isEmpty()) return;
    appendMessage(QStringLiteral("你"), m);
    emit messageSent(m);
    m_input.clear();
}

void ChatWindow::appendMessage(const QString &s, const QString &t, bool stream)
{
    bool ai = (s == m_petName || s == QStringLiteral("小咪"));
    if (ai && stream) {
        m_currentStream += t;
        QTextCursor c(m_chatLog.document());
        c.beginEditBlock();
        if (m_streamingActive && m_streamAnchor >= 0) {
            c.setPosition(m_streamAnchor);
            c.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
            c.removeSelectedText();
        } else {
            c.movePosition(QTextCursor::End);
            m_streamAnchor = c.position();
        }
        m_streamingActive = true;
        insertBubble(s, MarkdownParser::toHtml(m_currentStream));
        c.endEditBlock();
        QScrollBar *sb = m_chatLog.verticalScrollBar();
        if (sb) sb->setValue(sb->maximum());
        return;
    }
    if (!m_lastSender.isEmpty() && m_lastSender != s) {
        QTextCursor c(m_chatLog.document());
        c.movePosition(QTextCursor::End);
        c.insertHtml(QStringLiteral(
            "<div style='text-align:center;margin:4px 0 2px;'>"
            "<span style='display:inline-block;width:50%%;height:1px;"
            "background:%1;'></span></div>")
            .arg(Theme::kBorder));
    }
    m_lastSender = s;
    insertBubble(s, ai ? MarkdownParser::toHtml(t)
                       : t.toHtmlEscaped().replace("\n", "<br>"));
    QScrollBar *sb = m_chatLog.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

void ChatWindow::insertBubble(const QString &s, const QString &html)
{
    bool ai = (s == m_petName || s == QStringLiteral("小咪"));
    QString tm = QTime::currentTime().toString("HH:mm");
    QString lb = ai ? (m_petName.isEmpty() ? QStringLiteral("小咪") : m_petName)
                    : QStringLiteral("你");
    QTextCursor c(m_chatLog.document());
    c.movePosition(QTextCursor::End);
    if (ai) {
        c.insertHtml(QStringLiteral(
            "<div style='margin:2px 36px 2px 0;'>"
            "<span style='display:inline-block;width:7px;height:7px;"
            "background:%1;border-radius:4px;vertical-align:middle;'></span>"
            "<span style='color:%2;font-size:%3px;font-weight:bold;"
            "vertical-align:middle;'>&nbsp;%4</span>"
            "<span style='color:%5;font-size:%6px;margin-left:4px;'>%7</span>"
            "<div style='background:%8;border-radius:%9px;padding:6px 10px;"
            "margin-top:2px;color:%10;font-size:%11px;line-height:1.5;'>%12</div>"
            "</div>")
            .arg(Theme::kAccent,
                 Theme::kTextMuted,
                 QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted,
                 QString::number(Theme::kFontCaption - 2),
                 tm,
                 Theme::kAccentSoft,
                 QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary,
                 QString::number(Theme::kFontBody),
                 html));
    } else {
        c.insertHtml(QStringLiteral(
            "<div style='margin:2px 0 2px 36px;'>"
            "<span style='display:inline-block;width:7px;height:7px;"
            "background:%1;border-radius:4px;vertical-align:middle;'></span>"
            "<span style='color:%2;font-size:%3px;font-weight:bold;"
            "vertical-align:middle;'>&nbsp;%4</span>"
            "<span style='color:%5;font-size:%6px;margin-left:4px;'>%7</span>"
            "<div style='background:%8;border-radius:%9px;padding:6px 10px;"
            "margin-top:2px;color:%10;font-size:%11px;line-height:1.5;'>%12</div>"
            "</div>")
            .arg(Theme::kTextSecondary,
                 Theme::kTextMuted,
                 QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted,
                 QString::number(Theme::kFontCaption - 2),
                 tm,
                 Theme::kBgHover,
                 QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary,
                 QString::number(Theme::kFontBody),
                 html));
    }
}

void ChatWindow::finishStreaming()
{
    if (!m_streamingActive) return;
    QTextCursor c(m_chatLog.document());
    c.beginEditBlock();
    if (m_streamAnchor >= 0) {
        c.setPosition(m_streamAnchor);
        c.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
        c.removeSelectedText();
    }
    insertBubble(m_petName.isEmpty() ? QStringLiteral("小咪") : m_petName,
                 MarkdownParser::toHtml(m_currentStream));
    c.endEditBlock();
    m_currentStream.clear();
    m_streamingActive = false;
    m_streamAnchor = -1;
    // FIX: reset m_lastSender so next message separator logic is correct
    m_lastSender.clear();
}

void ChatWindow::setPetName(const QString &n) { m_petName = n; }
void ChatWindow::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void ChatWindow::keyPressEvent(QKeyEvent *e)
{
    if (e->key() == Qt::Key_Escape) hide();
    else QWidget::keyPressEvent(e);
}
void ChatWindow::mousePressEvent(QMouseEvent *e)
{
    if (e->button() == Qt::LeftButton && e->pos().y() < 28)
        m_dragPos = e->globalPosition().toPoint() - frameGeometry().topLeft();
    QWidget::mousePressEvent(e);
}
void ChatWindow::mouseMoveEvent(QMouseEvent *e)
{
    if (!m_dragPos.isNull() && (e->buttons() & Qt::LeftButton))
        move(e->globalPosition().toPoint() - m_dragPos);
    QWidget::mouseMoveEvent(e);
}
