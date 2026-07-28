/**
 * @file    ControlPanel.h
 * @brief   统一控制面板 —— 横向边栏导航 + QStackedWidget 多页面 + 可拖拽标题栏
 * @details
 * AniPet 的主控制面板，是三个功能页面的容器和导航枢纽。
 * 采用经典的"左侧边栏 + 右侧内容区"布局，由 MainWindow 直接持有。
 *
 * 【布局结构】
 *   ┌─────────────────────────────────────────────┐
 *   │  标题栏  │  AniPet 控制面板         [×] 关闭 │  ← m_titleBar（可拖拽）
 *   ├────┬─────┴──────────────────────────────────┤
 *   │ 💬 │                                        │
 *   │ 📖 │         QStackedWidget                 │  ← 内容区
 *   │ ⚙  │   ┌──── ChatWindow    (index=0)    ┐   │
 *   │    │   ├──── KnowledgeWindow(index=1)   ┤   │
 *   │边栏│   └──── SettingsDialog (index=2)   ┘   │
 *   └────┴────────────────────────────────────────┘
 *
 * 【三个子页面】
 * - ChatWindow（索引 0）：聊天对话界面，SSE 流式响应、思考面板、审批交互
 * - KnowledgeWindow（索引 1）：知识库管理，文档上传、URL 导入、全文检索
 * - SettingsDialog（索引 2）：系统设置，宠物配置、AI 提供商、Spine 模型、情绪映射
 *
 * 【导航交互】
 * - 边栏按钮点击 → switchPage(index) → QStackedWidget::setCurrentIndex()
 * - highlightButton(index) 高亮当前选中按钮，移除其他按钮的高亮样式
 * - showTab(index) 是外部入口，由 MainWindow::showPanel() 调用
 *
 * 【子页面获取】
 * - chat() / knowledge() / settings() 返回子页面指针
 * - MainWindow 通过 m_panel.chat() 获取 ChatWindow 以连接 DataCenter 信号
 * - 子页面作为成员变量直接内嵌（非指针），生命周期与 ControlPanel 绑定
 *
 * 【窗口行为】
 * - closeEvent → hide()，不销毁（由 MainWindow 管理显示/隐藏）
 * - Esc 键 → hide()
 * - 标题栏拖拽：mousePressEvent 记录起始位置，mouseMoveEvent 计算偏移并移动
 *
 * @author  AniPet Team
 * @date    2025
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

/**
 * @class ControlPanel
 * @brief 统一控制面板（横向边栏导航 + 堆叠多页面容器）
 *
 * 管理聊天、知识库、设置三个功能页面的显示切换。
 * 提供可拖拽标题栏和边栏导航按钮组。
 * 由 MainWindow 直接持有并管理其显示/隐藏位置。
 */
class ControlPanel : public QWidget
{
    Q_OBJECT

public:
    /**
     * @brief 构造控制面板
     * @param parent 父控件指针，通常为 MainWindow，可为 nullptr
     *
     * 初始化工作：
     * - 创建标题栏（m_titleBar）：标题文字 + 关闭按钮
     * - 创建边栏（m_sidebar）：3 个导航按钮（聊天 💬 / 知识库 📖 / 设置 ⚙）
     * - 创建内容区（m_stack）：QStackedWidget 托管 ChatWindow / KnowledgeWindow / SettingsDialog
     * - 设置默认显示聊天页（m_currentIndex = 0）
     * - 设置窗口标志为无边框（Qt::FramelessWindowHint）
     * - 应用 Theme 命名空间中的样式常量
     */
    explicit ControlPanel(QWidget *parent = nullptr);

    /**
     * @brief 获取聊天页面指针
     * @return ChatWindow 实例的指针（非空，生命周期与 ControlPanel 绑定）
     *
     * MainWindow 通过此方法获取 ChatWindow 以：
     * - 连接 DataCenter 信号到 ChatWindow 的槽函数（chatTokenReceived → appendMessage 等）
     * - 设置宠物名称
     * - 管理会话列表
     */
    ChatWindow *chat()       { return &m_chat; }

    /**
     * @brief 获取设置页面指针
     * @return SettingsDialog 实例的指针（非空，生命周期与 ControlPanel 绑定）
     *
     * MainWindow 通过此方法获取 SettingsDialog 以：
     * - 加载并显示当前配置（API Key、宠物名称、Spine 路径等）
     * - 连接 settingsChanged 信号到配置持久化逻辑
     * - 连接 spineFileSelected 信号到 Spine 角色热加载
     */
    SettingsDialog *settings() { return &m_settings; }

    /**
     * @brief 获取知识库页面指针
     * @return KnowledgeWindow 实例的指针（非空，生命周期与 ControlPanel 绑定）
     *
     * MainWindow 通过此方法获取 KnowledgeWindow 以：
     * - 连接后端知识库 API 响应信号
     * - 刷新文档列表
     */
    KnowledgeWindow *knowledge() { return &m_knowledge; }

    /**
     * @brief 切换到指定标签页并显示面板
     * @param index 目标标签页索引
     *        - 0 = ChatWindow（聊天页）
     *        - 1 = KnowledgeWindow（知识库页）
     *        - 2 = SettingsDialog（设置页）
     *
     * 行为：
     * 1. 调用 switchPage(index) 切换 QStackedWidget 当前页
     * 2. 调用 highlightButton(index) 更新边栏按钮高亮
     * 3. 更新 m_currentIndex
     * 4. 确保面板可见（若当前隐藏则显示）
     *
     * 调用来源：
     * - MainWindow::showPanel(tab)  —— 托盘菜单 / 右键菜单触发
     * - 宠物气泡中嵌入的链接（如 "打开设置"）
     */
    void showTab(int index);

protected:
    /**
     * @brief 窗口关闭事件处理 —— 隐藏而非销毁
     * @param e 关闭事件对象
     *
     * 重写默认关闭行为：调用 hide() 并忽略事件。
     * 面板显示/隐藏由 MainWindow 管理（通过托盘菜单、宠物右键菜单等），
     * 点击 × 仅做隐藏，不销毁控件。
     */
    void closeEvent(QCloseEvent *e) override;

    /**
     * @brief 键盘事件处理
     * @param e 键盘事件对象
     *
     * 快捷键：
     * - Esc → 隐藏面板（调用 hide()）
     */
    void keyPressEvent(QKeyEvent *e) override;

    /**
     * @brief 鼠标按下事件处理 —— 记录标题栏拖拽起始位置
     * @param e 鼠标事件对象
     *
     * 在标题栏区域（m_titleBar）按下鼠标左键时，
     * 记录全局鼠标位置到 m_dragPos，为 mouseMoveEvent 中的
     * 无边框窗口拖拽提供基准坐标。
     * 在非标题栏区域按下不触发拖拽。
     */
    void mousePressEvent(QMouseEvent *e) override;

    /**
     * @brief 鼠标移动事件处理 —— 执行无边框窗口拖拽
     * @param e 鼠标事件对象
     *
     * 当鼠标左键按下且 m_dragPos 有效时：
     * 1. 计算当前全局位置与 m_dragPos 的偏移量 (dx, dy)
     * 2. 调用 window()->move(x + dx, y + dy) 移动窗口
     * 3. 更新 m_dragPos 为当前位置
     */
    void mouseMoveEvent(QMouseEvent *e) override;

private:
    /**
     * @brief 切换 QStackedWidget 到指定页面
     * @param index 目标页面索引（0=聊天, 1=知识库, 2=设置）
     *
     * 切换后 QStackedWidget 会隐藏旧页面并显示新页面，
     * 旧页面的状态（聊天记录、表单内容等）保持不丢失。
     */
    void switchPage(int index);

    /**
     * @brief 高亮指定索引的导航按钮，移除其他按钮的高亮样式
     * @param index 要高亮的按钮索引
     *
     * 实现方式：
     * - 遍历 m_navBtns 列表
     * - 对 index 位置的按钮应用活动样式（深色背景 + 左侧强调色边框）
     * - 对其他按钮应用默认样式（浅色背景、无边框）
     */
    void highlightButton(int index);

    /**
     * @brief 创建导航按钮控件
     * @param icon 按钮图标字符（emoji，如 "💬"、"📖"、"⚙"）
     * @param label 按钮文字标签（如 "聊天"、"知识库"、"设置"）
     * @return 创建好的 QPushButton 指针（调用者不需要接管所有权）
     *
     * 创建的按钮样式：
     * - 图标 + 文字水平布局
     * - 固定高度、圆角、hover 时变色
     * - 默认状态为未选中样式
     *
     * 调用时机：构造函数初始化阶段，为每个标签页创建一个导航按钮。
     */
    QPushButton *makeNavBtn(const QString &icon, const QString &label);

    // ── 标题栏 ──────────────────────────────
    QWidget m_titleBar;
    ///< 标题栏容器，位于面板顶部，支持拖拽
    ///< 水平布局包含：m_titleLabel（左侧） + 弹性空间 + m_closeBtn（右侧）
    ///< 固定高度约 36px，背景色使用 Theme::kAccent

    QLabel m_titleLabel;
    ///< 标题文字标签，显示 "AniPet 控制面板"
    ///< 字体大小使用 Theme::kFontH1，颜色为白色（在深色标题栏上）

    QPushButton m_closeBtn;
    ///< 关闭按钮（× 图标），位于标题栏右侧
    ///< 点击触发 close() → closeEvent() → hide()
    ///< hover 时背景变红（Theme::kDanger）

    // ── 边栏导航 ────────────────────────────
    QWidget m_sidebar;
    ///< 边栏容器，位于面板左侧
    ///< 垂直布局包含 m_navBtns 中的 3 个导航按钮
    ///< 固定宽度约 60px，背景色使用 Theme::kBgCard

    QList<QPushButton *> m_navBtns;
    ///< 导航按钮列表，按索引顺序：聊天(0) → 知识库(1) → 设置(2)
    ///< 每个按钮由 makeNavBtn() 创建，点击时调用 switchPage() + highlightButton()

    // ── 内容区 ──────────────────────────────
    QStackedWidget m_stack;
    ///< 堆叠页面容器，管理三个子页面的显示切换
    ///< 同一时间只显示一个子页面，通过 setCurrentIndex() 切换
    ///< 包含的子页面（按添加顺序）：
    ///<   index 0 → m_chat    (ChatWindow)
    ///<   index 1 → m_knowledge (KnowledgeWindow)
    ///<   index 2 → m_settings  (SettingsDialog)

    ChatWindow m_chat;
    ///< 聊天页面实例（索引 0）
    ///< 作为 ControlPanel 的成员变量直接内嵌（非指针/非动态分配）
    ///< 生命周期与 ControlPanel 绑定，构造和析构自动管理

    SettingsDialog m_settings;
    ///< 设置页面实例（索引 1）
    ///< 作为成员变量直接内嵌，生命周期与 ControlPanel 绑定

    KnowledgeWindow m_knowledge;
    ///< 知识库页面实例（索引 2）
    ///< 作为成员变量直接内嵌，生命周期与 ControlPanel 绑定

    // ── 拖拽 ────────────────────────────────
    QPoint m_dragPos;
    ///< 窗口拖拽的基准鼠标位置（全局屏幕坐标）
    ///< 在 mousePressEvent 中记录，在 mouseMoveEvent 中用于计算偏移
    ///< 仅在鼠标左键按下于标题栏区域时有效

    int m_currentIndex = 0;
    ///< 当前显示的标签页索引（初始值为 0 = 聊天页）
    ///< showTab() / switchPage() 调用时更新
    ///< 用于程序启动时恢复上次打开的标签页
};
