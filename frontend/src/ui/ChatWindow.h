#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QComboBox>
#include <QGraphicsDropShadowEffect>

class ChatWindow : public QWidget
{
    Q_OBJECT

public:
    explicit ChatWindow(QWidget *parent = nullptr);

    void appendMessage(const QString &sender, const QString &text, bool isStreaming = false);
    void finishStreaming();
    void setPetName(const QString &name);
    void clearChat();

    /// Agent 思考步骤
    void appendThinking(const QString &icon, const QString &text, const QString &color = QStringLiteral("#FF8A65"));
    void finishThinking();
    void showApproval(const QString &approvalId, const QString &tool, const QString &params);
    void clearApproval();

    /// 会话管理
    void setConversationList(const QStringList &titles, int currentIndex);
    void setConversationTitle(const QString &title);

signals:
    void messageSent(const QString &message);
    void approvalApproved(const QString &approvalId);
    void approvalRejected(const QString &approvalId);
    void newConversationRequested();
    void switchConversationRequested(int index);

protected:
    void closeEvent(QCloseEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;

private:
    void sendInput();
    void insertBubble(const QString &sender, const QString &htmlContent);

    // ── 会话管理栏 ─────────────────────────────────
    QWidget m_convBar;
    QLabel m_convTitle;
    QPushButton m_newConvBtn;
    QComboBox m_convCombo;

    QTextEdit m_chatLog;

    // ── 琥珀色思考面板 ──────────────────────────────
    QWidget m_thinkingPanel;
    QLabel m_thinkingTitle;
    QTextEdit m_thinkingLog;
    bool m_thinkingVisible = false;

    QLineEdit m_input;
    QPushButton m_sendBtn;

    // 审批栏
    QWidget m_approvalBar;
    QLabel m_approvalLabel;
    QPushButton m_approveBtn;
    QPushButton m_rejectBtn;
    QString m_pendingApprovalId;

    // 流式状态
    QString m_currentStream;
    bool m_streamingActive = false;
    int m_streamAnchor = -1;
    QString m_petName;
    QString m_lastSender;

    QGraphicsDropShadowEffect *m_shadow;
    QPoint m_dragPos;
};
