#include "ChatWindow.h"
#include "state/DataCenter.h"
#include "util/MarkdownParser.h"
#include "util/ThemeConstants.h"
#include <QJsonDocument>
#include <QJsonObject>
#include <QBoxLayout>
#include <QGraphicsDropShadowEffect>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QScrollBar>
#include <QTime>
#include <QTimer>

// ── 样式辅助 ——————————————————————————————————————————————————
static QString thinkingPanelStyle() {
    return QStringLiteral(
        "QWidget#thinkingPanel{"
        "background:%1;border:1px solid %2;border-radius:%3px;"
        "}"
    ).arg(QStringLiteral("#FFF8F0"), Theme::kAccent,
          QString::number(Theme::kRadiusMd));
}

static QString thinkingLogStyle() {
    return QStringLiteral(
        "QTextEdit{background:transparent;border:none;"
        "font-size:%1px;color:%2;padding:4px;}"
        "QScrollBar:vertical{width:4px;background:transparent;border:none;}"
        "QScrollBar::handle:vertical{background:%3;border-radius:2px;min-height:12px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
    ).arg(QString::number(Theme::kFontCaption))
     .arg(Theme::kTextSecondary, Theme::kAccent);
}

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

// ── 构造函数 ——————————————————————————————————————————————————
ChatWindow::ChatWindow(QWidget *parent) : QWidget(parent)
{
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(Theme::kSpacingSm, Theme::kSpacingSm,
                            Theme::kSpacingSm, Theme::kSpacingSm - 2);
    lay->setSpacing(Theme::kSpacingSm - 2);

    // ── 对话区 + 阴影 ──────────────────────────────────────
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

    // ── 会话管理栏 ─────────────────────────────────────
    m_convBar.setFixedHeight(30);
    m_convBar.setStyleSheet(QStringLiteral("background:transparent;"));
    auto *convRow = new QHBoxLayout(&m_convBar);
    convRow->setContentsMargins(0, 0, 0, 0);
    convRow->setSpacing(6);

    m_convTitle.setText(QStringLiteral("新对话"));
    m_convTitle.setStyleSheet(QStringLiteral(
        "QLabel{font-size:%1px;color:%2;font-weight:bold;background:transparent;padding:2px 6px;}")
        .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary));
    convRow->addWidget(&m_convTitle);

    m_convCombo.setFixedWidth(100);
    m_convCombo.setStyleSheet(QStringLiteral(
        "QComboBox{font-size:%1px;background:%2;border:1px solid %3;border-radius:%4px;"
        "padding:2px 6px;color:%5;}"
        "QComboBox::drop-down{border:none;width:18px;}")
        .arg(QString::number(Theme::kFontCaption), Theme::kBgCard,
             Theme::kBorder, QString::number(Theme::kRadiusSm), Theme::kTextSecondary));
    m_convCombo.setMaxVisibleItems(12);
    // ★ findFriend 模式：disconnect → connect → call
    connect(&m_convCombo, QOverload<int>::of(&QComboBox::currentIndexChanged),
            this, [this](int idx) {
        DataCenter *dc = DataCenter::instance();
        disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
        connect(dc, &DataCenter::conversationChanged, this,
                [this](const QString &, const QString &title) {
            setConversationTitle(title);
        });
        dc->switchConversationAsync(idx);
    });
    convRow->addWidget(&m_convCombo);

    m_newConvBtn.setText(QStringLiteral("＋ 新对话"));
    m_newConvBtn.setFixedHeight(24);
    m_newConvBtn.setCursor(Qt::PointingHandCursor);
    m_newConvBtn.setStyleSheet(QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;border-radius:%2px;"
        "padding:2px 10px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}")
        .arg(Theme::kAccent, QString::number(Theme::kRadiusPill),
             QString::number(Theme::kFontCaption), Theme::kAccentHover));
    connect(&m_newConvBtn, &QPushButton::clicked, this, [this]() {
        DataCenter *dc = DataCenter::instance();
        disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
        connect(dc, &DataCenter::conversationChanged, this,
                [this](const QString &, const QString &title) {
            setConversationTitle(title);
        });
        disconnect(dc, &DataCenter::conversationListUpdated, this, nullptr);
        connect(dc, &DataCenter::conversationListUpdated, this, [this]() {
            auto *dc2 = DataCenter::instance();
            setConversationList(dc2->conversationTitles(),
                                dc2->currentConversationIndex());
        });
        dc->newConversationAsync();
    });
    convRow->addWidget(&m_newConvBtn);

    lay->addWidget(&m_convBar);

    // ── 琥珀色思考面板 ────────────────────────────────────
    m_thinkingPanel.setObjectName(QStringLiteral("thinkingPanel"));
    m_thinkingPanel.setStyleSheet(thinkingPanelStyle());
    auto *tl = new QVBoxLayout(&m_thinkingPanel);
    tl->setContentsMargins(Theme::kSpacingSm, 4, Theme::kSpacingSm, 4);
    tl->setSpacing(2);

    m_thinkingTitle.setText(QStringLiteral("▎小咪的思考过程"));
    m_thinkingTitle.setStyleSheet(QStringLiteral(
        "QLabel{font-size:%1px;font-weight:bold;color:%2;background:transparent;padding:2px 4px;}")
        .arg(QString::number(Theme::kFontCaption + 1), Theme::kAccent));
    tl->addWidget(&m_thinkingTitle);

    m_thinkingLog.setReadOnly(true);
    m_thinkingLog.setStyleSheet(thinkingLogStyle());
    m_thinkingLog.setFixedHeight(160);
    m_thinkingLog.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_thinkingLog.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    tl->addWidget(&m_thinkingLog);

    m_thinkingPanel.hide();
    lay->addWidget(&m_thinkingPanel);

    // ── 审批栏 ────────────────────────────────────────────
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
        DataCenter::instance()->resumeRunAsync(true);
        clearApproval();
    });
    connect(&m_rejectBtn, &QPushButton::clicked, this, [this]() {
        DataCenter::instance()->resumeRunAsync(false);
        clearApproval();
    });

    // ── 输入行 ────────────────────────────────────────────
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

// ── 思考面板方法 ──────────────────────────────────────────────
void ChatWindow::appendThinking(const QString &icon, const QString &text,
                                 const QString &color)
{
    if (!m_thinkingVisible) {
        m_thinkingLog.clear();
        m_thinkingPanel.show();
        m_thinkingVisible = true;
    }
    // 琥珀色渐变背景行
    QTextCursor c(m_thinkingLog.document());
    c.movePosition(QTextCursor::End);
    c.insertHtml(QStringLiteral(
        "<div style='margin:1px 0;padding:3px 8px;"
        "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 %1,stop:1 transparent);"
        "border-left:2px solid %2;border-radius:2px;"
        "font-size:%3px;color:%4;'>"
        "<span style='color:%2;'>%5</span> %6</div>")
        .arg(QStringLiteral("#FFF0E0"), color,
             QString::number(Theme::kFontCaption - 1),
             Theme::kTextSecondary, icon, text.toHtmlEscaped()));
    QScrollBar *sb = m_thinkingLog.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

void ChatWindow::finishThinking()
{
    if (m_thinkingVisible) {
        QTextCursor c(m_thinkingLog.document());
        c.movePosition(QTextCursor::End);
        c.insertHtml(QStringLiteral(
            "<div style='margin:2px 0;padding:2px 8px;color:%1;font-size:%2px;'>"
            "✨ 思考完毕</div>")
            .arg(Theme::kAccent, QString::number(Theme::kFontCaption)));
        // 不再自动隐藏，保留本轮思考记录供查阅
    }
}

// ── 审批 ——————————————————————————————————————————————————————
void ChatWindow::showApproval(const QString &id, const QString &tool,
                               const QString &params)
{
    m_pendingApprovalId = id;
    m_approvalLabel.setText(
        QStringLiteral("⚠ 需要批准: %1  %2").arg(tool, params.left(80)));
    m_approvalBar.show();
    appendThinking(QStringLiteral("⏳"),
                   QStringLiteral("等待批准: %1").arg(tool),
                   Theme::kWarning);
}

void ChatWindow::clearApproval()
{
    m_pendingApprovalId.clear();
    m_approvalBar.hide();
}

// ── 消息发送 ——————————————————————————————————————————————————
void ChatWindow::sendInput()
{
    QString m = m_input.text().trimmed();
    if (m.isEmpty()) return;
    // 新一轮对话：清空上一轮的思考面板
    m_thinkingLog.clear();
    m_thinkingPanel.hide();
    m_thinkingVisible = false;
    appendMessage(QStringLiteral("你"), m);
    appendThinking(QStringLiteral("💭"), QStringLiteral("正在思考..."), Theme::kAccent);

    DataCenter *dc = DataCenter::instance();

    // ★ findFriend 模式：先 disconnect 旧连接，再 connect，再 call
    disconnect(dc, &DataCenter::chatTokenReceived, this, nullptr);
    connect(dc, &DataCenter::chatTokenReceived, this,
            [this](const QString &t) { appendMessage(m_petName, t, true); });
    disconnect(dc, &DataCenter::chatDone, this, nullptr);
    connect(dc, &DataCenter::chatDone, this,
            [this](const QString &) { finishThinking(); finishStreaming(); });
    disconnect(dc, &DataCenter::chatError, this, nullptr);
    connect(dc, &DataCenter::chatError, this,
            [this](const QString &e) { appendMessage(m_petName, e); });
    disconnect(dc, &DataCenter::agentEvent, this, nullptr);
    connect(dc, &DataCenter::agentEvent, this,
            [this](const QString &t, const QJsonObject &d) {
        if (t == QStringLiteral("agent_think"))
            appendThinking(QStringLiteral("🧠"),
                QStringLiteral("模型推理中..."), Theme::kAccent);
        else if (t == QStringLiteral("agent_executing"))
            appendThinking(QStringLiteral("🔧"),
                QStringLiteral("调用工具: %1").arg(d["tool"].toString()),
                Theme::kWarning);
        else if (t == QStringLiteral("agent_executed"))
            appendThinking(QStringLiteral("✅"),
                QStringLiteral("工具完成: %1")
                    .arg(d["result"].toString().left(80)),
                QStringLiteral("#66BB6A"));
        else if (t == QStringLiteral("agent_confirm_required"))
            showApproval(d["approval_id"].toString(),
                d["tool"].toString(),
                QJsonDocument(d["params"].toObject())
                    .toJson(QJsonDocument::Compact));
        else if (t == QStringLiteral("agent_done"))
            appendThinking(QStringLiteral("✨"),
                QStringLiteral("任务完成"), Theme::kAccent);
        else if (t == QStringLiteral("agent_error"))
            appendThinking(QStringLiteral("❌"),
                d["error"].toString(), Theme::kDanger);
        else if (t == QStringLiteral("agent_blocked"))
            appendThinking(QStringLiteral("🚫"),
                QStringLiteral("阻止: %1").arg(d["tool"].toString()),
                Theme::kDanger);
    });

    dc->sendChatMessageAsync(m);
    m_input.clear();
}

void ChatWindow::appendMessage(const QString &s, const QString &t, bool stream)
{
    bool ai = (s == m_petName || s == QStringLiteral("小咪"));
    if (ai && stream) {
        // 流式 token：每次是完整累积文本，直接替换
        m_currentStream = t;
        // 思考面板保留不隐藏，等下一轮对话时清空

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
                 Theme::kTextMuted, QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption - 2), tm,
                 Theme::kAccentSoft, QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary, QString::number(Theme::kFontBody), html));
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
                 Theme::kTextMuted, QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption - 2), tm,
                 Theme::kBgHover, QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary, QString::number(Theme::kFontBody), html));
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
    m_lastSender.clear();
}

void ChatWindow::setPetName(const QString &n) { m_petName = n; }

void ChatWindow::clearChat()
{
    m_chatLog.clear();
    m_thinkingLog.clear();
    m_thinkingPanel.hide();
    m_thinkingVisible = false;
    m_currentStream.clear();
    m_streamingActive = false;
    m_streamAnchor = -1;
    m_lastSender.clear();
}

void ChatWindow::setConversationList(const QStringList &titles, int currentIndex)
{
    m_convCombo.blockSignals(true);
    m_convCombo.clear();
    m_convCombo.addItems(titles);
    if (currentIndex >= 0 && currentIndex < titles.size())
        m_convCombo.setCurrentIndex(currentIndex);
    m_convCombo.blockSignals(false);
}

void ChatWindow::setConversationTitle(const QString &title)
{
    m_convTitle.setText(title);
}
void ChatWindow::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void ChatWindow::keyPressEvent(QKeyEvent *e)
{
    if (e->key() == Qt::Key_Escape) {
        if (parentWidget() && parentWidget()->parentWidget())
            parentWidget()->parentWidget()->hide();
        return;
    }
    QWidget::keyPressEvent(e);
}
void ChatWindow::mousePressEvent(QMouseEvent *e) { QWidget::mousePressEvent(e); }
void ChatWindow::mouseMoveEvent(QMouseEvent *e)  { QWidget::mouseMoveEvent(e); }
