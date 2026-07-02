#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QGraphicsDropShadowEffect>

class ChatWindow : public QWidget
{
    Q_OBJECT

public:
    explicit ChatWindow(QWidget *parent = nullptr);

    void appendMessage(const QString &sender, const QString &text, bool isStreaming = false);
    void finishStreaming();
    void setPetName(const QString &name);

    /// Agent 事件 → 插入聊天流（思考/工具调用/完成/错误）
    void appendProgress(const QString &icon, const QString &text, const QString &color = "#aaa");
    /// 审批请求 → 展开底部审批栏
    void showApproval(const QString &approvalId, const QString &tool, const QString &params);
    void clearApproval();

signals:
    void messageSent(const QString &message);
    void approvalApproved(const QString &approvalId);
    void approvalRejected(const QString &approvalId);

protected:
    void closeEvent(QCloseEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;

private:
    void sendInput();
    void insertBubble(const QString &sender, const QString &htmlContent);

    QTextEdit m_chatLog;          // 对话区（含 Agent 进度）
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

    QGraphicsDropShadowEffect *m_shadow;  ///< 对话区卡片阴影

    QPoint m_dragPos;
};
