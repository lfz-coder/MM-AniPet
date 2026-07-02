# MM-AniPet 统一视觉设计规范 & UI 全局优化

**日期：** 2026-07-02  
**状态：** 已确认  
**范围：** 前端 Qt6 C++ 应用的全局 UI 美化、布局优化、逻辑修复  

---

## 1. 设计目标

将 MM-AniPet 桌面宠物应用的 Qt6 前端从"功能可用"提升到"视觉精致"水平：
- 建立统一 Design Token 体系，消除硬编码样式
- 修复现有布局和交互逻辑缺陷
- 全局 QSS 样式美化，采用暖奶油拿铁配色
- 添加窗口过渡动画和交互微动效
- 优化排版、间距、阴影体系

---

## 2. 色彩系统 — Cream Latte（暖奶油拿铁）

### 2.1 Token 定义

| Token | 色值 | 用途 |
|-------|------|------|
| `--bg-primary` | `#FFFAF5` | 窗口主背景 |
| `--bg-card` | `#FFFFFF` | 卡片、输入框背景 |
| `--bg-hover` | `#FFF0E0` | hover 态背景 |
| `--accent` | `#FF8A65` | 主强调色（按钮、选中态） |
| `--accent-hover` | `#E07B5A` | 强调色 hover |
| `--accent-soft` | `#FFE0D0` | 强调色淡背景 |
| `--text-primary` | `#5D4037` | 主文字 |
| `--text-secondary` | `#8D6E63` | 辅助文字 |
| `--text-muted` | `#BCAAA4` | 禁用/占位文字 |
| `--border` | `#E8DDD4` | 边框/分隔线 |
| `--success` | `#66BB6A` | 成功/确认 |
| `--warning` | `#FFA726` | 警告 |
| `--danger` | `#EF5350` | 错误/危险 |
| `--shadow-1` | `rgba(0,0,0,0.06)` | 卡片阴影 |
| `--shadow-2` | `rgba(0,0,0,0.08)` | 面板阴影 |
| `--shadow-3` | `rgba(0,0,0,0.10)` | 模态阴影 |

### 2.2 迁移策略

所有硬编码颜色值（`#e91e63`, `#d6336c`, `#fff5f8`, `#f0dce4` 等）替换为 Token。
在 C++ 中通过 `static const char*` 集中定义，各组件引用。

---

## 3. 间距 & 圆角系统

### 3.1 间距（8px 栅格）

| Token | 值 | 用途 |
|-------|-----|------|
| `spacing-xs` | 4px | 紧凑间距 |
| `spacing-sm` | 8px | 组件内边距 |
| `spacing-md` | 12px | 默认间距 |
| `spacing-lg` | 16px | 区块间距 |
| `spacing-xl` | 24px | 大区块分隔 |

### 3.2 圆角

| Token | 值 | 用途 |
|-------|-----|------|
| `radius-sm` | 6px | 小元素（标签、徽章） |
| `radius-md` | 10px | 输入框、列表项 |
| `radius-lg` | 14px | 卡片、GroupBox |
| `radius-xl` | 18px | 窗口外框 |
| `radius-pill` | 20px | 按钮 |

---

## 4. 字体层级

| 层级 | 大小/行高 | 字重 | 用途 |
|------|-----------|------|------|
| h1 | 15px / 1.3 | Bold | 页面标题、GroupBox 标题 |
| h2 | 14px / 1.3 | Bold | 区块标题 |
| body | 13px / 1.6 | Regular | 正文、对话内容、输入框 |
| caption | 11px / 1.4 | Regular | 辅助信息、时间戳 |
| code | 12px / 1.5 | Regular | 代码块 (Consolas) |

- **中文：** `Microsoft YaHei` → 系统默认 sans-serif
- **英文/代码：** `Consolas` / `Cascadia Code`

---

## 5. 动画 & 过渡系统

| 场景 | 属性 | 时长 | 曲线 | 实现方式 |
|------|------|------|------|----------|
| 窗口打开 | opacity 0→1 | 200ms | ease-out | QPropertyAnimation |
| 窗口关闭 | opacity 1→0 | 150ms | ease-in | QPropertyAnimation |
| 气泡出现 | opacity + translateY(-8→0) | 180ms | ease-out | QPropertyAnimation |
| 气泡消失 | opacity + translateY(0→8) | 150ms | ease-in | QPropertyAnimation |
| 按钮 hover | background-color | 150ms | ease | QSS transition |
| 标签切换 | crossfade | 200ms | ease-in-out | QPropertyAnimation |
| Spine 情绪切换 | animation mix/blend | 300ms | smooth blend | Spine API alpha mixing |
| 语音监听脉冲 | opacity pulsating | 1.5s ∞ | ease-in-out | QTimer + opacity |

### 5.1 实现方案

在 C++ 中使用 `QPropertyAnimation` + `QGraphicsOpacityEffect`：
- MainWindow（宠物本体）：已设置 `WA_TranslucentBackground`，可直接做 opacity 动画
- ControlPanel：需要用 `QGraphicsOpacityEffect` 包装来实现 fade-in/out
- 气泡：在 `PetWidget::paintEvent` 中根据 `m_bubbleOpacity` 属性绘制，用 QPropertyAnimation 驱动

---

## 6. 阴影层级

由于 Qt Widgets 不原生支持 box-shadow，采用以下替代：

| 级别 | 用途 | 实现 |
|------|------|------|
| elevation-1 | 卡片、气泡 | 1px border + QGraphicsDropShadowEffect(0,2,8) |
| elevation-2 | 弹出面板 | QGraphicsDropShadowEffect(0,4,16) |
| elevation-3 | 模态对话框 | QGraphicsDropShadowEffect(0,8,32) |

---

## 7. 组件改造清单

### 7.1 MainWindow
- **修复：** `pollHealth()` 中 `++m_healthRetries` 逻辑：先检查再自增，避免首次 tick 就计数
- **修复：** `showPanel()` 添加屏幕边界检测，确保 ControlPanel 不出屏
- **美化：** 添加窗口首次显示的 fade-in 动画 (200ms ease-out)
- **新增：** 窗口关闭时的 fade-out 动画 (150ms ease-in)

### 7.2 PetWidget
- **修复：** `paintEvent` 气泡三角尾部 pen/brush 状态 —— 三角填充色应与气泡背景一致
- **美化：** 气泡添加 QPropertyAnimation（opacity + translateY）
- **美化：** 气泡背景/边框改为 Cream Latte 色系
- **美化：** 监听动画使用呼吸脉冲效果

### 7.3 ChatWindow
- **修复：** `finishStreaming()` 后重置 `m_lastSender`，确保下次消息分隔线逻辑正确
- **美化：** 全面替换样式 token
- **美化：** 用户气泡色改为 `--bg-hover` (#FFF0E0)，AI 气泡改为 `--accent-soft` (#FFE0D0)
- **美化：** 输入框添加 focus 过渡动画
- **美化：** 添加 QGraphicsDropShadowEffect 到对话区卡片

### 7.4 ControlPanel
- **美化：** 窗口外框添加 18px 圆角（通过 `QPainterPath` + `setMask` 或 QSS）
- **美化：** 添加 fade-in/out 动画
- **美化：** Tab 标签全面重新设计样式

### 7.5 SettingsDialog
- **修复：** `scanCharacters()` 后自动更新 `m_animations` 列表并刷新情绪下拉框
- **美化：** 全面替换样式 token
- **美化：** GroupBox 使用弥散阴影替代 1px 边框
- **美化：** 滚动条样式更新

### 7.6 KnowledgeWindow
- **修复：** `setBaseUrl()` 中使用 `chop(1)` 替代 `while` 循环
- **美化：** 全面替换样式 token
- **美化：** 文档列表项 hover 效果更新
- **美化：** 检索结果区使用 Cream Latte 配色

### 7.7 SpriteRenderer (回退渲染器)
- **美化：** 程序化矢量绘图的配色同步更新为 Cream Latte 暖色调
- 保持 cat-ear girl 角色风格不变，仅调整色值

---

## 8. 实现架构

### 8.1 新增文件

```
frontend/src/
  ├── ThemeConstants.h    ← 全局 Design Token 定义（static constexpr）
  └── StyleSheet.h        ← 全局 QSS 样式生成器（static 方法）
```

### 8.2 修改文件（按依赖顺序）

1. `ThemeConstants.h` (新建) — Token 定义
2. `StyleSheet.h` (新建) — QSS 生成器
3. `PetWidget.cpp` — 气泡动画 + 逻辑修复
4. `ChatWindow.cpp` — 样式替换 + 流式消息修复
5. `ControlPanel.cpp` — 窗口圆角 + 动画
6. `SettingsDialog.cpp` — 样式替换 + 扫描修复
7. `KnowledgeWindow.cpp` — 样式替换 + setBaseUrl 修复
8. `MainWindow.cpp` — 窗口动画 + 定位修复 + pollHealth 修复
9. `SpriteRenderer.cpp` — 配色同步
10. `CMakeLists.txt` — 添加新文件

---

## 9. 非功能约束

- **性能：** QGraphicsDropShadowEffect 仅用于 ControlPanel 窗口层，不在每帧渲染的 PetWidget 上使用
- **兼容性：** 保持 Qt 6.x + Windows/macOS/Linux 三平台
- **回退：** 如果 Spine 资源不可用，SpriteRenderer 的表现应与新配色一致
- **不改动：** SpineRenderer、BackendClient、VoiceManager、DragHandler、MarkdownParser 的核心逻辑（仅在样式引用层面更新）

---

## 10. 验收标准

- [ ] 全局无硬编码色值，全部从 ThemeConstants 引用
- [ ] ControlPanel 首次打开有 200ms fade-in 效果
- [ ] 气泡出现/消失有 180ms/150ms 过渡动画
- [ ] 所有按钮 hover 有 150ms 颜色过渡
- [ ] 6 个逻辑问题全部修复并验证
- [ ] 各窗口在屏幕边界内正确显示
- [ ] 视觉风格统一为 Cream Latte 暖色系
- [ ] 应用启动/关闭流畅，无闪烁
