/**
 * @file    ControlPanel.h
 * @brief   统一控制面板 —— 横向边栏 + 内容区 + 可拖拽标题栏
 */

#pragma once

#include <QWidget>
#include <QStackedWidget>
#include <QPushButton>
#include <QLabel>
#include <QList>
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
    void mousePressEvent(QMouseEvent *e) override;
    void mouseMoveEvent(QMouseEvent *e) override;

private:
    void switchPage(int index);
    void highlightButton(int index);
    QPushButton *makeNavBtn(const QString &icon, const QString &label);

    // ── 标题栏 ──────────────────────────────
    QWidget m_titleBar;
    QLabel m_titleLabel;
    QPushButton m_closeBtn;

    // ── 边栏导航 ────────────────────────────
    QWidget m_sidebar;
    QList<QPushButton *> m_navBtns;

    // ── 内容区 ──────────────────────────────
    QStackedWidget m_stack;
    ChatWindow m_chat;
    SettingsDialog m_settings;
    KnowledgeWindow m_knowledge;

    // ── 拖拽 ────────────────────────────────
    QPoint m_dragPos;
    int m_currentIndex = 0;
};
