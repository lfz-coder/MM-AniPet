/**
 * @file    ChatWindow.h
 * @brief   聊天窗口 —— SSE 流式对话渲染、Agent 思考面板、Human-in-the-loop 审批交互、会话切换
 * @details
 * AniPet 的核心对话界面组件，由 ControlPanel 的 QStackedWidget 托管。
 * 提供完整的 AI 聊天体验，包含以下功能模块：
 *
 * 【消息渲染】
 * - 用户消息和 AI 回复以双色气泡形式渲染
 * - 消息内容经过 MarkdownParser::toHtml() 转换，支持富文本
 * - SSE 流式响应实时追加，finishStreaming() 后冻结为最终消息
 *
 * 【流式追加机制】
 * - appendMessage(sender, text, isStreaming=true) 进入流式模式
 * - 首次调用创建气泡锚点（m_streamAnchor），记录在 QTextEdit 中的位置
 * - 后续调用替换锚点之后的内容，实现"打字机"效果
 * - finishStreaming() 退出流式模式，内容固定，后续消息正常追加
 *
 * 【思考面板】
 * - 琥珀色（#FFF8F0）可滚动面板，位于聊天区上方
 * - 以 QScrollArea + QWidget 卡片流形式展示 Agent 思考过程
 * - 事件驱动：每收到 upates/custom SSE 事件即插入对应小卡片
 * - 自动滚到底部，完成后保留本轮全过程供回溯
 *
 * 【审批交互（Human-in-the-loop）】
 * - 当 Agent 执行敏感操作（如发送邮件、调用外部 API）时显示审批栏
 * - 用户点击"批准"或"拒绝"按钮后通过 DataCenter::resumeRunAsync() 返回决策
 * - 审批栏自动隐藏，待审批 ID 通过 m_pendingApprovalId 跟踪
 *
 * 【会话管理】
 * - 顶部会话栏：标题 + 下拉选择框 + 新建按钮
 * - 下拉框列出所有历史会话，选中项切换时切换后端 threadId
 * - 新建按钮触发 DataCenter::newConversationAsync()
 *
 * 【窗口行为】
 * - 无边框窗口，通过 m_dragPos 实现点击拖拽
 * - closeEvent 隐藏而非销毁（由 ControlPanel 管理生命周期）
 * - Esc 键关闭、Enter 键发送消息
 *
 * 架构说明：本窗口不直接访问 NetClient，所有后端通信
 * 通过 DataCenter 信号驱动，遵循 MVC 单向数据流。
 *
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QComboBox>
#include <QFrame>
#include <QScrollArea>
#include <QVBoxLayout>
#include <QGraphicsDropShadowEffect>

/**
 * @class ChatWindow
 * @brief 聊天窗口（流式对话 + Agent 思考面板 + 审批交互 + 多会话管理）
 *
 * 完整的 AI 对话界面，负责消息的渲染、流式更新、
 * 思考过程可视化和 Human-in-the-loop 审批交互。
 * 通过 ControlPanel 的边栏导航进行切换。
 */
class ChatWindow : public QWidget
{
    Q_OBJECT

public:
    /**
     * @brief 构造聊天窗口
     * @param parent 父控件指针，通常为 ControlPanel 的 QStackedWidget，可为 nullptr
     *
     * 初始化工作：
     * - 创建会话管理栏（标题 + 下拉框 + 新建按钮）
     * - 创建聊天日志区（QTextEdit，只读，HTML 渲染）
     * - 创建思考面板（琥珀色，初始隐藏）
     * - 创建消息输入框 + 发送按钮
     * - 创建审批栏（初始隐藏，含批准/拒绝按钮）
     * - 设置窗口阴影效果（QGraphicsDropShadowEffect）
     * - 连接内部信号槽（发送按钮 → sendInput、Enter 键 → sendInput 等）
     */
    explicit ChatWindow(QWidget *parent = nullptr);

    /**
     * @brief 追加一条聊天消息到对话日志区
     * @param sender 发送者标识字符串
     *        - "user" → 渲染为用户气泡（右对齐、蓝色背景）
     *        - 其他值（如宠物名 "小咪"）→ 渲染为 AI 气泡（左对齐、灰色背景）
     * @param text 消息文本内容（Markdown 格式）
     *        内部通过 MarkdownParser::toHtml(text) 转换为 HTML 后渲染
     *        支持标题、代码块、粗体、斜体、链接、列表等 Markdown 语法
     * @param isStreaming 是否为流式追加模式（默认 false）
     *        - false（普通模式）：直接追加一条新气泡到文档末尾
     *        - true（流式模式）：首次调用时创建气泡锚点并记录位置到 m_streamAnchor，
     *          后续同 sender 的调用会替换锚点之后的内容，实现逐字刷新效果
     *
     * 流式模式的生命周期：
     * 1. 第一次 appendMessage("小咪", "你好", true) → 创建锚点，显示"你好"
     * 2. 第二次 appendMessage("小咪", "你好！今天", true) → 替换锚点后内容为"你好！今天"
     * 3. 第三次 appendMessage("小咪", "你好！今天天气不错", true) → 继续替换
     * 4. finishStreaming() → 退出流式模式，内容固定
     *
     * @note 流式模式下 sender 必须保持一致，切换 sender 会自动结束之前的流
     * @note 气泡颜色由 sender 决定：sender == "user" 时使用蓝色系，否则为灰色系
     */
    void appendMessage(const QString &sender, const QString &text, bool isStreaming = false);

    /**
     * @brief 结束当前流式响应，将流内容固定为最终消息
     *
     * 调用效果：
     * - 设置 m_streamingActive = false
     * - 重置 m_streamAnchor = -1
     * - 清空 m_currentStream 缓冲区
     * - 后续 appendMessage() 调用将正常追加新气泡
     *
     * 调用时机：
     * - SSE 流接收到 "end" 事件时
     * - 用户手动取消流式响应时
     * - 网络错误导致流中断时
     *
     * @note 必须在每次流式响应结束时调用，否则后续消息会覆盖流内容
     */
    void finishStreaming();

    /**
     * @brief 设置宠物名称，用于 AI 消息的发送者标签和思考面板标题
     * @param name 宠物名称字符串（如 "小咪"、"大橘"）
     *
     * 影响范围：
     * - AI 消息气泡的发送者标签显示为 name
     * - 思考面板标题更新为 "🤔 {name} 正在思考..."
     * - 内部存储到 m_petName 供 appendMessage() 和 appendThinking() 使用
     *
     * 调用时机：
     * - 应用启动时从 config.json 读取宠物名称
     * - 用户在设置面板修改宠物名称后
     */
    void setPetName(const QString &name);

    /**
     * @brief 清空聊天记录和思考面板内容
     *
     * 调用效果：
     * - 清空 m_chatLog（QTextEdit::clear()）
     * - 清空 m_thinkingLog（QTextEdit::clear()）
     * - 重置所有流式状态（m_streamingActive / m_streamAnchor / m_currentStream）
     * - 隐藏思考面板和审批栏
     *
     * 调用时机：
     * - 用户点击"新建会话"按钮时
     * - 切换到不同会话时
     *
     * @note 此操作不可撤销，清空后无法恢复聊天记录
     */
    void clearChat();

    /**
     * @brief 追加一条 Agent 思考步骤到思考面板
     * @param icon 步骤图标字符（emoji 或 Unicode 符号）
     *        常用值："🔧"（工具调用）、"💭"（推理）、"🔍"（检索）、"📖"（阅读）
     * @param text 步骤描述文本，用于在思考面板日志区显示一行条目
     *        格式示例："正在调用 search_knowledge 工具..."
     * @param color 步骤文字颜色（CSS 颜色值，默认 "#FF8A65" 琥珀色）
     *        可传入不同颜色区分步骤类型，如工具调用用橙色、错误用红色
     *
     * 调用效果：
     * - 若思考面板当前隐藏（m_thinkingVisible == false），自动显示面板
     * - 在 m_thinkingLog 末尾追加一条格式为 "{icon} {text}" 的彩色条目
     * - 自动滚动到面板底部
     *
     * 调用时机：
     * - SSE 流接收到 "thinking" 事件时
     * - Agent 执行工具调用前后
     *
     * @note 每次 appendMessage() 或 finishThinking() 调用之间可以多次调用此方法
     * @see finishThinking() 结束思考序列
     */
    void appendThinking(const QString &icon, const QString &text, const QString &color = QStringLiteral("#FF8A65"));

    /**
     * @brief 结束思考步骤序列
     *
     * 调用效果：
     * - 在思考面板末尾追加 "✨ 思考完毕" 标记
     * - 面板不自动隐藏，保留本轮全过程供用户回溯
     */
    void finishThinking();

    /**
     * @brief 追加工具执行卡片（嵌入思考面板）
     * @param name 工具名称
     * @param status 执行状态："success" | "error"
     * @param preview 结果预览文本（≤120 字符截断）
     * @param latency 执行耗时（毫秒字符串）
     *
     * 卡片包含：工具名、状态图标、耗时、结果预览（等宽字体区域）
     * 成功=绿色左边框，失败=红色左边框
     */
    void appendToolCard(const QString &name, const QString &status,
                        const QString &preview, const QString &latency);

    /**
     * @brief 追加模型推理卡片（嵌入思考面板）
     * @param inputTokens 输入 token 数
     * @param outputTokens 输出 token 数
     * @param latency 推理耗时（毫秒字符串）
     * @param toolCount 本轮工具调用次数
     *
     * 卡片包含：📥输入 📤输出 ⚡耗时 🔧调用次数
     */
    void appendModelCard(int inputTokens, int outputTokens,
                         const QString &latency, int toolCount);

    /**
     * @brief 追加情感解析卡片（嵌入思考面板）
     * @param emotion 情感类型："joy"/"love"/"praise"/"surprise"/"thinking"/"sad"/"angry"/"sleepy"/"greet"
     */
    void appendEmotionCard(const QString &emotion);

    /**
     * @brief 追加防御介入卡片（嵌入思考面板）
     * @param level 卡死等级 (1-4)
     * @param step 触发时的步数
     */
    void appendDefenseCard(int level, int step);

    /**
     * @brief 追加节点状态更新行（嵌入思考面板）
     * @param node LangGraph 节点名（如 think/tools/chat/finalize）
     * @param updatesPreview 状态更新预览文本
     */
    void appendStateUpdate(const QString &node, const QString &updatesPreview);

    /**
     * @brief 追加审批交互卡片（嵌入思考卡片流，含 approve/edit/reject 按钮）
     * @param approvalId 审批 ID（用于 resumeRunAsync 回传）
     * @param tool 触发审批的工具名称
     * @param params 工具参数 JSON 字符串
     */
    void appendInterruptCard(const QString &approvalId, const QString &tool,
                             const QString &params);

    /**
     * @brief 显示审批栏，等待用户批准或拒绝敏感操作
     * @param approvalId 审批标识 ID（由后端中断机制生成，用于 resumeRunAsync 回传）
     *        此 ID 存储在 m_pendingApprovalId 中，用户操作时附带到恢复请求中
     * @param tool 触发审批的工具名称
     *        示例："send_email"、"delete_file"、"make_api_call"
     * @param params 工具参数摘要（人类可读的简短描述）
     *        示例："{ \"to\": \"user@example.com\", \"subject\": \"...\" }"
     *
     * 调用效果：
     * - 在聊天区底部显示审批栏
     * - 审批栏包含：操作描述文字 + 参数摘要 + "✓ 批准"按钮 + "✗ 拒绝"按钮
     * - 批准按钮 → DataCenter::resumeRunAsync(true)
     * - 拒绝按钮 → DataCenter::resumeRunAsync(false)
     * - 任一按钮点击后自动调用 clearApproval() 隐藏审批栏
     *
     * 调用时机：
     * - SSE 流接收到 "approval_required" 事件时
     */
    void showApproval(const QString &approvalId, const QString &tool, const QString &params);

    /**
     * @brief 隐藏审批栏并清空待审批状态
     *
     * 调用效果：
     * - 隐藏 m_approvalBar 控件
     * - 清空 m_pendingApprovalId
     * - 重置审批按钮为可用状态
     *
     * 调用时机：
     * - 用户点击批准/拒绝按钮后
     * - 流式聊天被取消或出错时
     */
    void clearApproval();

    /**
     * @brief 设置会话列表数据
     * @param titles 所有历史会话的标题列表（按创建时间排序）
     *        每个标题对应一条用户消息的首句摘要
     * @param currentIndex 当前选中会话在列表中的索引（从 0 开始）
     *        用于在下拉框中高亮当前项
     *
     * 调用效果：
     * - 清空并重新填充 m_convCombo 下拉框
     * - 设置下拉框当前选中项为 titles[currentIndex]
     * - 更新 m_convTitle 显示当前会话标题
     *
     * 调用时机：
     * - DataCenter::conversationListUpdated 信号触发时
     * - 新建会话或切换会话后
     */
    void setConversationList(const QStringList &titles, int currentIndex);

    /**
     * @brief 设置当前会话标题
     * @param title 会话标题文本（用户首条消息摘要）
     *
     * 调用效果：
     * - 更新 m_convTitle 标签文本
     * - 窗口标题同步更新为 "AniPet - {title}"
     *
     * 调用时机：
     * - 用户发送第一条消息后，后端返回会话标题
     * - 切换到已有会话时加载历史标题
     */
    void setConversationTitle(const QString &title);

protected:
    /**
     * @brief 窗口关闭事件处理 —— 隐藏窗口而非销毁
     * @param event 关闭事件对象
     *
     * 重写默认关闭行为：调用 hide() 隐藏窗口并忽略事件，
     * 防止 QStackedWidget 切换页面时触发控件销毁。
     * 窗口生命周期由 ControlPanel 管理。
     */
    void closeEvent(QCloseEvent *event) override;

    /**
     * @brief 键盘按下事件处理
     * @param event 键盘事件对象
     *
     * 快捷键映射：
     * - Enter / Return（无 Shift）→ 调用 sendInput() 发送消息
     * - Shift + Enter → 在输入框中插入换行符（不发送）
     * - Esc → 隐藏聊天窗口
     */
    void keyPressEvent(QKeyEvent *event) override;

    /**
     * @brief 鼠标按下事件处理 —— 记录拖拽起始位置
     * @param event 鼠标事件对象
     *
     * 记录全局鼠标位置到 m_dragPos，为 mouseMoveEvent 中的
     * 无边框窗口拖拽提供基准坐标。
     */
    void mousePressEvent(QMouseEvent *event) override;

    /**
     * @brief 鼠标移动事件处理 —— 执行无边框窗口拖拽
     * @param event 鼠标事件对象
     *
     * 计算鼠标当前位置与 m_dragPos 的偏移量，
     * 调用 window()->move() 移动窗口并更新 m_dragPos。
     * 仅在鼠标左键按下期间生效。
     */
    void mouseMoveEvent(QMouseEvent *event) override;

private:
    /**
     * @brief 发送输入框中的消息内容
     *
     * 工作流程：
     * 1. 获取 m_input 中的文本，去除首尾空白
     * 2. 若文本为空则返回
     * 3. 若 m_streamingActive == true（上一条流还未结束），先取消当前流
     * 4. 清空输入框
     * 5. 调用 insertBubble("user", escapedText) 在聊天区渲染用户气泡
     * 6. 通过 DataCenter::instance()->sendChatMessageAsync(text) 发送到后端
     *
     * @note 此方法由 Enter 键和发送按钮的 clicked 信号触发
     */
    void sendInput();

    /**
     * @brief 在聊天日志区插入一条 HTML 格式的气泡消息
     * @param sender 发送者标识（"user" = 用户蓝色气泡，其他 = AI 灰色气泡）
     * @param htmlContent 已转义的 HTML 消息内容（由 MarkdownParser::toHtml() 生成）
     */
    void insertBubble(const QString &sender, const QString &htmlContent);

    /**
     * @brief 确保思考面板可见，首次调用时自动清空并显示
     */
    void _ensureThinkingVisible();

    /**
     * @brief 清空思考卡片流中的所有卡片（保留底部弹簧）
     */
    void _clearThinkingCards();

    /**
     * @brief 向卡片流末尾添加一张卡片，并自动滚到底部
     * @param card 卡片 QWidget（由工厂函数 new 出来）
     */
    void _addThinkingCard(QWidget *card);

    // ── 会话管理栏 ─────────────────────────────────
    QWidget m_convBar;
    ///< 会话管理工具栏容器，位于聊天区顶部
    ///< 水平布局包含：m_convTitle + 弹性空间 + m_convCombo + m_newConvBtn

    QLabel m_convTitle;
    ///< 当前会话标题标签，显示在会话栏左侧
    ///< 默认文本："新会话"，由 setConversationTitle() 更新

    QPushButton m_newConvBtn;
    ///< "新建会话"按钮（+ 图标）
    ///< 点击后触发 DataCenter::newConversationAsync() → 清空聊天 → 新 threadId

    QComboBox m_convCombo;
    ///< 会话历史下拉选择框
    ///< 列出所有历史会话标题，选中项变更时触发会话切换
    ///< 数据由 setConversationList() 填充

    QTextEdit m_chatLog;
    ///< 聊天日志只读文本区（HTML 渲染模式）
    ///< 所有消息气泡以 HTML 格式追加到此控件
    ///< 设置为只读（readOnly = true），禁止用户直接编辑

    // ── 琥珀色思考卡片流 ────────────────────────────
    QWidget m_thinkingPanel;
    ///< 思考面板容器，位于聊天区和输入框之间

    QLabel m_thinkingTitle;
    ///< 思考面板标题标签

    QScrollArea m_thinkingScroll;
    ///< 卡片流滚动区域

    QWidget m_thinkingCards;
    ///< 卡片容器（QScrollArea 的内容 widget）

    QVBoxLayout *m_thinkingCardLayout = nullptr;
    ///< 卡片容器的垂直布局，所有 QFrame 卡片添加到此处

    bool m_thinkingVisible = false;
    ///< 思考面板可见性，首次 append 时自动显示

    QLineEdit m_input;
    ///< 用户消息输入框（单行）
    ///< Enter 键（无 Shift）触发 sendInput()
    ///< Shift+Enter 插入换行符
    ///< 占位文本："输入消息，Enter 发送..."

    QPushButton m_sendBtn;
    ///< 发送按钮（↑ 图标）
    ///< 点击触发 sendInput()
    ///< 流式响应进行中时变为止生成按钮（× 图标），点击取消流

    // ── 审批栏 ──────────────────────────────────────
    QWidget m_approvalBar;
    ///< 审批栏容器，位于输入框上方
    ///< 初始隐藏，showApproval() 时显示
    ///< 包含审批提示文字 + 参数摘要 + 批准/拒绝按钮

    QLabel m_approvalLabel;
    ///< 审批提示文字标签
    ///< 显示格式："Agent 请求执行：{tool}\n参数：{params}"
    ///< showApproval() 时更新内容

    QPushButton m_approveBtn;
    ///< "批准"按钮（绿色，✓ 图标）
    ///< 点击后调用 DataCenter::resumeRunAsync(true) 并隐藏审批栏

    QPushButton m_rejectBtn;
    ///< "拒绝"按钮（红色，✗ 图标）
    ///< 点击后调用 DataCenter::resumeRunAsync(false) 并隐藏审批栏

    QString m_pendingApprovalId;
    ///< 当前待审批操作的唯一标识 ID
    ///< 由 showApproval() 的参数 approvalId 设置
    ///< clearApproval() 后清空

    // ── 流式状态 ────────────────────────────────────
    QString m_currentStream;
    ///< 当前流式消息的累积文本缓冲区
    ///< 每次 appendMessage(sender, text, true) 时更新为最新 text
    ///< finishStreaming() 后清空

    bool m_streamingActive = false;
    ///< 是否处于活跃流式响应状态
    ///< true → appendMessage() 使用流式替换模式
    ///< false → appendMessage() 使用普通追加模式

    int m_streamAnchor = -1;
    ///< 流式气泡在 QTextEdit 文档中的光标位置锚点
    ///< -1 表示当前无流式锚点
    ///< 流式模式下在此位置之后的内容会被替换为新的流式文本

    QString m_petName;
    ///< 当前宠物名称缓存
    ///< 用于 AI 消息的发送者标签和思考面板标题
    ///< 由 setPetName() 设置

    QString m_lastSender;
    ///< 上一条消息的发送者标识
    ///< 用于判断是否需要合并气泡（同一发送者的连续消息共用气泡）
    ///< 当 sender 变更时，先 finishStreaming() 再开始新气泡

    QGraphicsDropShadowEffect *m_shadow;
    ///< 窗口阴影效果实例
    ///< 在构造函数中创建并绑定到 this
    ///< 使用 Theme::kShadow1Blur/Offset/Alpha 常量配置阴影参数

    QPoint m_dragPos;
    ///< 无边框窗口拖拽的起始鼠标位置（全局坐标）
    ///< 在 mousePressEvent 中记录，在 mouseMoveEvent 中计算偏移并移动窗口
};
