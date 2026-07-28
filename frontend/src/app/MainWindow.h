/**
 * @file    MainWindow.h
 * @brief   AniPet 桌面宠物主窗口 —— MVC 架构的组装层（Application Shell）
 * @details
 * MainWindow 是应用程序的顶层窗口和组装中心，遵循 MVC 架构原则：
 * 不再是"上帝对象"，只负责组件的创建、组装和信号连接。
 *
 * 【架构定位（MVC 组装层）】
 *   MainWindow 持有以下组件并连接它们之间的信号：
 *
 *   ┌─────────────────────────────────────────────────────┐
 *   │                    MainWindow                        │
 *   │  ┌──────────┐  ┌───────────┐  ┌──────────────────┐ │
 *   │  │ PetWidget│  │ControlPnl │  │    DataCenter    │ │
 *   │  │ (View)   │  │ (View)    │  │    (Model)       │ │
 *   │  │          │  │           │  │  ┌─────────────┐  │ │
 *   │  │ SpineRnd │  │ ChatWin   │  │  │ NetClient   │  │ │
 *   │  │ SpriteR  │  │ KnowlWin  │  │  │ ConvMgr     │  │ │
 *   │  │ DragHndl │  │ SettDlg   │  │  │ PetStatus   │  │ │
 *   │  └──────────┘  └───────────┘  │  └─────────────┘  │ │
 *   │                               └──────────────────┘ │
 *   │  ┌──────────┐  ┌───────────┐                        │
 *   │  │SpeechPlr │  │VoiceMgr   │                        │
 *   │  └──────────┘  └───────────┘                        │
 *   │  ┌─────────┐                                        │
 *   │  │SysTray  │                                        │
 *   │  └─────────┘                                        │
 *   └─────────────────────────────────────────────────────┘
 *
 * 【核心职责】
 * 1. 组件组装：创建 PetWidget + ControlPanel + DataCenter + 音频组件
 * 2. 信号连接：连接 View 信号 ↔ DataCenter 信号 ↔ 后端响应
 * 3. 托盘管理：系统托盘图标 + 右键菜单（显示面板/设置/退出）
 * 4. 窗口动画：淡入效果（fadeIn）+ 淡出关闭（fadeOutAndClose）
 * 5. 配置加载：读取 config.json → 初始化 DataCenter + 加载 Spine 角色
 *
 * 【数据流】
 *   用户输入（聊天/设置）→ ControlPanel/ChatWindow
 *   → DataCenter::sendChatMessageAsync()
 *   → NetClient → HTTP/SSE → LangGraph 后端
 *   后端响应 → NetClient → emit m_dataCenter->chatTokenReceived()
 *   → ChatWindow::appendMessage() → UI 更新
 *
 * 【窗口行为】
 * - 无边框 + 置顶（Qt::WindowStaysOnTopHint）+ 透明背景
 * - 宠物窗口大小由 PetWidget::sizeHint() 决定
 * - 控制面板在宠物窗口附近弹出
 * - 淡入淡出动画使用 QGraphicsOpacityEffect + QPropertyAnimation
 *
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\mainwidget.h
 *
 * @author  lfz-coder
 * @date    2026
 */

#pragma once

#include <QWidget>
#include <QSystemTrayIcon>
#include <QGraphicsOpacityEffect>
#include <QPropertyAnimation>

#include "pet/PetWidget.h"
#include "ui/ControlPanel.h"
#include "audio/SpeechPlayer.h"
#include "audio/VoiceManager.h"

/**
 * @class MainWindow
 * @brief AniPet 桌面宠物主窗口（MVC 组装层 / Application Shell）
 *
 * 应用程序的顶层窗口，负责所有 UI 组件和 Model 层组件的
 * 创建、组装与信号连接。本身不包含业务逻辑。
 */
class MainWindow : public QWidget
{
    Q_OBJECT

public:
    /**
     * @brief 构造主窗口
     * @param parent 父控件指针（通常为 nullptr，因为这是顶层窗口）
     *
     * 初始化顺序（严格按此顺序）：
     * 1. 设置窗口属性：无边框、置顶、透明背景、工具窗口
     * 2. 调用 initDataCenter()：创建 DataCenter（Model）并加载配置
     * 3. 调用 loadSpineFromConfig()：从配置加载 Spine 角色到 PetWidget
     * 4. 调用 setupConnections()：连接所有 View ↔ Model 信号
     * 5. 调用 setupTray()：创建系统托盘图标和右键菜单
     * 6. 调用 fadeInWindow()：播放窗口淡入动画
     *
     * 构造完成后，宠物窗口即显示在屏幕上，等待用户交互。
     */
    explicit MainWindow(QWidget *parent = nullptr);

    /**
     * @brief 析构 —— 保存会话数据、停止网络连接、释放资源
     *
     * 清理顺序：
     * 1. 保存 ConversationManager 的会话元数据到 JSON
     * 2. 取消进行中的 SSE 流（NetClient::cancelStream）
     * 3. 保存当前窗口位置到配置
     * 4. 隐藏托盘图标
     * 5. 子组件由 Qt 对象树自动析构
     */
    ~MainWindow();

protected:
    /**
     * @brief 窗口关闭事件处理 —— 淡出动画 + 最小化到托盘
     * @param event 关闭事件对象
     *
     * 行为：
     * 1. 忽略默认关闭行为（event->ignore()）
     * 2. 调用 fadeOutAndClose() 播放淡出动画
     * 3. 动画结束后调用 hide()（窗口隐藏但不退出）
     *
     * 设计意图：点击 × 按钮最小化到托盘而不退出应用，
     * 用户通过托盘菜单的"退出"来真正关闭程序。
     */
    void closeEvent(QCloseEvent *event) override;

private:
    /**
     * @brief 显示控制面板并切换到指定标签页
     * @param tab 目标标签页索引
     *        0 = ChatWindow（聊天页）
     *        1 = KnowledgeWindow（知识库页）
     *        2 = SettingsDialog（设置页）
     *
     * 行为：
     * 1. 计算面板显示位置（在宠物窗口旁边，不遮挡宠物）
     * 2. 调用 m_panel.showTab(tab) 切换页面并显示
     * 3. 若面板已显示在同一标签页，则隐藏（toggle 行为）
     *
     * 调用来源：
     * - 宠物右键菜单的"聊天"/"知识库"/"设置"菜单项
     * - 托盘菜单的对应菜单项
     * - 宠物气泡中嵌入的链接
     */
    void showPanel(int tab);

    /**
     * @brief 创建系统托盘图标和右键菜单
     *
     * 托盘菜单结构：
     *   ┌─────────────────────┐
     *   │ 💬 聊天             │ → showPanel(0)
     *   │ 📖 知识库           │ → showPanel(1)
     *   │ ⚙  设置            │ → showPanel(2)
     *   │ ─────────────────  │（分隔线）
     *   │ 💤 休眠            │ → emit sleepRequested()
     *   │ ❌ 退出            │ → qApp->quit()
     *   └─────────────────────┘
     *
     * 托盘图标：
     * - 默认使用应用内置图标（嵌入资源）
     * - 托盘图标双击 → showPanel(0)（快速打开聊天）
     * - 气泡提示：连接状态变化时（"后端已连接"/"后端断开"）
     */
    void setupTray();

    /**
     * @brief 连接所有组件的信号和槽（View ↔ Model 绑定）
     *
     * 主要连接关系：
     *
     * 【PetWidget → MainWindow → ControlPanel】
     *   PetWidget::openChatRequested       → showPanel(0)
     *   PetWidget::openKnowledgeRequested  → showPanel(1)
     *   PetWidget::openSettingsRequested   → showPanel(2)
     *   PetWidget::exitRequested           → qApp->quit()
     *   PetWidget::sleepRequested          → 宠物进入休眠动画
     *
     * 【PetWidget ↔ SpeechPlayer】
     *   PetWidget::petted                  → SpeechPlayer::play("meow")
     *   PetWidget::speechToggled           → SpeechPlayer::setEnabled()
     *   PetWidget::voiceToggled            → VoiceManager::setEnabled()
     *
     * 【DataCenter → PetWidget】
     *   DataCenter::chatTokenReceived      → PetWidget::showBubble(token)
     *   DataCenter::moodChanged            → PetWidget::applyMood()
     *   DataCenter::connectionChanged      → 托盘气泡提示
     *
     * 【DataCenter → ControlPanel → ChatWindow】
     *   DataCenter::chatTokenReceived      → ChatWindow::appendMessage()
     *   DataCenter::chatDone               → ChatWindow::finishStreaming()
     *   DataCenter::chatError              → ChatWindow 错误提示
     *   DataCenter::agentEvent             → ChatWindow 思考面板/审批栏
     *   DataCenter::conversationListUpdated → ChatWindow::setConversationList()
     *   DataCenter::conversationChanged    → ChatWindow::setConversationTitle()
     *
     * 【ControlPanel → DataCenter】
     *   ChatWindow sendInput               → DataCenter::sendChatMessageAsync()
     *   SettingsDialog::settingsChanged    → DataCenter::loadLocalConfig()
     *   SettingsDialog::spineFileSelected  → 热加载 Spine 角色
     *   KnowledgeWindow 上传/检索          → DataCenter（通过 NetClient）
     *
     * 【VoiceManager → DataCenter】
     *   VoiceManager::voiceCommandDetected → DataCenter::sendChatMessageAsync()
     */
    void setupConnections();

    /**
     * @brief 初始化 DataCenter（Model 层）并加载本地配置
     *
     * 初始化流程：
     * 1. 获取 DataCenter::instance() 单例
     * 2. 调用 DataCenter::init(conversationDataPath)
     *    - 创建 NetClient 实例
     *    - 创建 ConversationManager 并加载历史会话
     *    - 创建 PetStatus 并启动状态定时器
     * 3. 调用 DataCenter::loadLocalConfig("config.json")
     *    - 读取 API Key、宠物名称、后端地址等配置
     * 4. 连接 DataCenter 的信号到本窗口的槽函数
     * 5. 延迟 2 秒后调用 DataCenter::checkConnectionAsync()
     *    （等待后端启动完成后再做健康检查）
     */
    void initDataCenter();

    /**
     * @brief 从配置文件读取 Spine 角色路径并加载到 PetWidget
     *
     * 加载流程：
     * 1. 从 DataCenter 获取 m_spinePath（如 "assets/spine/characters/"）
     *    和 m_spineCharacter（如 "cat_girl"）
     * 2. 拼接三个文件路径：
     *    - atlasPath = spinePath + character + ".atlas"
     *    - jsonPath  = spinePath + character + ".json"
     *    - pngPath   = spinePath + character + ".png"
     * 3. 调用 m_pet.loadSpineCharacter(atlasPath, jsonPath, pngPath)
     * 4. 根据加载结果（m_spineLoaded）：
     *    - 成功 → 使用 SpineRenderer 渲染
     *    - 失败 → 自动切换到 SpriteRenderer 备用方案
     * 5. 加载情绪动画映射（从 DataCenter 的配置）
     */
    void loadSpineFromConfig();

    /**
     * @brief 播放窗口淡入动画（透明度 0 → 1）
     *
     * 实现方式：
     * - 使用 QGraphicsOpacityEffect 设置窗口初始透明度为 0
     * - 使用 QPropertyAnimation 动画化 opacity 属性
     * - 动画时长：Theme::kAnimFadeIn（200ms）
     * - 缓动曲线：QEasingCurve::OutCubic（先快后慢，更自然）
     *
     * 调用时机：
     * - 构造函数末尾（应用启动时）
     * - 从休眠模式唤醒时
     */
    void fadeInWindow();

    /**
     * @brief 播放窗口淡出动画并关闭（透明度 1 → 0）
     *
     * 实现方式：
     * - 使用 QGraphicsOpacityEffect 和 QPropertyAnimation
     * - 动画时长：Theme::kAnimFadeOut（150ms）
     * - 缓动曲线：QEasingCurve::InCubic
     * - 动画结束回调 → hide()
     *
     * 调用时机：
     * - closeEvent（点击 × 按钮时）
     * - 用户选择"退出"时（在 qApp->quit() 之前播放）
     *
     * @note 淡出动画结束后窗口调用 hide()，不销毁对象。
     * 只有托盘菜单"退出"才会真正调用 qApp->quit()。
     */
    void fadeOutAndClose();

    // ── UI 组件（MainWindow 直接持有）────────────────────
    PetWidget m_pet;
    ///< 桌面宠物控件实例（View 层核心）
    ///< 负责 Spine 动画渲染、气泡显示、鼠标交互和拖拽
    ///< 作为主窗口的中央控件，无边框透明背景

    ControlPanel m_panel;
    ///< 统一控制面板实例（View 层）
    ///< 管理聊天、知识库、设置三个功能页面
    ///< 通过 showPanel() 控制在宠物窗口旁弹出和隐藏

    QSystemTrayIcon m_tray;
    ///< 系统托盘图标
    ///< 右键菜单提供快捷操作入口
    ///< 双击托盘图标快速打开聊天面板

    SpeechPlayer m_speech;
    ///< 语音播放器实例（WAV 音效 + TTS 合成）
    ///< 用于播放宠物音效（叫声、笑声等）和 TTS 语音播报
    ///< 连接 PetWidget::petted / DataCenter::chatDone 等信号

    VoiceManager m_voiceManager;
    ///< 语音唤醒管理器实例（热键 + 预留 STT 接口）
    ///< 当前使用 F2 热键触发语音输入流程
    ///< 连接 voiceCommandDetected → DataCenter::sendChatMessageAsync

    // ── 动画 ─────────────────────────────────────────────
    QGraphicsOpacityEffect *m_windowOpacity = nullptr;
    ///< 窗口透明度效果对象
    ///< 应用于整个 MainWindow，用于实现淡入淡出动画
    ///< 在 fadeInWindow / fadeOutAndClose 中通过 QPropertyAnimation 动画化

    QPropertyAnimation *m_fadeAnim = nullptr;
    ///< 窗口淡入淡出动画控制器
    ///< 动画目标属性：QGraphicsOpacityEffect::opacity
    ///< 目标对象：m_windowOpacity
    ///< 动画范围：0.0（完全透明）→ 1.0（完全不透明）

    // ── 缓存（配置相关）─────────────────────────────────
    QString m_petName = QStringLiteral("小咪");
    ///< 宠物名称（默认 "小咪"）
    ///< 从 config.json 的 petName 字段读取
    ///< 传递给 PetWidget / ChatWindow / SpeechPlayer 用于显示和播报

    QString m_spinePath;
    ///< Spine 角色资源根目录路径
    ///< 从 config.json 的 spinePath 字段读取
    ///< 示例："assets/spine/characters/"
    ///< loadSpineFromConfig() 使用此路径拼接具体的 .atlas/.json/.png 文件路径
};
