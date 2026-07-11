/**
 * @file    ControlPanel.cpp — 横向边栏控制面板（纯色，可拖拽标题栏）
 */
#include "ControlPanel.h"
#include "util/ThemeConstants.h"
#include <QCloseEvent>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QVBoxLayout>

ControlPanel::ControlPanel(QWidget *parent)
    : QWidget(parent, Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint | Qt::Window)
{
    setAttribute(Qt::WA_DeleteOnClose, false);
    // 纯色实底窗口，不使用透明和圆角遮罩
    resize(780, 620);
    setMinimumSize(600, 480);
    setWindowTitle(QStringLiteral("小咪"));
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));

    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(0, 0, 0, 0);
    outer->setSpacing(0);

    // ═══════════════════════════════════════════════════════════
    // 标题栏（拖拽手柄）
    // ═══════════════════════════════════════════════════════════
    m_titleBar.setFixedHeight(38);
    m_titleBar.setStyleSheet(
        QStringLiteral("background:%1;border-bottom:1px solid %2;")
        .arg(Theme::kBgPrimary, Theme::kBorder));
    auto *titleRow = new QHBoxLayout(&m_titleBar);
    titleRow->setContentsMargins(14, 0, 8, 0);
    m_titleLabel.setText(QStringLiteral("小咪 · 控制面板"));
    m_titleLabel.setStyleSheet(
        QStringLiteral("QLabel{font-size:%1px;font-weight:bold;color:%2;background:transparent;}")
        .arg(QString::number(Theme::kFontH2), Theme::kAccent));
    titleRow->addWidget(&m_titleLabel);
    titleRow->addStretch();
    m_closeBtn.setText(QStringLiteral("✕"));
    m_closeBtn.setFixedSize(28, 28);
    m_closeBtn.setCursor(Qt::PointingHandCursor);
    m_closeBtn.setStyleSheet(
        QStringLiteral("QPushButton{background:transparent;border:none;font-size:16px;color:%1;}"
                       "QPushButton:hover{background:%2;border-radius:%3px;color:%4;}")
        .arg(Theme::kTextMuted, Theme::kBgHover,
             QString::number(Theme::kRadiusSm), Theme::kAccent));
    connect(&m_closeBtn, &QPushButton::clicked, this, &QWidget::hide);
    titleRow->addWidget(&m_closeBtn);
    outer->addWidget(&m_titleBar);

    // ═══════════════════════════════════════════════════════════
    // Body: 左边栏 + 右侧内容区
    // ═══════════════════════════════════════════════════════════
    auto *body = new QHBoxLayout;
    body->setContentsMargins(0, 0, 0, 0);
    body->setSpacing(0);

    // ── 左侧导航栏 ──────────────────────────────────────────
    m_sidebar.setFixedWidth(72);
    m_sidebar.setStyleSheet(
        QStringLiteral("background:%1;border-right:1px solid %2;")
        .arg(Theme::kBgPrimary, Theme::kBorder));
    auto *sideLayout = new QVBoxLayout(&m_sidebar);
    sideLayout->setContentsMargins(8, 14, 8, 14);
    sideLayout->setSpacing(6);

    m_navBtns.clear();

    auto *chatBtn = makeNavBtn(QStringLiteral("💬"), QStringLiteral("对话"));
    auto *settingsBtn = makeNavBtn(QStringLiteral("⚙"), QStringLiteral("设置"));
    auto *knowledgeBtn = makeNavBtn(QStringLiteral("📚"), QStringLiteral("知识"));

    m_navBtns << chatBtn << settingsBtn << knowledgeBtn;

    connect(chatBtn, &QPushButton::clicked, this, [this]() { switchPage(0); });
    connect(settingsBtn, &QPushButton::clicked, this, [this]() { switchPage(1); });
    connect(knowledgeBtn, &QPushButton::clicked, this, [this]() { switchPage(2); });

    sideLayout->addWidget(chatBtn);
    sideLayout->addWidget(settingsBtn);
    sideLayout->addWidget(knowledgeBtn);
    sideLayout->addStretch();

    body->addWidget(&m_sidebar);

    // ── 右侧内容区（QStackedWidget 切换）────────────────────
    m_stack.addWidget(&m_chat);      // 0
    m_stack.addWidget(&m_settings);   // 1
    m_stack.addWidget(&m_knowledge);  // 2
    m_stack.setStyleSheet(QStringLiteral("background:transparent;"));
    body->addWidget(&m_stack, 1);

    outer->addLayout(body, 1);

    // 默认选中对话
    switchPage(0);
}

// ── 创建导航按钮 ──────────────────────────────────────────────
QPushButton *ControlPanel::makeNavBtn(const QString &icon, const QString &label)
{
    auto *btn = new QPushButton(icon + QStringLiteral("\n") + label, &m_sidebar);
    btn->setFixedSize(58, 54);
    btn->setCursor(Qt::PointingHandCursor);
    btn->setCheckable(true);
    btn->setStyleSheet(
        QStringLiteral(
            "QPushButton{background:transparent;border:none;border-radius:%1px;"
            "font-size:%2px;color:%3;padding:4px;}"
            "QPushButton:hover{background:%4;}"
            "QPushButton:checked{background:%5;color:%6;font-weight:bold;}"
        ).arg(QString::number(Theme::kRadiusMd),
              QString::number(Theme::kFontCaption),
              Theme::kTextMuted,
              Theme::kBgHover,
              Theme::kAccentSoft,
              Theme::kAccent));
    return btn;
}

// ── 页面切换 ──────────────────────────────────────────────────
void ControlPanel::switchPage(int index)
{
    m_currentIndex = index;
    m_stack.setCurrentIndex(index);
    highlightButton(index);
}

void ControlPanel::highlightButton(int index)
{
    for (int i = 0; i < m_navBtns.size(); ++i)
        m_navBtns[i]->setChecked(i == index);
}

void ControlPanel::showTab(int index)
{
    switchPage(index);
    if (!isVisible()) show();
}

// ── 窗口事件 ──────────────────────────────────────────────────
void ControlPanel::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void ControlPanel::keyPressEvent(QKeyEvent *e)
{
    if (e->key() == Qt::Key_Escape) { hide(); return; }
    QWidget::keyPressEvent(e);
}

void ControlPanel::mousePressEvent(QMouseEvent *e)
{
    // 仅标题栏区域可拖拽
    if (e->button() == Qt::LeftButton && e->pos().y() < m_titleBar.height())
        m_dragPos = e->globalPosition().toPoint() - frameGeometry().topLeft();
    QWidget::mousePressEvent(e);
}

void ControlPanel::mouseMoveEvent(QMouseEvent *e)
{
    if (!m_dragPos.isNull() && (e->buttons() & Qt::LeftButton))
        move(e->globalPosition().toPoint() - m_dragPos);
    QWidget::mouseMoveEvent(e);
}
