/**
 * @file    ControlPanel.cpp — 统一控制面板（Cream Latte 风格，带淡入动画）
 */
#include "ControlPanel.h"
#include "ThemeConstants.h"
#include <QCloseEvent>
#include <QGraphicsOpacityEffect>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QPainterPath>
#include <QPropertyAnimation>
#include <QVBoxLayout>

ControlPanel::ControlPanel(QWidget *parent)
    : QWidget(parent, Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::Window)
{
    setAttribute(Qt::WA_DeleteOnClose, false);
    setAttribute(Qt::WA_TranslucentBackground);
    resize(520, 620);
    setMinimumSize(420, 480);
    setWindowTitle(QStringLiteral("小咪"));

    // 圆角窗口遮罩
    QPainterPath path;
    path.addRoundedRect(rect(), Theme::kRadiusXl, Theme::kRadiusXl);
    setMask(path.toFillPolygon().toPolygon());

    // 淡入淡出效果
    m_opacityEffect.setOpacity(1.0);
    setGraphicsEffect(&m_opacityEffect);
    m_fadeAnim.setTargetObject(&m_opacityEffect);
    m_fadeAnim.setPropertyName("opacity");
    m_fadeAnim.setDuration(Theme::kAnimFadeIn);
    m_fadeAnim.setEasingCurve(QEasingCurve::OutCubic);

    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(0, 0, 0, 0);
    outer->setSpacing(0);

    // Tab 标签栏 — Cream Latte 风格
    m_tabs.setStyleSheet(
        QStringLiteral(
            "QTabWidget::pane{border:none;background:%1;"
            "border-bottom-left-radius:%2px;border-bottom-right-radius:%2px;}"
            "QTabBar::tab{"
            "padding:10px 22px;font-size:%3px;color:%4;"
            "background:transparent;border:none;margin-right:1px;"
            "}"
            "QTabBar::tab:selected{color:%5;background:%6;"
            "border-bottom:2px solid %5;font-weight:bold;}"
            "QTabBar::tab:hover{color:%5;background:%7;}"
        ).arg(Theme::kBgPrimary,
              QString::number(Theme::kRadiusXl))
         .arg(Theme::kFontBody)
         .arg(Theme::kTextMuted)
         .arg(Theme::kAccent)
         .arg(Theme::kBgPrimary)
         .arg(Theme::kAccentSoft));
    m_tabs.addTab(&m_chat, QStringLiteral("💬 对话"));
    m_tabs.addTab(&m_settings, QStringLiteral("⚙ 设置"));
    m_tabs.addTab(&m_knowledge, QStringLiteral("📚 知识库"));
    outer->addWidget(&m_tabs);
}

void ControlPanel::showTab(int index)
{
    m_tabs.setCurrentIndex(index);
    // 每次显示面板时播放淡入动画
    if (!isVisible()) {
        show();
        m_opacityEffect.setOpacity(0.0);
        m_fadeAnim.stop();
        m_fadeAnim.setStartValue(0.0);
        m_fadeAnim.setEndValue(1.0);
        m_fadeAnim.setDuration(Theme::kAnimFadeIn);
        m_fadeAnim.setEasingCurve(QEasingCurve::OutCubic);
        m_fadeAnim.start();
    }
}

void ControlPanel::closeEvent(QCloseEvent *e)
{
    e->ignore();
    // 淡出后隐藏
    m_fadeAnim.stop();
    m_fadeAnim.setStartValue(m_opacityEffect.opacity());
    m_fadeAnim.setEndValue(0.0);
    m_fadeAnim.setDuration(Theme::kAnimFadeOut);
    m_fadeAnim.setEasingCurve(QEasingCurve::InCubic);
    connect(&m_fadeAnim, &QPropertyAnimation::finished, this, &QWidget::hide);
    m_fadeAnim.start();
}

void ControlPanel::keyPressEvent(QKeyEvent *e)
{
    if (e->key() == Qt::Key_Escape) {
        closeEvent(nullptr);  // 触发淡出
        return;
    }
    QWidget::keyPressEvent(e);
}
