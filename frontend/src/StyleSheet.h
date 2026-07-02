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

    // ── 多行文本编辑区 ──────────────────────────────────────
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

    // ── 列表控件 ─────────────────────────────────────────────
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

    // ── Tab Widget ───────────────────────────────────────────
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

    // ── 关闭按钮 ─────────────────────────────────────────────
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
