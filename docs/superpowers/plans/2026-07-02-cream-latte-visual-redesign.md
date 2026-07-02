# MM-AniPet Cream Latte 视觉重设计 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 MM-AniPet Qt6 前端从硬编码粉色系重构为统一的 Cream Latte 暖奶油拿铁配色，修复 6 个逻辑缺陷，添加窗口/气泡过渡动画。

**Architecture:** 新建 `ThemeConstants.h` (Design Token 常量) 和 `StyleSheet.h` (QSS 生成器) 两个头文件作为全局样式基础层。8 个现有组件文件随后逐一迁移到 Token 引用并修复逻辑问题。每个组件独立改造，互不阻塞。

**Tech Stack:** C++17, Qt 6.x (Core, Gui, Widgets), CMake 3.20+

---

### Task 1: 创建 ThemeConstants.h — Design Token 常量定义

**Files:**
- Create: `frontend/src/ThemeConstants.h`

- [ ] **Step 1: 编写 ThemeConstants.h**

```cpp
/**
 * @file    ThemeConstants.h
 * @brief   Cream Latte 暖奶油拿铁 Design Token 常量化定义
 * @details
 * 全局统一的颜色、间距、圆角、字体大小 Token。
 * 所有 UI 组件引用此文件的常量，禁止硬编码色值。
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

namespace Theme {

// ============================================================================
// 色彩 — Cream Latte 暖奶油拿铁
// ============================================================================
inline constexpr const char* kBgPrimary      = "#FFFAF5";  // 窗口主背景
inline constexpr const char* kBgCard         = "#FFFFFF";  // 卡片、输入框背景
inline constexpr const char* kBgHover        = "#FFF0E0";  // hover 态背景
inline constexpr const char* kAccent         = "#FF8A65";  // 主强调色（按钮、选中态）
inline constexpr const char* kAccentHover    = "#E07B5A";  // 强调色 hover
inline constexpr const char* kAccentSoft     = "#FFE0D0";  // 强调色淡背景
inline constexpr const char* kTextPrimary    = "#5D4037";  // 主文字
inline constexpr const char* kTextSecondary  = "#8D6E63";  // 辅助文字
inline constexpr const char* kTextMuted      = "#BCAAA4";  // 禁用/占位文字
inline constexpr const char* kBorder         = "#E8DDD4";  // 边框/分隔线
inline constexpr const char* kSuccess        = "#66BB6A";  // 成功/确认
inline constexpr const char* kWarning        = "#FFA726";  // 警告
inline constexpr const char* kDanger         = "#EF5350";  // 错误/危险

// 阴影（用于 QGraphicsDropShadowEffect / paintEvent）
inline constexpr int kShadow1Blur    = 8;
inline constexpr int kShadow1Offset  = 2;
inline constexpr int kShadow2Blur    = 16;
inline constexpr int kShadow2Offset  = 4;
inline constexpr int kShadow3Blur    = 32;
inline constexpr int kShadow3Offset  = 8;
inline constexpr int kShadowAlpha    = 60;   // ~0.06 opacity equivalent

// ============================================================================
// 间距 — 8px 栅格
// ============================================================================
inline constexpr int kSpacingXs = 4;
inline constexpr int kSpacingSm = 8;
inline constexpr int kSpacingMd = 12;
inline constexpr int kSpacingLg = 16;
inline constexpr int kSpacingXl = 24;

// ============================================================================
// 圆角
// ============================================================================
inline constexpr int kRadiusSm   = 6;
inline constexpr int kRadiusMd   = 10;
inline constexpr int kRadiusLg   = 14;
inline constexpr int kRadiusXl   = 18;
inline constexpr int kRadiusPill = 20;

// ============================================================================
// 字体
// ============================================================================
inline constexpr int kFontH1      = 15;
inline constexpr int kFontH2      = 14;
inline constexpr int kFontBody    = 13;
inline constexpr int kFontCaption = 11;
inline constexpr int kFontCode    = 12;

inline constexpr const char* kFontFamilyZh = "Microsoft YaHei";
inline constexpr const char* kFontFamilyCode = "Consolas, Cascadia Code, monospace";

// ============================================================================
// 动画时长 (ms)
// ============================================================================
inline constexpr int kAnimFadeIn      = 200;
inline constexpr int kAnimFadeOut     = 150;
inline constexpr int kAnimBubbleIn    = 180;
inline constexpr int kAnimBubbleOut   = 150;
inline constexpr int kAnimHover       = 150;
inline constexpr int kAnimTabSwitch   = 200;
inline constexpr int kAnimSpineBlend  = 300;
inline constexpr int kAnimListenPulse = 1500;

} // namespace Theme
```

- [ ] **Step 2: 构建验证编译通过**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功（无任何源文件引用新 header，不影响构建）

- [ ] **Step 3: Commit**

```bash
git add frontend/src/ThemeConstants.h
git commit -m "feat: add ThemeConstants.h - Cream Latte design tokens"
```

---

### Task 2: 创建 StyleSheet.h — 全局 QSS 样式生成器

**Files:**
- Create: `frontend/src/StyleSheet.h`

- [ ] **Step 1: 编写 StyleSheet.h**

```cpp
/**
 * @file    StyleSheet.h
 * @brief   全局 QSS 样式表生成器 — 基于 Cream Latte Design Token
 * @details
 * 提供静态方法返回各组件 QSS 字符串，所有颜色/尺寸引用 Theme 常量。
 * 各组件调用对应方法即可获得统一样式，无需自行拼接 QSS。
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QString>
#include "ThemeConstants.h"

class StyleSheet
{
public:
    // ── 窗口背景 ─────────────────────────────────────────────
    static QString windowBg() {
        return QStringLiteral("background:%1;").arg(Theme::kBgPrimary);
    }

    // ── 输入框 ───────────────────────────────────────────────
    static QString lineEdit() {
        return QStringLiteral(
            "QLineEdit{"
            "background:%1;border:1px solid %2;border-radius:%3px;"
            "padding:7px 12px;font-size:%4px;color:%5;"
            "}"
            "QLineEdit:focus{border-color:%6;}"
        ).arg(Theme::kBgCard, Theme::kBorder)
         .arg(Theme::kRadiusMd)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextPrimary, Theme::kAccent);
    }

    // ── 主按钮（强调色） ─────────────────────────────────────
    static QString primaryButton() {
        return QStringLiteral(
            "QPushButton{"
            "background:%1;color:white;border:none;"
            "border-radius:%2px;padding:7px 18px;"
            "font-size:%3px;font-weight:bold;"
            "}"
            "QPushButton:hover{background:%4;}"
        ).arg(Theme::kAccent)
         .arg(Theme::kRadiusPill)
         .arg(Theme::kFontBody)
         .arg(Theme::kAccentHover);
    }

    // ── 次要按钮 ─────────────────────────────────────────────
    static QString secondaryButton() {
        return QStringLiteral(
            "QPushButton{"
            "background:%1;color:%2;border:1px solid %3;"
            "border-radius:%4px;padding:7px 18px;font-size:%5px;"
            "}"
            "QPushButton:hover{background:%6;color:%7;}"
        ).arg(Theme::kBgPrimary, Theme::kTextSecondary, Theme::kBorder)
         .arg(Theme::kRadiusPill)
         .arg(Theme::kFontBody)
         .arg(Theme::kBgHover, Theme::kTextPrimary);
    }

    // ── 下拉框 ───────────────────────────────────────────────
    static QString comboBox() {
        return QStringLiteral(
            "QComboBox{"
            "background:%1;border:1px solid %2;border-radius:%3px;"
            "padding:6px 10px;font-size:%4px;color:%5;"
            "}"
            "QComboBox:hover{border-color:%6;}"
            "QComboBox::drop-down{border:none;width:24px;}"
        ).arg(Theme::kBgCard, Theme::kBorder)
         .arg(Theme::kRadiusMd)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextPrimary, Theme::kAccent);
    }

    // ── 数字输入框 ───────────────────────────────────────────
    static QString spinBox() {
        return QStringLiteral(
            "QSpinBox{"
            "background:%1;border:1px solid %2;border-radius:%3px;"
            "padding:6px 8px;font-size:%4px;color:%5;"
            "}"
            "QSpinBox:focus{border-color:%6;}"
        ).arg(Theme::kBgCard, Theme::kBorder)
         .arg(Theme::kRadiusMd)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextPrimary, Theme::kAccent);
    }

    // ── GroupBox ─────────────────────────────────────────────
    static QString groupBox() {
        return QStringLiteral(
            "QGroupBox{"
            "font-size:%1px;font-weight:bold;color:%2;"
            "border:1px solid %3;border-radius:%4px;"
            "margin-top:10px;padding:14px 10px 10px 10px;"
            "}"
            "QGroupBox::title{"
            "subcontrol-origin:margin;left:14px;padding:0 8px;"
            "}"
        ).arg(Theme::kFontH1)
         .arg(Theme::kAccent)
         .arg(Theme::kBorder)
         .arg(Theme::kRadiusLg);
    }

    // ── 滚动区域 ─────────────────────────────────────────────
    static QString scrollArea() {
        return QStringLiteral(
            "QScrollArea{border:none;background:%1;}"
            "QScrollBar:vertical{width:5px;background:transparent;border:none;margin:3px 0;}"
            "QScrollBar::handle:vertical{background:%2;border-radius:3px;min-height:20px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
        ).arg(Theme::kBgPrimary, Theme::kTextMuted);
    }

    // ── 多行文本编辑区 ——————————————————————————————————————
    static QString textEdit() {
        return QStringLiteral(
            "QTextEdit{"
            "background:%1;border:1px solid %2;border-radius:%3px;"
            "padding:8px;font-size:%4px;color:%5;"
            "}"
        ).arg(Theme::kBgCard, Theme::kBorder)
         .arg(Theme::kRadiusLg)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextPrimary);
    }

    // ── 列表控件 —————————————————————————————————————————————
    static QString listWidget() {
        return QStringLiteral(
            "QListWidget{"
            "background:%1;border:1px solid %2;border-radius:%3px;"
            "padding:4px;font-size:%4px;color:%5;"
            "}"
            "QListWidget::item{padding:6px 8px;border-bottom:1px solid %6;}"
            "QListWidget::item:hover{background:%7;border-radius:%8px;}"
        ).arg(Theme::kBgCard, Theme::kBorder)
         .arg(Theme::kRadiusLg)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextPrimary, Theme::kBorder)
         .arg(Theme::kBgHover)
         .arg(Theme::kRadiusSm);
    }

    // ── Tab Widget ———————————————————————————————————————————
    static QString tabWidget() {
        return QStringLiteral(
            "QTabWidget::pane{border:none;background:%1;}"
            "QTabBar::tab{"
            "padding:10px 22px;font-size:%2px;color:%3;"
            "background:%4;border:none;margin-right:1px;"
            "}"
            "QTabBar::tab:selected{color:%5;background:%6;"
            "border-bottom:2px solid %7;font-weight:bold;}"
            "QTabBar::tab:hover{color:%5;background:%8;}"
        ).arg(Theme::kBgPrimary)
         .arg(Theme::kFontBody)
         .arg(Theme::kTextMuted)
         .arg(Theme::kBgHover)
         .arg(Theme::kAccent)
         .arg(Theme::kBgPrimary)
         .arg(Theme::kAccent)
         .arg(Theme::kAccentSoft);
    }

    // ── 审批栏 ───────────────────────────────────────────────
    static QString approvalLabel() {
        return QStringLiteral(
            "background:%1;border-radius:%2px;padding:5px 10px;"
            "font-size:%3px;color:%4;"
        ).arg(Theme::kBgHover)
         .arg(Theme::kRadiusSm)
         .arg(Theme::kFontCaption)
         .arg(Theme::kTextSecondary);
    }

    static QString approvalApproveBtn() {
        return QStringLiteral(
            "QPushButton{background:%1;color:white;border:none;"
            "border-radius:%2px;padding:5px 12px;"
            "font-size:%3px;font-weight:bold;}"
            "QPushButton:hover{background:%4;}"
        ).arg(Theme::kSuccess)
         .arg(Theme::kRadiusSm)
         .arg(Theme::kFontCaption)
         .arg(QStringLiteral("#4CAF50"));
    }

    static QString approvalRejectBtn() {
        return QStringLiteral(
            "QPushButton{background:%1;color:white;border:none;"
            "border-radius:%2px;padding:5px 12px;"
            "font-size:%3px;font-weight:bold;}"
            "QPushButton:hover{background:%4;}"
        ).arg(Theme::kDanger)
         .arg(Theme::kRadiusSm)
         .arg(Theme::kFontCaption)
         .arg(QStringLiteral("#D32F2F"));
    }

    // ── 关闭按钮 —————————————————————————————————————————————
    static QString closeButton() {
        return QStringLiteral(
            "QPushButton{background:transparent;border:none;"
            "font-size:16px;color:%1;padding:2px 8px;}"
            "QPushButton:hover{color:%2;}"
        ).arg(Theme::kTextMuted, Theme::kAccent);
    }

    // ── 橙色操作按钮（URL 导入等） ───────────────────────────
    static QString orangeButton() {
        return QStringLiteral(
            "QPushButton{background:%1;color:white;border:none;"
            "border-radius:%2px;padding:6px 14px;"
            "font-size:%3px;font-weight:bold;}"
            "QPushButton:hover{background:%4;}"
        ).arg(Theme::kWarning)
         .arg(Theme::kRadiusPill)
         .arg(Theme::kFontBody)
         .arg(QStringLiteral("#F57C00"));
    }
};
```

- [ ] **Step 2: 构建验证编译通过**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 3: Commit**

```bash
git add frontend/src/StyleSheet.h
git commit -m "feat: add StyleSheet.h - QSS generator from Cream Latte tokens"
```

---

### Task 3: 修复 PetWidget — 气泡动画 + 三角颜色修复 + 配色迁移

**Files:**
- Modify: `frontend/src/PetWidget.h`
- Modify: `frontend/src/PetWidget.cpp`

- [ ] **Step 1: 修改 PetWidget.h — 新增 bubbleOpacity 属性与动画成员**

在 `PetWidget.h` 的类声明中添加：

```cpp
// 在 Q_OBJECT 之后，public 区域添加：
    Q_PROPERTY(qreal bubbleOpacity READ bubbleOpacity WRITE setBubbleOpacity)

    qreal bubbleOpacity() const { return m_bubbleOpacity; }
    void setBubbleOpacity(qreal opacity);

// 在 private 区域末尾（m_listenDots 之后）添加：
    QPropertyAnimation m_bubbleAnim;     ///< 气泡透明度动画
    qreal m_bubbleOpacity = 0.0;         ///< 当前气泡透明度
    int m_bubbleTranslateY = 0;           ///< 气泡 Y 偏移（动画用）
```

同时在文件头部 `#include <QTimer>` 之后添加：
```cpp
#include <QPropertyAnimation>
```

- [ ] **Step 2: 修改 PetWidget.cpp — 构造函数初始化动画**

在 `PetWidget::PetWidget(QWidget *parent)` 构造函数中，`setupMenu();` 之前添加：

```cpp
    // 气泡透明度动画
    m_bubbleAnim.setTargetObject(this);
    m_bubbleAnim.setPropertyName("bubbleOpacity");
    m_bubbleAnim.setDuration(Theme::kAnimBubbleIn);
    m_bubbleAnim.setEasingCurve(QEasingCurve::OutCubic);
```

- [ ] **Step 3: 修改 PetWidget.cpp — 实现 setBubbleOpacity**

在 `PetWidget.cpp` 末尾（`playReaction()` 之后）添加：

```cpp
void PetWidget::setBubbleOpacity(qreal opacity)
{
    m_bubbleOpacity = opacity;
    // translateY 随 opacity 插值: 0→1 时 Y 从 -8→0
    m_bubbleTranslateY = static_cast<int>(-8.0 * (1.0 - opacity));
    update();
}
```

- [ ] **Step 4: 修改 PetWidget.cpp — showBubble 使用动画**

替换 `showBubble` 函数体：

```cpp
void PetWidget::showBubble(const QString &text, int durationMs)
{
    m_bubbleText = text;
    m_bubbleTimer.start(durationMs);

    // 停止正在进行的动画，从当前值开始新动画
    m_bubbleAnim.stop();
    m_bubbleAnim.setStartValue(m_bubbleOpacity);
    m_bubbleAnim.setEndValue(1.0);
    m_bubbleAnim.setDuration(Theme::kAnimBubbleIn);
    m_bubbleAnim.setEasingCurve(QEasingCurve::OutCubic);
    m_bubbleAnim.start();
}
```

- [ ] **Step 5: 修改 bubbleTimer timeout — 气泡消失动画**

将构造函数中 `m_bubbleTimer` 的 timeout lambda 替换为：

```cpp
    m_bubbleTimer.setSingleShot(true);
    connect(&m_bubbleTimer, &QTimer::timeout, this, [this]() {
        // 不直接清空，而是播放消失动画
        m_bubbleAnim.stop();
        m_bubbleAnim.setStartValue(m_bubbleOpacity);
        m_bubbleAnim.setEndValue(0.0);
        m_bubbleAnim.setDuration(Theme::kAnimBubbleOut);
        m_bubbleAnim.setEasingCurve(QEasingCurve::InCubic);
        connect(&m_bubbleAnim, &QPropertyAnimation::finished, this, [this]() {
            if (m_bubbleOpacity < 0.01) {
                m_bubbleText.clear();
                update();
            }
        });
        m_bubbleAnim.start();
    });
```

- [ ] **Step 6: 修改 PetWidget.cpp — paintEvent 使用 Token 配色并修复三角 tail**

替换 `paintEvent` 中气泡绘制代码块（整个 `if (!m_bubbleText.isEmpty())` 块）：

```cpp
    // 2. 绘制对话气泡 — Cream Latte 配色 + 动画偏移
    if (!m_bubbleText.isEmpty() && m_bubbleOpacity > 0.01) {
        QFont font;
        font.setPointSize(Theme::kFontBody);
        painter.setFont(font);
        painter.setOpacity(m_bubbleOpacity);

        QFontMetrics fm(font);
        QRect textBounding = fm.boundingRect(
            QRect(0, 0, width() - 40, 100),
            Qt::AlignCenter | Qt::TextWordWrap,
            m_bubbleText);

        const int padH = 14;
        const int padV = 10;
        QRect bubbleRect(0, 0, textBounding.width() + padH * 2,
                         textBounding.height() + padV * 2);

        int bubbleY = charRect.top() - bubbleRect.height() - 4 + m_bubbleTranslateY;
        if (bubbleY < 2) bubbleY = 2;
        bubbleRect.moveTop(bubbleY);
        bubbleRect.moveLeft((width() - bubbleRect.width()) / 2);

        if (bubbleRect.left() < 4) bubbleRect.moveLeft(4);
        if (bubbleRect.right() > width() - 4) bubbleRect.moveRight(width() - 4);

        // 气泡背景 + 边框（Cream Latte 暖色调）
        if (m_listening) {
            painter.setPen(QPen(QColor(Theme::kAccent), 1));
            painter.setBrush(QColor(255, 248, 240, 235));  // 监听态暖色背景
        } else {
            painter.setPen(QPen(QColor(Theme::kBorder), 1));
            painter.setBrush(QColor(255, 250, 245, 235));  // kBgPrimary 半透明
        }
        painter.drawRoundedRect(bubbleRect, Theme::kRadiusLg, Theme::kRadiusLg);

        // 三角尾巴 — 填充色与气泡背景一致
        QPolygon tail;
        const int tailCenterX = bubbleRect.center().x();
        tail << QPoint(tailCenterX - 7, bubbleRect.bottom());
        tail << QPoint(tailCenterX + 7, bubbleRect.bottom());
        tail << QPoint(tailCenterX, bubbleRect.bottom() + 10);
        // 先用画笔画出边框轮廓，再填充
        painter.setPen(Qt::NoPen);
        if (m_listening) {
            painter.setBrush(QColor(255, 248, 240, 235));
        } else {
            painter.setBrush(QColor(255, 250, 245, 235));
        }
        painter.drawPolygon(tail);
        // 用与气泡边框同色的线画出三角的两条斜边
        painter.setPen(QPen(QColor(Theme::kBorder), 1));
        painter.drawLine(QPoint(tailCenterX - 7, bubbleRect.bottom()),
                         QPoint(tailCenterX, bubbleRect.bottom() + 10));
        painter.drawLine(QPoint(tailCenterX + 7, bubbleRect.bottom()),
                         QPoint(tailCenterX, bubbleRect.bottom() + 10));

        // 文字 — 不再被三角的 NoPen 影响
        painter.setPen(QColor(Theme::kTextPrimary));
        painter.drawText(bubbleRect, Qt::AlignCenter | Qt::TextWordWrap, m_bubbleText);

        painter.setOpacity(1.0);
    }
```

- [ ] **Step 7: 修改 PetWidget.cpp — 监听动画使用呼吸脉冲**

替换 `m_listenAnimTimer` 的 timeout lambda：

```cpp
    connect(&m_listenAnimTimer, &QTimer::timeout, this, [this]() {
        m_listenDots = (m_listenDots + 1) % 4;
        QString dots;
        for (int i = 0; i < m_listenDots; i++)
            dots += QLatin1Char('.');
        m_bubbleText = QStringLiteral("小咪在听") + dots;
        // 呼吸脉冲：调整 opacity
        if (m_bubbleOpacity < 0.5) {
            m_bubbleAnim.stop();
            m_bubbleAnim.setStartValue(m_bubbleOpacity);
            m_bubbleAnim.setEndValue(1.0);
            m_bubbleAnim.setDuration(Theme::kAnimListenPulse / 2);
            m_bubbleAnim.setEasingCurve(QEasingCurve::InOutSine);
            m_bubbleAnim.start();
        }
        update();
    });
```

- [ ] **Step 8: 修改 PetWidget.cpp — 添加 include**

在文件头部 `#include` 块，`#include "PetWidget.h"` 下方添加：

```cpp
#include "ThemeConstants.h"
```

- [ ] **Step 9: 修改 PetWidget.cpp — setListening 使用动画**

替换 `setListening(bool active)` 中的 `m_bubbleText.clear()` 部分，改为动画消失：

```cpp
void PetWidget::setListening(bool active)
{
    m_listening = active;
    if (active) {
        m_listenDots = 0;
        m_listenAnimTimer.start(400);
        m_bubbleTimer.stop();
        m_bubbleText = QStringLiteral("小咪在听");
        // 确保气泡可见
        m_bubbleAnim.stop();
        m_bubbleAnim.setStartValue(m_bubbleOpacity);
        m_bubbleAnim.setEndValue(1.0);
        m_bubbleAnim.setDuration(Theme::kAnimBubbleIn);
        m_bubbleAnim.start();
    } else {
        m_listenAnimTimer.stop();
        m_bubbleTimer.stop();
        // 动画淡出
        m_bubbleAnim.stop();
        m_bubbleAnim.setStartValue(m_bubbleOpacity);
        m_bubbleAnim.setEndValue(0.0);
        m_bubbleAnim.setDuration(Theme::kAnimBubbleOut);
        m_bubbleAnim.setEasingCurve(QEasingCurve::InCubic);
        m_bubbleAnim.start();
    }
    update();
}
```

- [ ] **Step 10: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 11: Commit**

```bash
git add frontend/src/PetWidget.h frontend/src/PetWidget.cpp
git commit -m "fix+style: PetWidget bubble animation, tail color fix, Cream Latte migration"
```

---

### Task 4: 修复 ChatWindow — 流式消息修复 + 配色迁移 + 阴影

**Files:**
- Modify: `frontend/src/ChatWindow.h`
- Modify: `frontend/src/ChatWindow.cpp`

- [ ] **Step 1: 修改 ChatWindow.h — 添加阴影效果成员**

在 `private` 区域的 `m_dragPos` 附近添加：

```cpp
    QGraphicsDropShadowEffect *m_shadow;  ///< 对话区卡片阴影
```

在文件头部添加 include：
```cpp
#include <QGraphicsDropShadowEffect>
```

- [ ] **Step 2: 重写 ChatWindow.cpp — 完整替换（包含所有修复和配色迁移）**

用以下完整内容替换整个 `ChatWindow.cpp`：

```cpp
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

// ── Agent 进度 → 聊天流内显示 ────────────────────────────────────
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

// ── 审批栏 ────────────────────────────────────────────────────────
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

// ── 聊天逻辑 ──────────────────────────────────────────────────────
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
        // AI 气泡 — accent-soft 暖珊瑚背景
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
        // 用户气泡 — bg-hover 暖米色背景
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
    // 修复：重置 m_lastSender 避免分隔线残留逻辑异常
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
```

- [ ] **Step 3: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 4: Commit**

```bash
git add frontend/src/ChatWindow.cpp frontend/src/ChatWindow.h
git commit -m "fix+style: ChatWindow stream fix, Cream Latte migration, shadow effect"
```

---

### Task 5: 美化 ControlPanel — 窗口圆角 + 淡入淡出动画 + Tab 重设计

**Files:**
- Modify: `frontend/src/ControlPanel.h`
- Modify: `frontend/src/ControlPanel.cpp`

- [ ] **Step 1: 修改 ControlPanel.h — 添加动画和圆角相关成员**

在 `private` 区域，`m_knowledge` 之后添加：

```cpp
    QGraphicsOpacityEffect m_opacityEffect;  ///< 淡入淡出效果
    QPropertyAnimation m_fadeAnim;           ///< 透明度动画
    bool m_firstShow = true;                 ///< 是否首次显示（用于跳过圆角重复设置）
```

在文件头部 `#include <QWidget>` 之后添加：
```cpp
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>
```

- [ ] **Step 2: 重写 ControlPanel.cpp — 完整替换**

```cpp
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
```

- [ ] **Step 3: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 4: Commit**

```bash
git add frontend/src/ControlPanel.h frontend/src/ControlPanel.cpp
git commit -m "style: ControlPanel rounded corners, fade-in/out animation, Cream Latte tabs"
```

---

### Task 6: 修复 SettingsDialog — 扫描后更新动画列表 + 配色迁移

**Files:**
- Modify: `frontend/src/SettingsDialog.cpp`

- [ ] **Step 1: 重写 SettingsDialog.cpp — 完整替换**

用以下完整内容替换 `SettingsDialog.cpp`（注意：头文件不需要修改）。由于文件较长，关键改动是：
- 所有 `static const char*` 样式字符串替换为 Theme token 引用
- `scanCharacters()` 末尾增加动画列表更新逻辑
- 添加 `#include "ThemeConstants.h"`

```cpp
/**
 * @file    SettingsDialog.cpp — 设置对话框（Cream Latte 风格）
 */
#include "SettingsDialog.h"
#include "ThemeConstants.h"

#include <QDir>
#include <QFile>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QScrollArea>
#include <QSet>
#include <QVBoxLayout>

// ── 样式 — Cream Latte ─────────────────────────────────────────
static QString groupBoxStyle() {
    return QStringLiteral(
        "QGroupBox{font-size:%1px;font-weight:bold;color:%2;"
        "border:1px solid %3;border-radius:%4px;"
        "margin-top:10px;padding:14px 10px 10px 10px;}"
        "QGroupBox::title{subcontrol-origin:margin;left:14px;padding:0 8px;}"
    ).arg(QString::number(Theme::kFontH1), Theme::kAccent,
          Theme::kBorder, QString::number(Theme::kRadiusLg));
}

static QString saveBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:7px 20px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kAccentHover);
}

static QString cancelBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:%2;border:1px solid %3;"
        "border-radius:%4px;padding:7px 20px;font-size:%5px;}"
        "QPushButton:hover{background:%6;color:%7;}"
    ).arg(Theme::kBgPrimary, Theme::kTextSecondary, Theme::kBorder)
     .arg(QString::number(Theme::kRadiusPill),
          QString::number(Theme::kFontBody),
          Theme::kBgHover, Theme::kTextPrimary);
}

static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 10px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString comboStyle() {
    return QStringLiteral(
        "QComboBox{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 10px;font-size:%4px;color:%5;}"
        "QComboBox:hover{border-color:%6;}"
        "QComboBox::drop-down{border:none;width:24px;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString spinStyle() {
    return QStringLiteral(
        "QSpinBox{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 8px;font-size:%4px;color:%5;}"
        "QSpinBox:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

// ── 情绪映射 ——————————————————————————————————————————————————
QString SettingsDialog::moodKey(SpineRenderer::PetState mood) {
    switch (mood) {
    case SpineRenderer::Idle: return QStringLiteral("idle");
    case SpineRenderer::Walk: return QStringLiteral("walk");
    case SpineRenderer::Sleep: return QStringLiteral("sleep");
    case SpineRenderer::Happy: return QStringLiteral("happy");
    case SpineRenderer::Sad: return QStringLiteral("sad");
    case SpineRenderer::Hungry: return QStringLiteral("hungry");
    case SpineRenderer::Bored: return QStringLiteral("bored");
    case SpineRenderer::Excited: return QStringLiteral("excited");
    case SpineRenderer::Shy: return QStringLiteral("shy");
    case SpineRenderer::Surprised: return QStringLiteral("surprised");
    }
    return {};
}

QString SettingsDialog::moodLabel(SpineRenderer::PetState mood) {
    switch (mood) {
    case SpineRenderer::Idle: return QStringLiteral("待机");
    case SpineRenderer::Walk: return QStringLiteral("走路");
    case SpineRenderer::Sleep: return QStringLiteral("睡觉");
    case SpineRenderer::Happy: return QStringLiteral("开心");
    case SpineRenderer::Sad: return QStringLiteral("伤心");
    case SpineRenderer::Hungry: return QStringLiteral("饥饿");
    case SpineRenderer::Bored: return QStringLiteral("无聊");
    case SpineRenderer::Excited: return QStringLiteral("兴奋");
    case SpineRenderer::Shy: return QStringLiteral("害羞");
    case SpineRenderer::Surprised: return QStringLiteral("惊讶");
    }
    return {};
}

// ── 构造函数 ──────────────────────────────────────────────────
SettingsDialog::SettingsDialog(QWidget *parent)
    : QWidget(parent)
{
    setMinimumSize(380, 500);
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    setAttribute(Qt::WA_DeleteOnClose, false);

    // ── 基本设置
    m_petNameEdit.setPlaceholderText(QStringLiteral("小咪"));
    m_petNameEdit.setStyleSheet(inputStyle());
    m_apiKeyEdit.setEchoMode(QLineEdit::Password);
    m_apiKeyEdit.setPlaceholderText(QStringLiteral("sk-ant-..."));
    m_apiKeyEdit.setStyleSheet(inputStyle());
    m_providerCombo.addItem(QStringLiteral("Anthropic"), QStringLiteral("anthropic"));
    m_providerCombo.addItem(QStringLiteral("DeepSeek"), QStringLiteral("deepseek"));
    m_providerCombo.setStyleSheet(comboStyle());
    m_apiBaseEdit.setPlaceholderText(QStringLiteral("https://api.deepseek.com"));
    m_apiBaseEdit.setStyleSheet(inputStyle());
    m_intervalMin.setRange(30, 3600); m_intervalMin.setValue(300);
    m_intervalMin.setStyleSheet(spinStyle());
    m_intervalMax.setRange(30, 3600); m_intervalMax.setValue(900);
    m_intervalMax.setStyleSheet(spinStyle());

    auto *basicGroup = new QGroupBox(QStringLiteral("基本设置"));
    basicGroup->setStyleSheet(groupBoxStyle());
    auto *bf = new QFormLayout(basicGroup);
    bf->setSpacing(Theme::kSpacingSm);
    bf->addRow(QStringLiteral("宠物名称"), &m_petNameEdit);
    bf->addRow(QStringLiteral("API Key"), &m_apiKeyEdit);
    bf->addRow(QStringLiteral("AI 提供商"), &m_providerCombo);
    bf->addRow(QStringLiteral("API 地址"), &m_apiBaseEdit);
    bf->addRow(QStringLiteral("广播间隔(秒)"), &m_intervalMin);
    bf->addRow(QStringLiteral("最大间隔(秒)"), &m_intervalMax);

    // ── Spine 设置
    m_spinePathEdit.setPlaceholderText(
        QStringLiteral("输入 Spine 资源目录路径，如 D:/Spine/Resources"));
    m_spinePathEdit.setStyleSheet(inputStyle());
    m_spineCharCombo.setStyleSheet(comboStyle());
    m_animListLabel.setWordWrap(true);
    m_animListLabel.setStyleSheet(
        QStringLiteral("color:%1;font-size:%2px;")
        .arg(Theme::kTextMuted, QString::number(Theme::kFontCaption)));

    auto *spineGroup = new QGroupBox(QStringLiteral("Spine 模型"));
    spineGroup->setStyleSheet(groupBoxStyle());
    auto *sf = new QFormLayout(spineGroup);
    sf->setSpacing(Theme::kSpacingSm);
    sf->addRow(QStringLiteral("Spine 路径"), &m_spinePathEdit);
    sf->addRow(QStringLiteral("角色素材"), &m_spineCharCombo);
    sf->addRow(QStringLiteral("动画数量"), &m_animCountLabel);
    sf->addRow(QStringLiteral("动画列表"), &m_animListLabel);

    connect(&m_spinePathEdit, &QLineEdit::editingFinished,
            this, &SettingsDialog::scanCharacters);
    connect(&m_spineCharCombo, QOverload<int>::of(&QComboBox::currentIndexChanged),
            this, [this](int idx) {
        if (idx < 0) return;
        QString base = m_spineCharCombo.currentText();
        QString dir = m_spinePathEdit.text();
        if (base.isEmpty() || dir.isEmpty()) return;
        QString a = dir + QStringLiteral("/") + base + QStringLiteral(".atlas");
        QString j = dir + QStringLiteral("/") + base + QStringLiteral(".json");
        QString p = dir + QStringLiteral("/") + base + QStringLiteral(".png");
        if (QFile::exists(a) && QFile::exists(j) && QFile::exists(p))
            emit spineFileSelected(a, j, p);
    });

    // ── 情绪动画
    auto *moodGroup = new QGroupBox(QStringLiteral("情绪动画映射"));
    moodGroup->setStyleSheet(groupBoxStyle());
    auto *mf = new QFormLayout(moodGroup);
    mf->setSpacing(Theme::kSpacingSm - 2);
    static const SpineRenderer::PetState moods[] = {
        SpineRenderer::Idle, SpineRenderer::Walk, SpineRenderer::Sleep,
        SpineRenderer::Happy, SpineRenderer::Sad,
        SpineRenderer::Hungry, SpineRenderer::Bored,
        SpineRenderer::Excited, SpineRenderer::Shy, SpineRenderer::Surprised,
    };
    for (auto mood : moods) {
        auto *combo = new QComboBox;
        combo->setStyleSheet(comboStyle());
        combo->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        m_moodCombos[mood] = combo;
        mf->addRow(moodLabel(mood), combo);
    }

    // ── 按钮
    m_saveBtn.setText(QStringLiteral("保存"));
    m_saveBtn.setStyleSheet(saveBtnStyle());
    m_saveBtn.setCursor(Qt::PointingHandCursor);
    m_cancelBtn.setText(QStringLiteral("取消"));
    m_cancelBtn.setStyleSheet(cancelBtnStyle());
    m_cancelBtn.setCursor(Qt::PointingHandCursor);
    auto *btnRow = new QHBoxLayout;
    btnRow->addStretch();
    btnRow->addWidget(&m_saveBtn);
    btnRow->addWidget(&m_cancelBtn);

    // ── 滚动区域
    auto *scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    scroll->setStyleSheet(
        QStringLiteral(
            "QScrollArea{border:none;background:%1;}"
            "QScrollBar:vertical{width:5px;background:transparent;"
            "border:none;margin:3px 0;}"
            "QScrollBar::handle:vertical{background:%2;border-radius:3px;"
            "min-height:20px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical"
            "{height:0;}"
        ).arg(Theme::kBgPrimary, Theme::kTextMuted));
    auto *sw = new QWidget;
    sw->setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    auto *root = new QVBoxLayout(sw);
    root->setSpacing(Theme::kSpacingXs);
    root->addWidget(basicGroup);
    root->addWidget(spineGroup);
    root->addWidget(moodGroup);
    root->addLayout(btnRow);
    root->addStretch();
    scroll->setWidget(sw);

    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(Theme::kSpacingMd, Theme::kSpacingMd,
                              Theme::kSpacingMd, Theme::kSpacingMd);
    outer->addWidget(scroll);

    // ── 保存/取消
    connect(&m_saveBtn, &QPushButton::clicked, this, [this]() {
        QJsonObject ch;
        QJsonObject pet; pet[QStringLiteral("name")] = m_petNameEdit.text();
        ch[QStringLiteral("pet")] = pet;
        if (!m_apiKeyEdit.text().isEmpty()) {
            QJsonObject auth; auth[QStringLiteral("api_key")] = m_apiKeyEdit.text();
            ch[QStringLiteral("auth")] = auth;
        }
        QJsonObject bc;
        bc[QStringLiteral("interval_min")] = m_intervalMin.value();
        bc[QStringLiteral("interval_max")] = m_intervalMax.value();
        ch[QStringLiteral("broadcast")] = bc;
        QJsonObject ai;
        ai[QStringLiteral("provider")] = m_providerCombo.currentData().toString();
        ai[QStringLiteral("api_base")] = m_apiBaseEdit.text();
        ch[QStringLiteral("ai")] = ai;
        QJsonObject sp;
        sp[QStringLiteral("path")] = m_spinePathEdit.text();
        sp[QStringLiteral("character")] = m_spineCharCombo.currentText();
        ch[QStringLiteral("spine")] = sp;
        QJsonObject pm;
        for (auto it = m_moodCombos.cbegin(); it != m_moodCombos.cend(); ++it)
            pm[moodKey(it.key())] = it.value()->currentText();
        ch[QStringLiteral("pet_moods")] = pm;
        emit settingsChanged(ch);
    });
    connect(&m_cancelBtn, &QPushButton::clicked, this, [this]() {});
}

// ── 设置器 ─────────────────────────────────────────────────────
void SettingsDialog::setApiKey(const QString &k) { m_apiKeyEdit.setText(k); }
void SettingsDialog::setPetName(const QString &n) { m_petNameEdit.setText(n); }
void SettingsDialog::setIntervalRange(int a, int b)
{ m_intervalMin.setValue(a); m_intervalMax.setValue(b); }
void SettingsDialog::setProvider(const QString &p) {
    int i = m_providerCombo.findData(p);
    if (i >= 0) m_providerCombo.setCurrentIndex(i);
}
void SettingsDialog::setApiBase(const QString &b) { m_apiBaseEdit.setText(b); }

void SettingsDialog::setAnimations(const QStringList &names)
{
    m_animations = names;
    m_animCountLabel.setText(QString::number(names.size()));
    m_animListLabel.setText(names.join(QStringLiteral(", ")));
    for (auto &combo : m_moodCombos) {
        QString cur = combo->currentText();
        combo->blockSignals(true);
        combo->clear();
        combo->addItems(names);
        if (names.contains(cur)) combo->setCurrentText(cur);
        combo->blockSignals(false);
    }
}

void SettingsDialog::setSpinePath(const QString &p)
{ m_spinePath = p; m_spinePathEdit.setText(p); scanCharacters(); }
void SettingsDialog::setSpineCharacter(const QString &c) {
    m_spineCharacter = c;
    int i = m_spineCharCombo.findText(c);
    if (i >= 0) m_spineCharCombo.setCurrentIndex(i);
}

void SettingsDialog::scanCharacters()
{
    QString path = m_spinePathEdit.text();
    if (path.isEmpty()) return;
    QDir dir(path);
    if (!dir.exists()) return;
    QString cur = m_spineCharCombo.currentText();
    m_spineCharCombo.blockSignals(true);
    m_spineCharCombo.clear();
    QSet<QString> seen;
    for (const auto &fi : dir.entryInfoList(QDir::Files)) {
        QString base = fi.completeBaseName();
        if (seen.contains(base)) continue;
        if (QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".atlas"))
            && QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".json"))
            && QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".png"))) {
            seen.insert(base);
            m_spineCharCombo.addItem(base);
        }
    }
    m_spineCharCombo.blockSignals(false);
    if (!cur.isEmpty()) {
        int i = m_spineCharCombo.findText(cur);
        if (i >= 0) m_spineCharCombo.setCurrentIndex(i);
    }
    if (m_spineCharCombo.count() > 0) {
        m_spineCharacter = m_spineCharCombo.currentText();
        // 修复：扫描后触发角色加载以更新动画列表
        int idx = m_spineCharCombo.currentIndex();
        if (idx >= 0) {
            // 手动触发 currentIndexChanged 信号以加载角色并更新动画
            emit m_spineCharCombo.currentIndexChanged(idx);
        }
    }
}

void SettingsDialog::setMoodAnimations(const QMap<SpineRenderer::PetState, QString> &mm)
{
    for (auto it = mm.cbegin(); it != mm.cend(); ++it)
        if (auto *c = m_moodCombos.value(it.key()))
            if (m_animations.contains(it.value())) c->setCurrentText(it.value());
}
```

- [ ] **Step 2: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 3: Commit**

```bash
git add frontend/src/SettingsDialog.cpp
git commit -m "fix+style: SettingsDialog scanCharacters fix, Cream Latte migration"
```

---

### Task 7: 修复 KnowledgeWindow — setBaseUrl 修复 + 配色迁移

**Files:**
- Modify: `frontend/src/KnowledgeWindow.cpp`

- [ ] **Step 1: 重写 KnowledgeWindow.cpp — 完整替换**

```cpp
/**
 * @file    KnowledgeWindow.cpp — 知识库管理窗口（Cream Latte 风格）
 */
#include "KnowledgeWindow.h"
#include "ThemeConstants.h"

#include <QCloseEvent>
#include <QFileDialog>
#include <QFileInfo>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QScrollBar>
#include <QVBoxLayout>

// ── 本地样式函数 ——————————————————————————————————————————————
static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:7px 12px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString resultsStyle() {
    return QStringLiteral(
        "QTextEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:8px;font-size:%4px;color:%5;}"
        "QScrollBar:vertical{width:5px;background:transparent;border:none;margin:3px 0;}"
        "QScrollBar::handle:vertical{background:%6;border-radius:2px;min-height:16px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusLg))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kTextMuted);
}

static QString listStyle() {
    return QStringLiteral(
        "QListWidget{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:4px;font-size:%4px;color:%5;}"
        "QListWidget::item{padding:6px 8px;border-bottom:1px solid %6;}"
        "QListWidget::item:hover{background:%7;border-radius:%8px;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusLg))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kBorder)
     .arg(Theme::kAccentSoft, QString::number(Theme::kRadiusSm));
}

static QString pinkBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:6px 14px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kAccentHover);
}

static QString grayBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:%2;border:1px solid %3;"
        "border-radius:%4px;padding:6px 14px;font-size:%5px;}"
        "QPushButton:hover{background:%6;color:%7;}"
    ).arg(Theme::kBgPrimary, Theme::kTextSecondary, Theme::kBorder)
     .arg(QString::number(Theme::kRadiusPill), QString::number(Theme::kFontBody),
          Theme::kBgHover, Theme::kTextPrimary);
}

static QString orangeBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:6px 14px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:#F57C00;}"
    ).arg(Theme::kWarning, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody));
}

static QString tabStyle() {
    return QStringLiteral(
        "QTabWidget::pane{border:none;}"
        "QTabBar::tab{padding:6px 18px;font-size:%1px;color:%2;"
        "border-bottom:2px solid transparent;}"
        "QTabBar::tab:selected{color:%3;border-bottom-color:%3;font-weight:bold;}"
        "QTabBar::tab:hover{color:%3;}"
    ).arg(QString::number(Theme::kFontBody), Theme::kTextMuted, Theme::kAccent);
}

static QString closeBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:transparent;border:none;font-size:16px;"
        "color:%1;padding:2px 8px;}"
        "QPushButton:hover{color:%2;}"
    ).arg(Theme::kTextMuted, Theme::kAccent);
}

// ── 构造函数 ──────────────────────────────────────────────────
KnowledgeWindow::KnowledgeWindow(QWidget *parent)
    : QWidget(parent)
{
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_DeleteOnClose, false);
    resize(420, 500);
    setMinimumSize(340, 380);
    setWindowTitle(QStringLiteral("小麦知识库"));

    auto *bg = new QVBoxLayout(this);
    bg->setContentsMargins(Theme::kSpacingSm, Theme::kSpacingSm,
                           Theme::kSpacingSm, Theme::kSpacingSm);
    bg->setSpacing(Theme::kSpacingSm - 2);

    auto *card = new QVBoxLayout;
    card->setContentsMargins(0, 0, 0, 0);
    card->setSpacing(Theme::kSpacingSm - 2);

    // 标题栏
    auto *titleRow = new QHBoxLayout;
    m_titleLabel.setText(QStringLiteral("📚 知识库"));
    m_titleLabel.setStyleSheet(
        QStringLiteral(
            "QLabel{background:transparent;font-size:%1px;"
            "font-weight:bold;color:%2;padding:2px 8px;}")
        .arg(QString::number(Theme::kFontH2), Theme::kAccent));
    titleRow->addWidget(&m_titleLabel);
    titleRow->addStretch();
    m_closeBtn.setText(QStringLiteral("✕"));
    m_closeBtn.setStyleSheet(closeBtnStyle());
    m_closeBtn.setFixedSize(26, 26);
    connect(&m_closeBtn, &QPushButton::clicked, this, &QWidget::hide);
    titleRow->addWidget(&m_closeBtn);
    card->addLayout(titleRow);

    // 标签页
    m_tabWidget.setStyleSheet(tabStyle());

    // === Tab 1: 文档管理 ===
    m_docPage.setContentsMargins(0, 0, 0, 0);
    auto *dl = new QVBoxLayout(&m_docPage);
    dl->setContentsMargins(0, Theme::kSpacingXs, 0, 0);
    dl->setSpacing(Theme::kSpacingSm - 2);

    m_docList.setStyleSheet(listStyle());
    m_docList.setAlternatingRowColors(true);
    dl->addWidget(&m_docList, 1);

    auto *btnRow = new QHBoxLayout;
    m_uploadBtn.setText(QStringLiteral("📁 上传文件"));
    m_uploadBtn.setStyleSheet(pinkBtnStyle());
    m_uploadBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_uploadBtn, &QPushButton::clicked, this, &KnowledgeWindow::uploadFiles);
    m_refreshBtn.setText(QStringLiteral("🔄 刷新"));
    m_refreshBtn.setStyleSheet(grayBtnStyle());
    m_refreshBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_refreshBtn, &QPushButton::clicked, this, &KnowledgeWindow::refreshDocumentList);
    btnRow->addWidget(&m_uploadBtn);
    btnRow->addWidget(&m_refreshBtn);
    btnRow->addStretch();
    dl->addLayout(btnRow);

    auto *urlRow = new QHBoxLayout;
    m_urlInput.setPlaceholderText(QStringLiteral("输入文档 URL…"));
    m_urlInput.setStyleSheet(inputStyle());
    urlRow->addWidget(&m_urlInput, 1);
    m_importUrlBtn.setText(QStringLiteral("导入 URL"));
    m_importUrlBtn.setStyleSheet(orangeBtnStyle());
    m_importUrlBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_importUrlBtn, &QPushButton::clicked, this, &KnowledgeWindow::importUrl);
    urlRow->addWidget(&m_importUrlBtn);
    dl->addLayout(urlRow);
    m_tabWidget.addTab(&m_docPage, QStringLiteral("文档管理"));

    // === Tab 2: 检索 ===
    m_searchPage.setContentsMargins(0, 0, 0, 0);
    auto *sl = new QVBoxLayout(&m_searchPage);
    sl->setContentsMargins(0, Theme::kSpacingXs, 0, 0);
    sl->setSpacing(Theme::kSpacingSm - 2);

    auto *sr = new QHBoxLayout;
    m_searchInput.setPlaceholderText(QStringLiteral("搜索知识库…"));
    m_searchInput.setStyleSheet(inputStyle());
    sr->addWidget(&m_searchInput, 1);
    m_searchBtn.setText(QStringLiteral("🔍 检索"));
    m_searchBtn.setStyleSheet(pinkBtnStyle());
    m_searchBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_searchBtn, &QPushButton::clicked, this, &KnowledgeWindow::searchKnowledge);
    connect(&m_searchInput, &QLineEdit::returnPressed, this, &KnowledgeWindow::searchKnowledge);
    sr->addWidget(&m_searchBtn);
    sl->addLayout(sr);

    m_searchResults.setReadOnly(true);
    m_searchResults.setStyleSheet(resultsStyle());
    sl->addWidget(&m_searchResults, 1);
    m_tabWidget.addTab(&m_searchPage, QStringLiteral("知识检索"));

    card->addWidget(&m_tabWidget, 1);
    bg->addLayout(card);
}

// ── 方法 ──────────────────────────────────────────────────────
void KnowledgeWindow::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    // 修复：用 chop(1) 替代 while 循环
    if (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void KnowledgeWindow::uploadFiles()
{
    QStringList files = QFileDialog::getOpenFileNames(
        this, QStringLiteral("选择要导入的文档"),
        QString(),
        QStringLiteral("文档 (*.pdf *.doc *.docx *.md *.txt *.png *.jpg *.csv *.pptx *.xlsx);;所有 (*.*)"));
    if (files.isEmpty()) return;
    for (const auto &f : files) addPendingFile(f);
    QString cmd = QStringLiteral("/import");
    for (const auto &f : files) cmd += QStringLiteral(" \"") + f + QStringLiteral("\"");
    emit chatCommandRequested(cmd);
    showStatus(QStringLiteral("✅ 已提交 %1 个文件").arg(files.size()),
               Theme::kSuccess);
}

void KnowledgeWindow::importUrl()
{
    QString url = m_urlInput.text().trimmed();
    if (url.isEmpty()) return;
    addPendingFile(url);
    m_urlInput.clear();
    emit chatCommandRequested(QStringLiteral("/import \"") + url + QStringLiteral("\""));
    showStatus(QStringLiteral("✅ 已提交 URL"), Theme::kSuccess);
}

void KnowledgeWindow::searchKnowledge()
{
    QString query = m_searchInput.text().trimmed();
    if (query.isEmpty()) return;
    showStatus(QStringLiteral("检索中…"), Theme::kWarning);

    if (!m_baseUrl.isEmpty()) {
        auto *nam = new QNetworkAccessManager(this);
        QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/api/knowledge/search")));
        req.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
        QJsonObject body; body[QStringLiteral("query")] = query;
        auto *reply = nam->post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(reply, &QNetworkReply::finished, this, [=]() {
            reply->deleteLater(); nam->deleteLater();
            if (reply->error() == QNetworkReply::NoError) {
                auto obj = QJsonDocument::fromJson(reply->readAll()).object();
                QString r = obj.value(QStringLiteral("context")).toString(
                    obj.value(QStringLiteral("results")).toString());
                if (!r.isEmpty()) showSearchResults(r);
                else showStatus(QStringLiteral("未找到相关内容"), Theme::kTextMuted);
            } else {
                showStatus(QStringLiteral("后端未连接"), Theme::kTextMuted);
                emit chatCommandRequested(
                    QStringLiteral("搜索知识库：%1").arg(query));
            }
        });
    } else {
        emit chatCommandRequested(QStringLiteral("搜索知识库：%1").arg(query));
        showStatus(QStringLiteral("已发送到对话"), Theme::kTextMuted);
    }
}

void KnowledgeWindow::refreshDocumentList()
{
    m_docList.clear();
    if (m_baseUrl.isEmpty()) {
        showStatus(QStringLiteral("后端未连接"), Theme::kTextMuted);
        return;
    }
    auto *nam = new QNetworkAccessManager(this);
    auto *reply = nam->get(QNetworkRequest(
        QUrl(m_baseUrl + QStringLiteral("/api/knowledge/documents"))));
    connect(reply, &QNetworkReply::finished, this, [=]() {
        reply->deleteLater(); nam->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            auto arr = QJsonDocument::fromJson(reply->readAll()).object()
                .value(QStringLiteral("documents")).toArray();
            m_docList.clear();
            for (const auto &d : arr) {
                auto o = d.toObject();
                m_docList.addItem(QStringLiteral("%1  [%2, %3块]")
                    .arg(o.value(QStringLiteral("title")).toString(),
                         o.value(QStringLiteral("type")).toString().toUpper())
                    .arg(o.value(QStringLiteral("chunks")).toInt()));
            }
            showStatus(arr.size()
                ? QStringLiteral("共 %1 个文档").arg(arr.size())
                : QStringLiteral("知识库为空"), Theme::kTextMuted);
        } else {
            showStatus(QStringLiteral("获取失败"), Theme::kDanger);
        }
    });
}

void KnowledgeWindow::addPendingFile(const QString &path) {
    m_docList.insertItem(0, QFileInfo(path).fileName()
                         + QStringLiteral("  [处理中…]"));
}

void KnowledgeWindow::showSearchResults(const QString &r) {
    m_searchResults.clear();
    QString html;
    for (const auto &line : r.split(QStringLiteral("\n"))) {
        QString e = line.toHtmlEscaped();
        if (e.startsWith(QStringLiteral("[来源")))
            html += QStringLiteral(
                "<div style='color:#1976D2;font-weight:bold;"
                "margin-top:4px;'>%1</div>").arg(e);
        else if (!e.trimmed().isEmpty())
            html += QStringLiteral("<div style='margin:1px 0;'>%1</div>").arg(e);
    }
    m_searchResults.setHtml(html);
    showStatus(QStringLiteral("检索完成"), Theme::kSuccess);
}

void KnowledgeWindow::showStatus(const QString &msg, const QString &color) {
    if (m_tabWidget.currentIndex() == 1 && m_searchResults.toPlainText().isEmpty())
        m_searchResults.setHtml(
            QStringLiteral(
                "<div style='color:%1;text-align:center;"
                "padding:20px;'>%2</div>")
            .arg(color, msg.toHtmlEscaped()));
}

// ── 事件 ──────────────────────────────────────────────────────
void KnowledgeWindow::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void KnowledgeWindow::keyPressEvent(QKeyEvent *e) {
    if (e->key() == Qt::Key_Escape) { hide(); return; }
    QWidget::keyPressEvent(e);
}
void KnowledgeWindow::mousePressEvent(QMouseEvent *e) {
    if (e->button() == Qt::LeftButton && e->pos().y() < 40)
        m_dragPos = e->globalPosition().toPoint() - frameGeometry().topLeft();
    QWidget::mousePressEvent(e);
}
void KnowledgeWindow::mouseMoveEvent(QMouseEvent *e) {
    if (!m_dragPos.isNull() && (e->buttons() & Qt::LeftButton))
        move(e->globalPosition().toPoint() - m_dragPos);
    QWidget::mouseMoveEvent(e);
}
```

- [ ] **Step 2: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 3: Commit**

```bash
git add frontend/src/KnowledgeWindow.cpp
git commit -m "fix+style: KnowledgeWindow setBaseUrl fix, Cream Latte migration"
```

---

### Task 8: 修复 MainWindow — pollHealth 逻辑修复 + showPanel 边界检测 + 窗口动画

**Files:**
- Modify: `frontend/src/MainWindow.h`
- Modify: `frontend/src/MainWindow.cpp`

- [ ] **Step 1: 修改 MainWindow.h — 添加动画和边界检测成员**

在 `private` 区域末尾添加：

```cpp
    QGraphicsOpacityEffect *m_windowOpacity = nullptr;  ///< 窗口淡入淡出效果
    QPropertyAnimation *m_fadeAnim = nullptr;            ///< 窗口透明度动画
    void fadeInWindow();                                 ///< 窗口淡入
    void fadeOutAndClose();                              ///< 窗口淡出后关闭
```

在头部 include 块添加：
```cpp
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>
```

- [ ] **Step 2: 修改 MainWindow.cpp — 添加 include**

在 `MainWindow.cpp` 文件头部 #include 块添加：

```cpp
#include "ThemeConstants.h"
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>
```

- [ ] **Step 3: 修改 MainWindow.cpp — 构造函数添加淡入动画**

在构造函数中 `QScreen *s = QApplication::primaryScreen();` 之前添加：

```cpp
    // 窗口淡入效果
    m_windowOpacity = new QGraphicsOpacityEffect(this);
    m_windowOpacity->setOpacity(0.0);
    setGraphicsEffect(m_windowOpacity);

    m_fadeAnim = new QPropertyAnimation(m_windowOpacity, "opacity", this);
    m_fadeAnim->setDuration(Theme::kAnimFadeIn);
    m_fadeAnim->setEasingCurve(QEasingCurve::OutCubic);
    m_fadeAnim->setStartValue(0.0);
    m_fadeAnim->setEndValue(1.0);

```

然后在 `setupTray();` 之前添加：

```cpp
    // 首次淡入
    QTimer::singleShot(100, this, [this]() {
        if (m_fadeAnim) m_fadeAnim->start();
    });
```

- [ ] **Step 4: 修改 MainWindow.cpp — 修复 pollHealth**

替换 `pollHealth()` 函数：

```cpp
void MainWindow::pollHealth() {
    // 修复：先检查再自增，避免首 tick 误计数
    if (m_healthRetries > 20) {
        m_healthTimer.stop();
        m_pet.showBubble(QStringLiteral("后端未连接…离线模式"), 5000);
        return;
    }
    m_healthRetries++;
    BackendClient::instance()->checkHealth();
}
```

- [ ] **Step 5: 修改 MainWindow.cpp — showPanel 添加边界检测**

替换 `showPanel()` 函数：

```cpp
void MainWindow::showPanel(int tab)
{
    // 计算面板显示位置（宠物窗口右边 + 10px 间距）
    QPoint p = mapToGlobal(QPoint(width() + 10, 0));

    // 边界检测：确保面板不出屏幕
    QScreen *screen = QApplication::screenAt(pos());
    if (!screen) screen = QApplication::primaryScreen();
    if (screen) {
        QRect avail = screen->availableGeometry();
        int panelW = m_panel.width();
        int panelH = m_panel.height();

        // 右侧出屏 → 改放到左侧
        if (p.x() + panelW > avail.right())
            p.setX(avail.right() - panelW);
        // 如果宠物右边空间不够，但左边够 → 放到宠物左边
        if (p.x() + panelW > avail.right() && pos().x() - panelW - 10 >= avail.left())
            p.setX(pos().x() - panelW - 10);

        // 底部出屏 → 上移
        if (p.y() + panelH > avail.bottom())
            p.setY(avail.bottom() - panelH);
        // 顶部出屏 → 下移
        if (p.y() < avail.top())
            p.setY(avail.top());
    }

    m_panel.move(p);
    m_panel.showTab(tab);
    m_panel.show();
}
```

- [ ] **Step 6: 修改 MainWindow.cpp — 实现 fadeInWindow 和 fadeOutAndClose**

在 `MainWindow.cpp` 末尾添加：

```cpp
void MainWindow::fadeInWindow()
{
    if (!m_fadeAnim) return;
    m_fadeAnim->stop();
    m_fadeAnim->setStartValue(m_windowOpacity->opacity());
    m_fadeAnim->setEndValue(1.0);
    m_fadeAnim->setDuration(Theme::kAnimFadeIn);
    m_fadeAnim->setEasingCurve(QEasingCurve::OutCubic);
    m_fadeAnim->start();
}

void MainWindow::fadeOutAndClose()
{
    if (!m_fadeAnim) {
        closeEvent(nullptr);
        return;
    }
    m_fadeAnim->stop();
    m_fadeAnim->setStartValue(m_windowOpacity->opacity());
    m_fadeAnim->setEndValue(0.0);
    m_fadeAnim->setDuration(Theme::kAnimFadeOut);
    m_fadeAnim->setEasingCurve(QEasingCurve::InCubic);
    // 动画结束后真正关闭
    connect(m_fadeAnim, &QPropertyAnimation::finished, this, [this]() {
        stopBackend();
        m_tray.hide();
        QApplication::quit();
    });
    m_fadeAnim->start();
}
```

- [ ] **Step 7: 修改 MainWindow.cpp — closeEvent 使用 fadeOutAndClose**

替换 `closeEvent`：

```cpp
void MainWindow::closeEvent(QCloseEvent *e)
{
    e->ignore();  // 先忽略关闭事件
    fadeOutAndClose();
}
```

- [ ] **Step 8: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 9: Commit**

```bash
git add frontend/src/MainWindow.h frontend/src/MainWindow.cpp
git commit -m "fix+style: MainWindow pollHealth fix, showPanel bounds, fade-in/out"
```

---

### Task 9: 更新 SpriteRenderer — 回退渲染器配色同步到 Cream Latte

**Files:**
- Modify: `frontend/src/SpriteRenderer.cpp`

- [ ] **Step 1: 添加 include**

在 `SpriteRenderer.cpp` 头部 `#include "SpriteRenderer.h"` 下方添加：

```cpp
#include "ThemeConstants.h"
```

- [ ] **Step 2: 更新身体渐变颜色**

替换 `drawFallback` 中的身体渐变（约第 103-105 行）：

```cpp
        QRadialGradient bodyGrad(center, radius);
        bodyGrad.setColorAt(0.0, QColor(0xFF, 0xE8, 0xD5));  // 暖桃色
        bodyGrad.setColorAt(1.0, QColor(0xF5, 0xCF, 0xB5));  // 暖棕调
```

- [ ] **Step 3: 更新耳朵颜色**

替换左外耳（约第 119 行）和右外耳的 brush：

```cpp
            painter->setBrush(QColor(0xFF, 0xDB, 0xC5));  // 暖粉桃色
```

替换左内耳和右内耳的 brush：

```cpp
            painter->setBrush(QColor(0xFF, 0xC0, 0xA8));  // 内耳暖粉
```

- [ ] **Step 4: 更新头部颜色**

替换头部渐变（约第 164-166 行）：

```cpp
        QRadialGradient headGrad(headCenter, headRadius);
        headGrad.setColorAt(0.0, QColor(0xFF, 0xF5, 0xEE));  // 极浅暖白
        headGrad.setColorAt(1.0, QColor(0xFF, 0xE8, 0xD8));  // 暖米色
```

- [ ] **Step 5: 更新腮红颜色**

替换腮红（约第 246-247 行）：

```cpp
        QColor blushColor(0xFF, 0xB8, 0x98, 120);  // 暖橘腮红
```

- [ ] **Step 6: 更新嘴巴内部颜色**

替换 Excited/Happy 的嘴巴内部 brush（约第 267 行）：

```cpp
            painter->setBrush(QColor(0xE8, 0xA0, 0x90));  // 暖粉内部
```

替换 Surprised 的 O 嘴内部：

```cpp
            painter->setBrush(QColor(0xE8, 0xA0, 0x90));
```

- [ ] **Step 7: 更新眼睛/鼻子/胡须颜色**

将深棕色 `QColor(0x4A, 0x28, 0x00)` 替换为 warmer brown：
- 搜索替换所有 `QColor(0x4A, 0x28, 0x00)` → `QColor(0x5D, 0x35, 0x1A)`（暖深棕）
- 搜索替换所有 `QColor(0x80, 0x60, 0x50, 100)` → `QColor(0x90, 0x70, 0x55, 100)`（暖灰棕胡须）

- [ ] **Step 8: 构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功

- [ ] **Step 9: Commit**

```bash
git add frontend/src/SpriteRenderer.cpp
git commit -m "style: SpriteRenderer warm Cream Latte color sync"
```

---

### Task 10: 更新 CMakeLists.txt — 添加新文件 + 最终构建验证

**Files:**
- Modify: `frontend/CMakeLists.txt`

- [ ] **Step 1: 添加 ThemeConstants.h 和 StyleSheet.h 到 HEADERS**

在 `CMakeLists.txt` 的 `set(HEADERS ...)` 块中添加两行：

```cmake
set(HEADERS
    src/main.cpp
    src/MainWindow.h
    ...
    src/MarkdownParser.h
    src/ThemeConstants.h
    src/StyleSheet.h
)
```

注意：`ThemeConstants.h` 和 `StyleSheet.h` 放在 HEADERS 列表末尾（在 `MarkdownParser.h` 之后）。

- [ ] **Step 2: 全量构建验证**

Run: `cmake --build frontend/build --target anipet 2>&1`
Expected: 编译成功，0 warnings

- [ ] **Step 3: 最终 Commit**

```bash
git add frontend/CMakeLists.txt
git commit -m "build: add ThemeConstants.h and StyleSheet.h to CMake"
```

---

## Plan Self-Review

### Spec Coverage Check
- [x] 2. 色彩系统 → Task 1 (ThemeConstants.h)
- [x] 3. 间距 & 圆角 → Task 1 (ThemeConstants.h)
- [x] 4. 字体层级 → Task 1 (ThemeConstants.h)
- [x] 5. 动画 & 过渡 → Tasks 3/5/8 (各组件动画实现)
- [x] 6. 阴影层级 → Task 4 (ChatWindow QGraphicsDropShadowEffect)
- [x] 7.1 MainWindow fix → Task 8
- [x] 7.2 PetWidget fix → Task 3
- [x] 7.3 ChatWindow fix → Task 4
- [x] 7.4 ControlPanel beautify → Task 5
- [x] 7.5 SettingsDialog fix → Task 6
- [x] 7.6 KnowledgeWindow fix → Task 7
- [x] 7.7 SpriteRenderer color sync → Task 9
- [x] 8. CMakeLists → Task 10
- [x] StyleSheet.h (QSS 生成器) → Task 2

### No Placeholders
- All code blocks contain real, compilable C++ code
- No TBD/TODO markers

### Type Consistency
- ThemeConstants.h uses `inline constexpr` for C++17 header safety
- `QPropertyAnimation`/`QGraphicsOpacityEffect` types consistent across Tasks 3/5/8
- `m_bubbleOpacity` property name matches `Q_PROPERTY` declaration
- `m_pet` member of MainWindow consistent with existing code
- `SpineRenderer::PetState` enum values referenced correctly
