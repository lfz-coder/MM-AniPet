/**
 * @file    ControlPanel.h
 * @brief   统一控制面板 —— 对话 + 设置 + 知识库 三合一标签页窗口
 */

#pragma once

#include <QWidget>
#include <QTabWidget>
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>
#include "ChatWindow.h"
#include "SettingsDialog.h"
#include "KnowledgeWindow.h"

class ControlPanel : public QWidget
{
    Q_OBJECT

public:
    explicit ControlPanel(QWidget *parent = nullptr);

    ChatWindow *chat()       { return &m_chat; }
    SettingsDialog *settings() { return &m_settings; }
    KnowledgeWindow *knowledge() { return &m_knowledge; }
    void showTab(int index);

protected:
    void closeEvent(QCloseEvent *e) override;
    void keyPressEvent(QKeyEvent *e) override;

private:
    QTabWidget m_tabs;
    ChatWindow m_chat;
    SettingsDialog m_settings;
    KnowledgeWindow m_knowledge;
    QGraphicsOpacityEffect m_opacityEffect;  ///< 淡入淡出效果
    QPropertyAnimation m_fadeAnim;           ///< 透明度动画
};
