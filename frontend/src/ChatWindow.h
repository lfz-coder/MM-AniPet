/**
 * @file    ChatWindow.h
 * @brief   对话窗口 —— Markdown 渲染的 AI 聊天界面
 * @details
 * 提供与 AI 宠物的对话交互界面：
 * - 支持流式 Markdown 渲染（逐 token 更新）
 * - 无边框窗口，可拖拽移动
 * - Q&A 气泡样式（用户/AI 左右分侧）
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QLabel>
#include <QPushButton>

/**
 * @class ChatWindow
 * @brief AI 对话聊天窗口
 *
 * 提供 Markdown 渲染的对话界面，支持流式输出、
 * 用户/AI 气泡分离、自定义滚动条样式。
 */
class ChatWindow : public QWidget
{
    Q_OBJECT

public:
    explicit ChatWindow(QWidget *parent = nullptr);

    /// 添加一条消息到对话日志（支持流式增量）
    void appendMessage(const QString &sender, const QString &text, bool isStreaming = false);
    /// 结束当前流式消息
    void finishStreaming();
    /// 设置宠物名称（用于气泡显示）
    void setPetName(const QString &name);

signals:
    void messageSent(const QString &message);  ///< 用户发送消息

protected:
    void closeEvent(QCloseEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;

private:
    /// 发送输入框内容
    void sendInput();
    /// 插入一个对话气泡
    void insertBubble(const QString &sender, const QString &htmlContent);

    // —— UI 组件 ————————————————————————————————————————————
    QWidget m_titleBar;             ///< 标题栏
    QLabel m_titleLabel;            ///< 标题文字
    QPushButton m_closeBtn;         ///< 关闭按钮
    QTextEdit m_chatLog;            ///< 对话日志区域
    QLineEdit m_input;              ///< 消息输入框
    QPushButton m_sendBtn;          ///< 发送按钮

    // —— 流式状态 ——————————————————————————————————————————
    QString m_currentStream;        ///< 当前流式累积文本
    bool m_streamingActive = false; ///< 是否正在流式输出
    int m_streamAnchor = -1;        ///< 流式锚点（文档位置）
    QString m_petName;              ///< 宠物名称
    QString m_lastSender;           ///< 上一条消息的发送者（用于 Q&A 分隔）

    // —— 拖拽 ——————————————————————————————————————————————
    QPoint m_dragPos;               ///< 窗口拖拽起始位置
};
