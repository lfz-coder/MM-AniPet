/**
 * @file    AgentPanel.h
 * @brief   Agent 任务面板 —— AI 任务执行与审批界面
 * @details
 * 提供一个与 AI Agent 交互的控制面板：
 * - 输入自然语言任务描述
 * - 实时显示 Agent 执行进度（思考→执行→完成）
 * - 审批栏：对敏感操作（文件删除、网络请求等）进行人工批准/拒绝
 * - 无边框可拖拽窗口
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QScrollBar>
#include <QGraphicsDropShadowEffect>
#include <QNetworkAccessManager>
#include <QNetworkRequest>
#include <QNetworkReply>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QKeyEvent>

/**
 * @class AgentPanel
 * @brief AI Agent 任务交互面板
 *
 * 提供任务输入、进度显示和操作审批的完整界面。
 */
class AgentPanel : public QWidget
{
    Q_OBJECT

public:
    explicit AgentPanel(QWidget *parent = nullptr);

    /// 添加一条进度日志（图标 + 文字 + 颜色）
    void appendProgress(const QString &icon, const QString &text,
                        const QString &color = "#e0e0e0");
    /// 显示操作审批栏
    void showApproval(const QString &approvalId, const QString &tool,
                      const QString &params);
    /// 清除审批栏
    void clearApproval();

signals:
    void taskSubmitted(const QString &task);            ///< 用户提交任务
    void approvalApproved(const QString &approvalId);    ///< 用户批准操作
    void approvalRejected(const QString &approvalId);    ///< 用户拒绝操作

private:
    void sendTask();  ///< 发送当前任务

    // —— UI 组件 ————————————————————————————————————————————
    QTextEdit m_log;                ///< 进度日志（只读）
    QLineEdit m_input;              ///< 任务输入框
    QPushButton m_sendBtn;          ///< 执行按钮
    QPushButton m_closeBtn;         ///< 关闭按钮
    QWidget m_approvalBar;          ///< 审批栏容器
    QLabel m_approvalLabel;         ///< 审批信息标签
    QPushButton m_approveBtn;       ///< 批准按钮
    QPushButton m_rejectBtn;        ///< 拒绝按钮
    QString m_pendingApprovalId;    ///< 待审批操作的 ID

    // —— 拖拽 ——————————————————————————————————————————————
    bool m_dragging = false;        ///< 是否正在拖拽
    QPoint m_dragOffset;            ///< 拖拽偏移量

protected:
    void closeEvent(QCloseEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;
    void mouseReleaseEvent(QMouseEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
};
