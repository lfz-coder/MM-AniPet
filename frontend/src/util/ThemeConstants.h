/**
 * @file    ThemeConstants.h
 * @brief   Cream Latte 暖奶油拿铁 Design Token 常量化定义
 * @details
 * AniPet 全局统一的视觉设计令牌（Design Token）集合。
 * 所有 UI 组件引用此命名空间下的常量，禁止在代码中硬编码色值、
 * 间距、字号等视觉参数。
 *
 * 【设计语言：Cream Latte 暖奶油拿铁】
 * - 整体色调：温暖、柔和、舒适，灵感来源于热奶油拿铁咖啡
 * - 主色调：暖橙色系（#FF8A65）- 传达活力和亲和力
 * - 背景色：温暖米白（#FFFAF5）- 模拟奶泡的柔滑质感
 * - 文字色：咖啡色调（#5D4037）- 与整体暖色调和谐统一
 * - 卡片色：纯白（#FFFFFF）- 在暖色背景下提供清晰的层次分离
 *
 * 【Token 分类】
 * 1. 色彩（Color）    —— 13 个色调 + 3 组阴影参数
 * 2. 间距（Spacing）  —— 5 级 8px 栅格
 * 3. 圆角（Radius）   —— 5 级圆角大小
 * 4. 字体（Font）     —— 5 级字号 + 2 种字体族
 * 5. 动画（Animation）—— 8 种场景的过渡动画时长
 *
 * 【使用方式】
 * @code
 *   #include "util/ThemeConstants.h"
 *   using namespace Theme;
 *   label->setStyleSheet(QString("color:%1;font-size:%2px;").arg(kTextPrimary).arg(kFontBody));
 *   widget->setFixedHeight(kSpacingLg);
 * @endcode
 *
 * 【扩展指南】
 * - 新增色彩：按语义归类（背景/文字/强调/状态/阴影）
 * - 新增间距：必须是 4 的倍数（保持 8px 栅格对齐）
 * - 新增动画：使用描述性前缀（kAnimFade / kAnimBubble / kAnimSpine）
 * - 命名规则：k + 类别前缀 + 语义描述（如 kBgPrimary、kFontH1）
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

/**
 * @namespace Theme
 * @brief AniPet Design Token 命名空间
 *
 * 包含所有视觉设计常量：色彩、间距、圆角、字体、动画时长。
 * 使用 inline constexpr 确保编译时常量化且无额外存储开销。
 */
namespace Theme {

// ============================================================================
// 色彩 — Cream Latte 暖奶油拿铁
// 所有颜色值均使用十六进制 RGB 格式（#RRGGBB），
// 部分场景可通过 QColor 构造时追加 alpha 通道（#AARRGGBB）。
// ============================================================================

// —— 背景色系（Background）——————————————————————————————
/// 窗口主背景色（暖奶油白）
/// 用途：MainWindow、ControlPanel、KnowledgeWindow 等顶层窗口背景
/// 色感：接近鲜奶油泡沫的米白色，比纯白温暖、比米色明亮
inline constexpr const char* kBgPrimary      = "#FFFAF5";

/// 卡片/输入框背景色（纯白）
/// 用途：ChatWindow 的气泡、QLineEdit、QTextEdit、QComboBox 等白色控件背景
/// 色感：纯白，在暖色背景上形成清晰的视觉层次
inline constexpr const char* kBgCard         = "#FFFFFF";

/// hover 状态背景色（浅橙色）
/// 用途：按钮 hover、列表项 hover、菜单项 hover
/// 色感：非常淡的橙色，hover 时有微妙的暖色反馈而不刺眼
inline constexpr const char* kBgHover        = "#FFF0E0";

// —— 强调色系（Accent）—————————————————————————————————
/// 主强调色（暖橙色）
/// 用途：按钮背景、选中态边框、导航高亮、链接色、进度条
/// 色感：温暖的橘橙色，类似南瓜拿铁的色调，充满活力但不刺眼
inline constexpr const char* kAccent         = "#FF8A65";

/// 强调色 hover 态（深暖橙）
/// 用途：按钮按下/悬浮时的背景色
/// 色感：比 kAccent 深约 10%，提供清晰的交互反馈
inline constexpr const char* kAccentHover    = "#E07B5A";

/// 强调色淡背景（浅橙色）
/// 用途：选中行的背景、标签底色、通知徽章背景
/// 色感：非常淡的橙色，与 kAccent 同色系但极低饱和度
inline constexpr const char* kAccentSoft     = "#FFE0D0";

// —— 文字色系（Text）——————————————————————————————————
/// 主文字色（深咖啡色）
/// 用途：正文、标题、标签等主要文本
/// 色感：深棕色，类似黑咖啡的色泽，与暖色背景形成柔和对比
///       对比度约 7:1 (WCAG AA 通过)
inline constexpr const char* kTextPrimary    = "#5D4037";

/// 辅助文字色（中咖啡色）
/// 用途：次要文字、说明文字、占位符、时间戳
/// 色感：比 kTextPrimary 浅，降低信息层级但不失可读性
///       对比度约 4.5:1 (WCAG AA 通过)
inline constexpr const char* kTextSecondary  = "#8D6E63";

/// 禁用/占位文字色（浅咖啡色）
/// 用途：禁用状态文字、placeholder、非活跃标签
/// 色感：非常淡的咖啡色，传达"不可用/不重要"的视觉暗示
///       对比度约 2.5:1（仅用于非功能性文本）
inline constexpr const char* kTextMuted      = "#BCAAA4";

// —— 边框色系（Border）—————————————————————————————————
/// 边框/分隔线色（暖灰色）
/// 用途：卡片边框、输入框边框、列表分隔线、面板分隔符
/// 色感：极淡的暖灰色，比纯灰更与暖色调协调
inline constexpr const char* kBorder         = "#E8DDD4";

// —— 状态色系（Status）—————————————————————————————————
/// 成功色（绿色）
/// 用途：成功提示、完成状态、审批通过按钮
inline constexpr const char* kSuccess        = "#66BB6A";

/// 警告色（橙色）
/// 用途：警告提示、待处理状态、需要注意但非紧急的提示
inline constexpr const char* kWarning        = "#FFA726";

/// 危险/错误色（红色）
/// 用途：错误提示、删除按钮、审批拒绝按钮、异常状态
inline constexpr const char* kDanger         = "#EF5350";

// —— 阴影参数 —————————————————————————————————————————
// 阴影实现方式：QGraphicsDropShadowEffect 或 paintEvent 中手动绘制
// alpha 值为 [0-255]，仅作参考（QGraphicsDropShadowEffect::setColor 使用）

/// 一级阴影参数（轻微，贴近元素）
/// 场景：卡片阴影、浮动面板、工具栏
/// 使用：QGraphicsDropShadowEffect(kShadow1Blur, kShadow1Offset, QColor(0,0,0,kShadowAlpha))
inline constexpr int kShadow1Blur    = 8;   ///< 模糊半径（像素）
inline constexpr int kShadow1Offset  = 2;   ///< Y 轴偏移（像素，向下为正）

/// 二级阴影参数（中等，元素较远）
/// 场景：对话框、弹出菜单、下拉列表
inline constexpr int kShadow2Blur    = 16;  ///< 模糊半径（像素）
inline constexpr int kShadow2Offset  = 4;   ///< Y 轴偏移（像素）

/// 三级阴影参数（强烈，元素远距离悬浮）
/// 场景：模态对话框、警告弹窗
inline constexpr int kShadow3Blur    = 32;  ///< 模糊半径（像素）
inline constexpr int kShadow3Offset  = 8;   ///< Y 轴偏移（像素）

/// 阴影透明度（0-255），对应约 6% 不透明度
/// 阴影颜色统一使用纯黑 rgba(0, 0, 0, kShadowAlpha/255)
inline constexpr int kShadowAlpha    = 60;

// ============================================================================
// 间距 — 8px 栅格系统
// 所有间距保持为 4 的倍数，核心单位 8px。
// 命名：kSpacing + {Xs, Sm, Md, Lg, Xl}
// ============================================================================

/// 超小间距（4px）
/// 场景：图标与文字之间的微间距、列表项内部元素间距
inline constexpr int kSpacingXs = 4;

/// 小间距（8px）—— 8px 栅格基准单位
/// 场景：同组控件之间的间距、气泡内边距、标签页 padding
inline constexpr int kSpacingSm = 8;

/// 中等间距（12px）
/// 场景：不同组之间的间距、表单行间距
inline constexpr int kSpacingMd = 12;

/// 大间距（16px）
/// 场景：面板内边距、卡片 padding、对话框内容区边距
inline constexpr int kSpacingLg = 16;

/// 超大间距（24px）
/// 场景：页面级边距、主要功能区块之间的分隔、窗口边距
inline constexpr int kSpacingXl = 24;

// ============================================================================
// 圆角 — 5 级圆角大小
// 命名：kRadius + {Sm, Md, Lg, Xl, Pill}
// 应用场景从紧凑到圆润逐级递增。
// ============================================================================

/// 小圆角（6px）
/// 场景：小按钮、输入框、标签、紧凑型控件
inline constexpr int kRadiusSm   = 6;

/// 中等圆角（10px）
/// 场景：卡片、面板、对话气泡、中等尺寸按钮
inline constexpr int kRadiusMd   = 10;

/// 大圆角（14px）
/// 场景：大卡片、对话框、设置区段容器
inline constexpr int kRadiusLg   = 14;

/// 超大圆角（18px）
/// 场景：大型面板、弹窗容器
inline constexpr int kRadiusXl   = 18;

/// 胶囊圆角（20px）
/// 场景：胶囊按钮、标签徽章、搜索框、完全圆润的控件
/// 配合合适的控件高度（如 40px）可形成完美的胶囊/药丸形状
inline constexpr int kRadiusPill = 20;

// ============================================================================
// 字体 — 5 级字号 + 2 种字体族
// 字号命名：kFont{H1, H2, Body, Caption, Code}
// 字体族：中文字体（Microsoft YaHei）、等宽字体（Consolas）
// ============================================================================

/// H1 标题字号（15px）
/// 场景：对话框标题、面板标题、重要提示
inline constexpr int kFontH1      = 15;

/// H2 标题字号（14px）
/// 场景：卡片标题、区段标题、气泡发送者名称
inline constexpr int kFontH2      = 14;

/// 正文字号（13px）
/// 场景：聊天消息正文、设置说明文字、列表内容
/// 注：13px 是 Windows 中文环境下的舒适阅读尺寸
inline constexpr int kFontBody    = 13;

/// 辅助说明字号（11px）
/// 场景：占位符文字、时间戳、辅助说明、标签微文字
inline constexpr int kFontCaption = 11;

/// 代码字号（12px）
/// 场景：代码块、行内代码、日志输出
inline constexpr int kFontCode    = 12;

/// 中文字体族（Microsoft YaHei 微软雅黑）
/// Windows 默认中文字体，字形清晰、渲染效果好
/// 用于所有中文文本显示的 UI 控件
inline constexpr const char* kFontFamilyZh = "Microsoft YaHei";

/// 等宽代码字体族（Consolas / Cascadia Code / 等宽后备）
/// 用于代码块和行内代码渲染
/// 优先级：Consolas > Cascadia Code > 系统默认 monospace
inline constexpr const char* kFontFamilyCode = "Consolas, Cascadia Code, monospace";

// ============================================================================
// 动画时长（毫秒）
// 命名：kAnim + {场景描述}
// 时长选择原则：UI 反馈类 150-200ms（快速反馈），
//               角色动画类 300ms+（自然过渡），
//               周期性动画 1500ms+（持续效果）。
// ============================================================================

/// 窗口淡入动画时长（200ms）
/// 场景：MainWindow 启动淡入、从休眠唤醒
inline constexpr int kAnimFadeIn      = 200;

/// 窗口淡出动画时长（150ms）
/// 场景：MainWindow 关闭淡出、进入休眠
inline constexpr int kAnimFadeOut     = 150;

/// 气泡淡入动画时长（180ms）
/// 场景：showBubble() 气泡出现时的透明度动画
inline constexpr int kAnimBubbleIn    = 180;

/// 气泡淡出动画时长（150ms）
/// 场景：showBubble() 定时器到期后的自动隐藏
inline constexpr int kAnimBubbleOut   = 150;

/// 悬停过渡动画时长（150ms）
/// 场景：按钮/列表项 hover 状态的背景色过渡
inline constexpr int kAnimHover       = 150;

/// 标签切换动画时长（200ms）
/// 场景：ControlPanel QStackedWidget 页面切换
inline constexpr int kAnimTabSwitch   = 200;

/// Spine 骨骼动画混合/过渡时长（300ms）
/// 场景：Spine AnimationState 在两个动画之间 cross-fade 的默认时长
/// 较长的过渡时间确保动画切换自然流畅，无明显跳变
inline constexpr int kAnimSpineBlend  = 300;

/// 语音监听脉冲动画时长（1500ms）
/// 场景：setListening(true) 后麦克风图标的一圈完整脉冲周期
/// 较长的周期营造"呼吸式"脉冲效果，传达"持续聆听中"的视觉语言
inline constexpr int kAnimListenPulse = 1500;

} // namespace Theme
