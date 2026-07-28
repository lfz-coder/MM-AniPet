/**
 * @file    PetWidget.h
 * @brief   桌面宠物控件 —— Spine 骨骼动画渲染、气泡对话、鼠标交互与拖拽投喂
 * @details
 * AniPet 的核心视觉组件，是用户在桌面上看到的"宠物"本体。
 * 集成了动画渲染、文字气泡、交互手势和文件投喂四大功能模块。
 *
 * 【功能模块】
 *
 * 【1. 动画渲染】
 *   - 主要方案：SpineRenderer（Spine 骨骼动画，v3.8 运行时）
 *   - 备用方案：SpriteRenderer（程序化矢量绘制，cat-ear girl 风格）
 *   - 自动切换：loadSpineCharacter() 失败时切换到 m_fallback
 *   - 情绪映射：m_moodAnimations 将 PetState 映射到具体动画名称
 *
 * 【2. 气泡对话】
 *   - 显示区域：宠物头顶上方，带尾部三角的圆角气泡
 *   - 显示逻辑：showBubble(text, durationMs) → 定时器自动隐藏
 *   - 淡入淡出：m_bubbleAnim 控制透明度变化（180ms in / 150ms out）
 *   - 气泡样式：白色背景 + 圆角 + 阴影 + 宠物名字前缀
 *
 * 【3. 鼠标交互】
 *   - 单击 → emit petted()（触发宠物反应动画 + 抚摸反馈）
 *   - 双击 → emit doubleClickDetected → MainWindow::showPanel()
 *   - 右键 → 弹出上下文菜单（聊天/知识库/设置/休眠/退出）
 *   - 拖拽 → 移动窗口位置（通过 DragHandler 识别手势）
 *
 * 【4. 拖放投喂】
 *   - 接受文件拖放（setAcceptDrops(true)）
 *   - 拖入文件 → 触发 PetStatus::feed() + 显示开心动画
 *   - 支持的文件类型：任意文件（代表"食物"）
 *
 * 【5. 语音监听动画】
 *   - 监听激活时 → m_listenAnimTimer 驱动 3 点脉冲动画
 *   - 气泡显示 "..." 并循环 1/2/3 个点
 *
 * 【Q_PROPERTY】
 *   bubbleOpacity：QML/动画可访问的气泡透明度属性
 *   READ  bubbleOpacity()  → 返回 m_bubbleOpacity
 *   WRITE setBubbleOpacity() → 更新透明度并触发重绘
 *
 * @author  lfz-coder
 * @date    2026
 */

#pragma once

#include <QWidget>
#include <QMenu>
#include <QTimer>
#include <QPropertyAnimation>
#include "SpineRenderer.h"
#include "SpriteRenderer.h"
#include "DragHandler.h"

/**
 * @class PetWidget
 * @brief 桌面宠物控件（动画渲染 + 气泡对话 + 交互 + 投喂）
 *
 * 集成了 Spine 骨骼动画渲染、气泡文字显示、鼠标交互手势
 * 和文件拖放投喂功能的桌面宠物主体控件。
 * 由 MainWindow 直接持有并作为主窗口的中央控件。
 */
class PetWidget : public QWidget
{
    Q_OBJECT

    /**
     * @brief 气泡透明度属性（供 QPropertyAnimation 动画化）
     * READ  → bubbleOpacity() 返回当前透明度（0.0-1.0）
     * WRITE → setBubbleOpacity() 设置透明度并触发 update()
     *
     * 动画化此属性可在不阻塞 UI 线程的情况下实现气泡淡入淡出。
     */
    Q_PROPERTY(qreal bubbleOpacity READ bubbleOpacity WRITE setBubbleOpacity)

    /**
     * @brief 获取当前气泡透明度
     * @return 气泡透明度值（0.0 = 完全透明，1.0 = 完全不透明）
     *
     * Q_PROPERTY 的 READ 访问器，由 QPropertyAnimation 在动画过程中反复调用。
     */
    qreal bubbleOpacity() const { return m_bubbleOpacity; }

    /**
     * @brief 设置气泡透明度（Q_PROPERTY WRITE 访问器）
     * @param opacity 目标透明度值（0.0-1.0）
     *
     * 由 QPropertyAnimation 在动画过程中调用。
     * 每次调用触发 update() 重绘气泡。
     */
    void setBubbleOpacity(qreal opacity);

public:
    /**
     * @brief 构造宠物控件
     * @param parent 父控件指针，通常为 MainWindow，可为 nullptr
     *
     * 初始化工作：
     * - 设置窗口属性：无边框、透明背景、置顶、接受拖放
     * - 创建 SpineRenderer（m_renderer）和 SpriteRenderer（m_fallback）
     * - 设置默认动画映射（m_moodAnimations）
     * - 创建 DragHandler（m_dragHandler）并设置拖拽阈值
     * - 创建右键菜单（setupMenu）
     * - 创建气泡相关定时器和动画（m_bubbleTimer、m_bubbleAnim）
     * - 创建监听动画定时器（m_listenAnimTimer）
     * - 连接内部信号（renderer.frameChanged → update）
     * - 初始化随机反应文本列表（m_reactions）
     *
     * 构造完成后 Spine 尚未加载，需要调用 loadSpineCharacter()
     * 加载角色资源；在此之前使用 SpriteRenderer 备用渲染。
     */
    explicit PetWidget(QWidget *parent = nullptr);

    /**
     * @brief 在宠物头顶显示气泡文字
     * @param text 要显示的文字内容（支持换行符 \n，内部进行自动换行处理）
     *        示例："你好！今天天气不错哦~\n要一起玩吗？"
     * @param durationMs 气泡显示时长（毫秒，默认 3000ms = 3 秒）
     *        设为 0 表示不自动隐藏（需要手动调用 showBubble("") 来清除）
     *        设为 -1 表示使用默认时长
     *
     * 行为：
     * 1. 设置 m_bubbleText = text
     * 2. 启动气泡淡入动画（m_bubbleAnim，180ms 淡入，Theme::kAnimBubbleIn）
     * 3. 若 durationMs > 0，启动/重置 m_bubbleTimer
     * 4. 定时器到期后 → 启动淡出动画（150ms 淡出，Theme::kAnimBubbleOut）
     * 5. 调用 update() 触发重绘
     *
     * 气泡渲染位置：在 paintEvent 中计算，位于宠物角色上方 10px 居中。
     *
     * 调用来源：
     * - DataCenter::chatTokenReceived → showBubble(token)（流式聊天气泡显示）
     * - PetStatus::hungryAlert → showBubble("好饿啊喵~")（饥饿提醒气泡）
     * - PetStatus::boredomAlert → showBubble("好无聊...")（无聊提醒气泡）
     * - 双击宠物 → showBubble("诶嘿~")（随机反应气泡）
     *
     * @note 连续调用 showBubble 会替换当前气泡文本并重置定时器。
     */
    void showBubble(const QString &text, int durationMs = 3000);

    /**
     * @brief 设置语音监听状态（切换监听动画的启停）
     * @param active true = 进入监听模式（启动脉冲动画），false = 退出监听模式
     *
     * 监听动画：
     * - 激活时：m_listenAnimTimer 启动（~500ms 间隔）
     * - 每 tick：m_listenDots = (m_listenDots + 1) % 4（0/1/2/3 循环）
     * - 0 → 无点，1 → "."，2 → ".."，3 → "..."
     * - 气泡显示 "正在聆听{m_listenDots 个点}" + 绿色脉冲光环
     * - 停用时：定时器停止，气泡恢复原内容
     *
     * 调用来源：
     * - VoiceManager::listeningStarted → setListening(true)
     * - VoiceManager::listeningStopped → setListening(false)
     */
    void setListening(bool active);

    /**
     * @brief 返回控件的建议尺寸
     * @return 建议的控件大小（基于 Spine 角色默认尺寸或备用渲染器尺寸）
     *
     * 计算逻辑：
     * - 若 m_spineLoaded == true → m_renderer.defaultSize()
     * - 否则 → m_fallback.defaultSize()
     *
     * Qt 布局系统使用此值作为控件的 sizeHint，MainWindow 根据此值
     * 调整窗口初始大小。
     */
    QSize sizeHint() const override;

    DragHandler m_dragHandler;
    ///< 拖拽/点击手势识别器（public 以便 MainWindow 连接其信号）
    ///< 区分拖拽、单击、双击操作，处理屏幕边界约束
    ///< PetWidget 在 mouseXxxEvent 中转发鼠标事件给 m_dragHandler

signals:
    /**
     * @brief 请求打开聊天窗口信号
     *
     * 触发方式：右键菜单"聊天"、托盘菜单"聊天"。
     * MainWindow 连接此信号 → showPanel(0)。
     */
    void openChatRequested();

    /**
     * @brief 请求打开设置面板信号
     *
     * 触发方式：右键菜单"设置"、托盘菜单"设置"。
     * MainWindow 连接此信号 → showPanel(2)。
     */
    void openSettingsRequested();

    /**
     * @brief 请求切换到休眠状态信号
     *
     * 触发方式：右键菜单"休眠"。
     * MainWindow 连接此信号 → 宠物进入休眠动画 + 窗口半透明。
     */
    void sleepRequested();

    /**
     * @brief 请求退出应用程序信号
     *
     * 触发方式：右键菜单"退出"、托盘菜单"退出"。
     * MainWindow 连接此信号 → qApp->quit()。
     */
    void exitRequested();

    /**
     * @brief 宠物被抚摸信号（单击触发）
     *
     * 触发方式：DragHandler::clickDetected。
     * 连接：
     * - MainWindow → SpeechPlayer::play("meow")（播放叫声）
     * - MainWindow → PetStatus::pet()（减少无聊值）
     */
    void petted();

    /**
     * @brief 语音唤醒功能开关信号
     * @param enabled true = 用户请求启用语音唤醒，false = 禁用
     *
     * 触发方式：右键菜单"语音唤醒"勾选项切换。
     * MainWindow 连接此信号 → VoiceManager::setEnabled(enabled)。
     */
    void voiceToggled(bool enabled);

    /**
     * @brief 语音播报功能开关信号
     * @param enabled true = 用户请求启用语音播报，false = 禁用
     *
     * 触发方式：右键菜单"语音播报"勾选项切换。
     * MainWindow 连接此信号 → SpeechPlayer::setEnabled(enabled)。
     */
    void speechToggled(bool enabled);

    /**
     * @brief 请求打开知识库窗口信号
     *
     * 触发方式：右键菜单"知识库"、托盘菜单"知识库"。
     * MainWindow 连接此信号 → showPanel(1)。
     */
    void openKnowledgeRequested();

protected:
    /**
     * @brief 绘制控件内容（重写 QWidget::paintEvent）
     * @param event 绘制事件对象（包含需要重绘的区域）
     *
     * 绘制顺序（从底到顶）：
     * 1. 背景填充（透明 —— 无背景，桌面透视）
     * 2. 宠物角色渲染：
     *    - 若 m_spineLoaded → m_renderer.paint(&painter, bounds)
     *    - 否则 → m_fallback.paint(&painter, bounds)
     * 3. 气泡绘制（若 m_bubbleOpacity > 0）：
     *    - 圆角矩形气泡（白色填充 + 阴影效果）
     *    - 气泡文字（自动换行、多行支持的 QPainter::drawText）
     *    - 气泡尾部三角（指向宠物角色）
     *    - 气泡整体透明度由 m_bubbleOpacity 控制
     * 4. 监听动画绘制（若 m_listening == true）：
     *    - 绿色脉冲光环（QRadialGradient + alpha 动画）
     *    - "正在聆听..." + 点动画
     */
    void paintEvent(QPaintEvent *event) override;

    /**
     * @brief 鼠标按下事件处理 —— 转发给 DragHandler
     * @param event 鼠标事件对象
     *
     * 调用 m_dragHandler.handlePress(event->globalPos())
     * 开始手势识别（记录按下位置，重置拖拽状态）。
     */
    void mousePressEvent(QMouseEvent *event) override;

    /**
     * @brief 鼠标移动事件处理 —— 转发给 DragHandler + 执行窗口移动
     * @param event 鼠标事件对象
     *
     * 流程：
     * 1. 调用 m_dragHandler.handleMove(globalPos, &delta)
     * 2. 若返回 true（拖拽中）：
     *    a. 获取 window() 指针
     *    b. 计算新位置 = window()->pos() + delta
     *    c. 调用 m_dragHandler.clampToScreen(newPos) 确保不超出屏幕
     *    d. window()->move(clampedPos)
     */
    void mouseMoveEvent(QMouseEvent *event) override;

    /**
     * @brief 鼠标释放事件处理 —— 转发给 DragHandler
     * @param event 鼠标事件对象
     *
     * 调用 m_dragHandler.handleRelease()
     * 根据手势结果发射 clickDetected / doubleClickDetected / dragEnded 信号。
     */
    void mouseReleaseEvent(QMouseEvent *event) override;

private:
    /**
     * @brief 初始化右键上下文菜单
     *
     * 菜单结构（可配置的 QAction 列表）：
     *   ┌──────────────────────────┐
     *   │ 💬 打开聊天        (C)   │ → emit openChatRequested()
     *   │ 📖 知识库          (K)   │ → emit openKnowledgeRequested()
     *   │ ⚙  设置            (S)   │ → emit openSettingsRequested()
     *   │ ──────────────────────── │
     *   │ 🎤 语音唤醒   [✓]       │ → emit voiceToggled(checked)
     *   │ 🔊 语音播报   [✓]       │ → emit speechToggled(checked)
     *   │ ──────────────────────── │
     *   │ 💤 进入休眠              │ → emit sleepRequested()
     *   │ ❌ 退出 AniPet           │ → emit exitRequested()
     *   └──────────────────────────┘
     *
     * 方括号 [✓] 表示可勾选菜单项（QAction::Checkable）。
     * 初始状态从 VoiceManager 和 SpeechPlayer 的当前设置同步。
     */
    void setupMenu();

    /**
     * @brief 处理单击交互（在 DragHandler::clickDetected 信号后调用）
     *
     * 行为：
     * 1. 从 m_reactions 列表中随机选取一条反应文本
     * 2. 调用 showBubble(reactionText, 2000) 显示 2 秒
     * 3. 调用 playReaction() 触发动画反馈
     * 4. emit petted() → 播放音效 + 更新 PetStatus
     *
     * 反应文本列表：{"诶嘿~", "喵！", "不要戳我啦~", "好开心喵~", "哼!"}
     */
    void onSingleClick();

    /**
     * @brief 播放当前情绪对应的反应动画
     *
     * 行为：
     * - 从 m_moodAnimations 查找当前情绪的动画名称
     * - 若找到 → m_renderer.playAnimation(animName, false)（不循环，播放一次）
     * - 若未找到 → 使用 m_renderer 默认的反应动画
     *
     * 调用时机：
     * - 用户单击宠物（onSingleClick）
     * - 用户抚摸宠物（petted 信号触发）
     * - 情绪变化后的短暂动画（如悲伤→转圈摇头）
     */
    void playReaction();

    SpineRenderer m_renderer;
    ///< Spine 骨骼动画渲染器实例（主要渲染方案）
    ///< 持有 spine-cpp v3.8 运行时的所有对象
    ///< 与 m_fallback 互斥：m_spineLoaded == true 时使用此渲染器

    SpriteRenderer m_fallback;
    ///< 程序化矢量渲染器实例（备用渲染方案）
    ///< 当 Spine 加载失败时自动切换到此渲染器
    ///< 使用 QPainter 基本图元绘制 cat-ear girl 风格角色

    bool m_spineLoaded = false;
    ///< Spine 角色是否成功加载
    ///< true → paintEvent 使用 m_renderer，false → 使用 m_fallback
    ///< 由 loadSpineCharacter() 的返回值设置

    QMap<SpineRenderer::PetState, QString> m_moodAnimations;
    ///< 情绪状态到 Spine 动画名称的映射表
    ///< 示例：{Idle: "idle", Happy: "happy_anim", Sad: "sad_anim", Sleep: "sleep"}
    ///< 在 loadSpineFromConfig() 完成后从 DataCenter 同步初始值
    ///< 在 SettingsDialog::settingsChanged 时更新
    ///< playReaction() 和 applyMood() 使用此映射查找对应动画

public:
    /**
     * @brief 加载 Spine 角色资源
     * @param atlasPath Spine atlas 文件路径（.atlas 或 .atlas.txt）
     * @param jsonPath Spine skeleton JSON 文件路径（.json）
     * @param pngPath Spine 纹理图片文件路径（.png）
     * @return true = 加载成功，false = 任一环节失败
     *
     * 加载流程：
     * 1. 调用 m_renderer.loadCharacter(atlasPath, jsonPath, pngPath)
     * 2. 根据返回值设置 m_spineLoaded
     * 3. 若加载成功 → 调用 getAnimationNames() 获取可用动画列表
     * 4. 调用 update() 触发重绘（立即切换到 Spine 渲染）
     *
     * 调用来源：
     * - MainWindow::loadSpineFromConfig()（应用启动时）
     * - SettingsDialog::spineFileSelected（用户手动选择新角色时）
     *
     * @note 此方法允许运行时热切换角色，无需重启应用。
     */
    bool loadSpineCharacter(const QString &atlasPath, const QString &jsonPath,
                            const QString &pngPath);

    /**
     * @brief 获取当前角色的所有可用动画名称
     * @return 动画名称字符串列表
     *
     * 委托调用：m_renderer.getAnimationNames()
     * 用途：设置面板中填充情绪动画映射的动画下拉框。
     */
    QStringList getAnimationNames() const { return m_renderer.getAnimationNames(); }

    /**
     * @brief 应用宠物情绪状态（切换动画）
     * @param mood 要设置的情绪状态（SpineRenderer::PetState 枚举值）
     *
     * 行为：
     * 1. 从 m_moodAnimations 查找 mood 对应的动画名称
     * 2. 若找到 → m_renderer.setState(mood)
     *             m_renderer.playAnimation(animName, true)  // 循环播放
     * 3. 若未找到 → 仍设置状态但使用默认 Idle 动画
     *
     * 调用来源：
     * - DataCenter::moodChanged → PetWidget::applyMood()
     * - PetStatus 情绪变化时由 DataCenter 转发
     */
    void applyMood(SpineRenderer::PetState mood);

    /**
     * @brief 设置情绪状态对应的动画名称（更新映射表）
     * @param mood 情绪状态键
     * @param animName 对应的 Spine 动画名称
     *
     * 行为：m_moodAnimations[mood] = animName
     *
     * 调用来源：
     * - SettingsDialog 中用户配置情绪动画映射时
     * - 从 config.json 加载情绪映射配置时
     *
     * @note 此方法不触发动画切换，只更新映射表。
     * 如需立即生效，调用者需随后调用 applyMood(mood)。
     */
    void setMoodAnimation(SpineRenderer::PetState mood, const QString &animName);

    /**
     * @brief 获取情绪动画映射表的只读副本
     * @return 情绪到动画名称的映射表
     *
     * 用途：SettingsDialog 读取当前映射以填充 UI 控件。
     */
    QMap<SpineRenderer::PetState, QString> moodAnimations() const { return m_moodAnimations; }

    QMenu m_menu;
    ///< 右键上下文菜单实例
    ///< 在 setupMenu() 中创建，在 mouseReleaseEvent 中右键触发弹出

    QString m_bubbleText;
    ///< 当前气泡中显示的文本内容
    ///< showBubble(text) 设置，定时器到期后保留为空但气泡隐藏

    QTimer m_bubbleTimer;
    ///< 气泡自动隐藏定时器（单次触发，非循环）
    ///< showBubble() 时启动，到期后启动淡出动画
    ///< 连续调用 showBubble() 会重置此定时器

    QStringList m_reactions = {"诶嘿~", "喵！", "不要戳我啦~", "好开心喵~", "哼!"};
    ///< 随机反应文本列表
    ///< 用户单击宠物时从列表中随机选取一条显示在气泡中
    ///< 可扩展为从配置文件加载自定义反应文本

    bool m_listening = false;
    ///< 是否处于语音监听状态
    ///< setListening(true) 设为 true，启动监听脉冲动画
    ///< setListening(false) 设为 false，停止动画

    QTimer m_listenAnimTimer;
    ///< 语音监听脉冲动画定时器（~500ms 间隔）
    ///< 激活时驱动 m_listenDots 循环，实现 "..." 点动画效果

    int m_listenDots = 0;
    ///< 语音监听状态的点动画计数（0-3 循环）
    ///< 0 = 无点，1 = "."，2 = ".."，3 = "..."
    ///< 在 paintEvent 中渲染为气泡提示文字的一部分

    QPropertyAnimation m_bubbleAnim;
    ///< 气泡透明度渐变动画控制器
    ///< 目标属性：PetWidget::bubbleOpacity (Q_PROPERTY)
    ///< 淡入 180ms（Theme::kAnimBubbleIn），淡出 150ms（Theme::kAnimBubbleOut）
    ///< 缓动曲线：QEasingCurve::InOutQuad

    qreal m_bubbleOpacity = 0.0;
    ///< 当前气泡透明度值（0.0 = 完全透明，1.0 = 完全不透明）
    ///< 由 m_bubbleAnim 在动画过程中通过 setBubbleOpacity() 修改
    ///< paintEvent 中读取此值控制气泡整体透明度

    int m_bubbleTranslateY = 0;
    ///< 气泡 Y 轴偏移量（像素），用于实现气泡弹性弹出/收回效果
    ///< 正数 = 向下偏移，负数 = 向上偏移
    ///< 可在气泡动画中结合 QPropertyAnimation 实现上下弹性效果
};
