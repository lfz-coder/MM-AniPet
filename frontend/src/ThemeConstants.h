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
