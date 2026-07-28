/**
 * @file    ConversationManager.h
 * @brief   会话管理器 —— 多会话元数据存储、切换、Sliding Window + Score 优雅淘汰
 * @details
 * MVC 架构中的 Model 层辅助组件，由 DataCenter 持有。
 * 负责管理所有聊天会话的元数据和持久化，不直接访问 NetClient。
 *
 * 【会话元数据（ConversationMeta）】
 *   每个会话记录以下 5 个维度的信息：
 *   - threadId        → 后端线程 UUID（主键）
 *   - title           → 会话标题（取首条用户消息摘要）
 *   - createdAt       → 创建时间戳
 *   - lastAccessedAt  → 最近访问时间戳
 *   - messageCount    → 消息总数（用于评分和排序）
 *
 * 【持久化机制】
 *   - load(path)  → 从 JSON 文件读取会话列表
 *   - save()      → 将会话列表序列化为 JSON 并写回文件
 *   - 文件格式：[{ "threadId": "...", "title": "...", ... }, ...]
 *   - 每次 addConversation / switchToConversation / recordMessage 后自动调用 save()
 *
 * 【淘汰策略（Sliding Window + Score）】
 *   当会话数量超过 MAX_CONVERSATIONS（20）时，pruneIfNeeded() 自动淘汰低分会话。
 *
 *   评分公式（scoreOf）：
 *     score = 10.0 / (days_since_last_access + 1) + messageCount * 0.2
 *     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^     ^^^^^^^^^^^^^^^
 *     时效性因子（近期活跃加分）              内容丰富度因子（消息多加分）
 *
 *   设计理念：
 *   - 既保留最近活跃的会话（Sliding Window），也奖励内容丰富但有深度的对话（Score）
 *   - 分母 +1 防止除以零（当天访问时 days_since_access = 0）
 *   - 消息数系数 0.2 保证时效性权重远大于消息数（10.0 >> 0.2 * messageCount）
 *   - 举例：昨天访问的 50 条消息会话（10/2+10=15） >  7 天前访问的 100 条消息会话（10/8+20=21.25）
 *
 * 【与前端 UI 的关系】
 *   ConversationManager 只管理元数据（线程 ID + 标题），
 *   消息历史由 LangGraph 后端持久化存储（通过 threadId 查询）。
 *   切换会话时，前端通过 DataCenter → NetClient 重新拉取历史消息。
 *
 * @author  AniPet Team
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QString>
#include <QDateTime>
#include <QJsonObject>
#include <QJsonArray>
#include <QList>

/**
 * @struct ConversationMeta
 * @brief 单个会话的元数据结构体
 *
 * 存储会话的标识符、标题和统计信息。
 * 用于会话列表展示（UI）和淘汰策略评分（pruneIfNeeded）。
 */
struct ConversationMeta {
    QString threadId;
    ///< 后端线程唯一标识符（UUID 格式，不带花括号）
    ///< 由 NetClient::createNewThread() 生成，作为会话的主键
    ///< 用于在 LangGraph 后端查询消息历史和 checkpoints

    QString title;
    ///< 会话标题，取第一条用户消息的前 30 个字符作为摘要
    ///< 示例："今天天气怎么样"、"帮我写一段 Python 代码"
    ///< 首次创建时为 "新会话"，收到首条消息后由 recordMessage() 更新

    QDateTime createdAt;
    ///< 会话创建时间（addConversation 调用时的本地时间）
    ///< 用于会话列表排序（默认按创建时间倒序）

    QDateTime lastAccessedAt;
    ///< 会话最近访问时间（switchToConversation 或 recordMessage 时更新）
    ///< 用于淘汰评分中的时效性因子计算（days_since_last_access）
    ///< 注：初始值与 createdAt 相同

    int messageCount = 0;
    ///< 会话中的消息总数（用户消息 + AI 回复均计数）
    ///< 由 recordMessage() 每次调用时递增
    ///< 用于淘汰评分中的内容丰富度因子
};

/**
 * @class ConversationManager
 * @brief 会话管理器（元数据存储 + 切换管理 + 自动淘汰）
 *
 * 维护所有聊天会话的元数据列表，提供会话的 CRUD 操作、
 * 持久化存储和基于评分的自动淘汰机制。
 *
 * 典型使用流程：
 * @code
 *   ConversationManager mgr;
 *   mgr.load("conversations.json");            // 启动时加载
 *   mgr.addConversation(threadId, "新会话");    // 新建会话
 *   mgr.switchToConversation(threadId);         // 切换会话
 *   mgr.recordMessage("你好", true);            // 记录消息
 *   mgr.pruneIfNeeded();                        // 检查是否需要淘汰
 *   mgr.save();                                 // 退出时保存
 * @endcode
 */
class ConversationManager : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造会话管理器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化状态：
     * - m_conversations 为空列表
     * - m_currentThreadId 为空字符串
     * - m_dataPath 为空（需调用 load() 设置路径并加载数据）
     */
    explicit ConversationManager(QObject *parent = nullptr);

    /**
     * @brief 从 JSON 文件加载会话元数据列表
     * @param path JSON 文件的完整路径（如 "data/conversations.json"）
     *
     * 加载逻辑：
     * 1. 记录 m_dataPath = path（后续 save() 使用同一路径）
     * 2. 打开文件，若不存在则跳过（首次启动）
     * 3. 读取 JSON 数组：[{threadId, title, createdAt, lastAccessedAt, messageCount}, ...]
     * 4. 解析每个元素为 ConversationMeta 结构体
     * 5. 按 lastAccessedAt 降序排序（最近访问的排在前面）
     * 6. 若列表非空，设置 m_currentThreadId = 第一项的 threadId
     *
     * 容错处理：
     * - 文件不存在 → 静默跳过，会话列表保持为空
     * - JSON 格式错误 → emit 警告信号，尝试部分加载
     * - 单个会话数据不完整 → 跳过该条目，继续加载其他
     *
     * @note 此方法应在应用启动时、DataCenter::init() 中调用
     */
    void load(const QString &path);

    /**
     * @brief 将会话元数据列表保存到 JSON 文件
     *
     * 保存逻辑：
     * 1. 序列化 m_conversations 为 QJsonArray
     * 2. 写入到 m_dataPath 指定的文件
     * 3. 使用 QJsonDocument::Compact 格式（单行，节省空间）
     *
     * 自动调用时机（每次以下操作后自动保存）：
     * - addConversation()  → 新增会话
     * - switchToConversation() → 更新 lastAccessedAt
     * - recordMessage() → 更新 messageCount
     *
     * @note 此方法在每次状态变更时自动调用，外部通常无需手动调用
     */
    void save();

    // —— 会话操作 ——————————————————————————————————————

    /**
     * @brief 获取当前活跃会话的线程 ID
     * @return 当前线程 UUID 字符串，若无活跃会话则返回空字符串
     */
    QString currentThreadId() const { return m_currentThreadId; }

    /**
     * @brief 设置当前活跃会话的线程 ID
     * @param id 要设置为活跃的线程 UUID
     *
     * 仅修改 m_currentThreadId 内部状态，不触发信号、不调用 save()。
     * 通常在 switchToConversation() 内部调用。
     */
    void setCurrentThreadId(const QString &id) { m_currentThreadId = id; }

    /**
     * @brief 获取所有已知会话的线程 ID 列表
     * @return 所有线程 ID 的字符串列表
     *
     * 返回的列表与 m_conversations 顺序一致（按 lastAccessedAt 降序），
     * 用于填充 ChatWindow 的会话下拉选择框。
     */
    QStringList allThreadIds() const;

    /**
     * @brief 获取指定会话的元数据
     * @param threadId 要查询的线程 UUID
     * @return 对应的 ConversationMeta 结构体
     *
     * 若 threadId 不存在于列表中，返回默认构造的空 ConversationMeta。
     * 调用前应先用 allThreadIds() 检查是否存在。
     */
    ConversationMeta meta(const QString &threadId) const;

    /**
     * @brief 获取所有会话的元数据列表
     * @return 所有 ConversationMeta 的列表（按 lastAccessedAt 降序排列）
     *
     * 用于会话列表 UI 渲染（标题、时间、消息数）。
     */
    QList<ConversationMeta> listConversations() const;

    /**
     * @brief 添加新会话到列表
     * @param threadId 后端生成的新线程 UUID
     * @param title 会话标题（通常为 "新会话"，后续由 recordMessage 更新为实际内容摘要）
     *
     * 行为：
     * 1. 创建 ConversationMeta{threadId, title, now, now, 0}
     * 2. 插入到 m_conversations 列表头部
     * 3. 设置 m_currentThreadId = threadId
     * 4. 调用 save() 持久化
     * 5. emit conversationListUpdated()
     */
    void addConversation(const QString &threadId, const QString &title);

    /**
     * @brief 切换到指定会话
     * @param threadId 要切换到的目标线程 UUID
     *
     * 行为：
     * 1. 在 m_conversations 中查找匹配的 threadId
     * 2. 若找到 → 更新其 lastAccessedAt 为当前时间
     * 3. 设置 m_currentThreadId = threadId
     * 4. 设置 NetClient::setThreadId(threadId)（由 DataCenter 中转）
     * 5. 调用 save() 持久化
     * 6. emit conversationChanged(threadId, title)
     *
     * 若 threadId 不存在于列表中，什么都不做。
     */
    void switchToConversation(const QString &threadId);

    /**
     * @brief 记录一条消息（更新当前会话的标题和消息计数）
     * @param message 消息文本内容
     * @param isUser 是否为用户消息（true = 用户，false = AI）
     *
     * 行为：
     * - 递增 m_currentThreadId 对应会话的 messageCount
     * - 若 isUser == true 且当前会话标题为 "新会话"：
     *   取 message 的前 30 个字符作为新标题
     * - 更新 lastAccessedAt 为当前时间
     * - 调用 save() 持久化
     *
     * 调用时机：
     * - 每次用户发送消息后
     * - AI 回复完成后
     */
    void recordMessage(const QString &message, bool isUser);

    // —— 淘汰策略 ——————————————————————————————————————

    /// 最大保留会话数，超过此阈值时触发淘汰
    static constexpr int MAX_CONVERSATIONS = 20;

    /**
     * @brief 检查会话数量，若超过 MAX_CONVERSATIONS 则淘汰低分会话
     *
     * 淘汰流程：
     * 1. 若 m_conversations.size() <= MAX_CONVERSATIONS → 直接返回
     * 2. 对所有会话调用 scoreOf() 计算评分
     * 3. 按评分升序排序
     * 4. 从列表中删除评分最低的 N 个会话（N = size - MAX_CONVERSATIONS）
     * 5. 保留的会话按原顺序（lastAccessedAt 降序）
     * 6. 调用 save() 持久化
     *
     * 调用时机：
     * - 每次 addConversation() 之后自动调用
     *
     * @note 当前活跃会话（m_currentThreadId）不会被淘汰，
     * 即使其评分在所有会话中最低
     */
    void pruneIfNeeded();

signals:
    /**
     * @brief 当前活跃会话已变更信号
     * @param threadId 新活跃会话的线程 UUID
     * @param title 新活跃会话的标题
     *
     * 发射时机：switchToConversation() 成功切换后。
     * UI 层（ChatWindow）连接此信号以更新当前会话标题和加载历史消息。
     */
    void conversationChanged(const QString &threadId, const QString &title);

    /**
     * @brief 会话列表已更新信号
     *
     * 发射时机：
     * - addConversation() 添加新会话后
     * - pruneIfNeeded() 淘汰旧会话后
     *
     * UI 层连接此信号以刷新会话下拉框和列表。
     */
    void conversationListUpdated();

private:
    /**
     * @brief 计算会话的淘汰评分（Sliding Window + Score 策略）
     * @param m 要评分的会话元数据（const 引用）
     * @return 综合评分（double），分数越低越容易被淘汰
     *
     * 评分公式：
     *   score = 10.0 / (days_since_access + 1) + messageCount * 0.2
     *
     * 参数说明：
     * - days_since_access = lastAccessedAt 距离当前时间的天数差（浮点数）
     * - +1 防止除零：当天访问时 days_since_access ≈ 0，score ≈ 10.0
     * - 10.0 是时效性基准权重：当天访问的会话至少获得 10 分
     * - messageCount * 0.2 是内容权重：100 条消息额外加 20 分
     *
     * 评分曲线：
     * - 今天访问、50 条消息：10/1 + 10 = 20.0
     * - 昨天访问、50 条消息：10/2 + 10 = 15.0
     * - 3 天前访问、50 条消息：10/4 + 10 = 12.5
     * - 7 天前访问、100 条消息：10/8 + 20 = 21.25（内容多但旧）
     * - 今天访问、5 条消息：10/1 + 1 = 11.0
     *
     * 设计意图：确保昨天有深度交流的会话不会被今天新开的简短会话轻易挤掉。
     */
    double scoreOf(const ConversationMeta &m) const;

    QList<ConversationMeta> m_conversations;
    ///< 所有会话元数据的列表，按 lastAccessedAt 降序排列（最近访问的在前）
    ///< 最大容量受 MAX_CONVERSATIONS 限制，超出时自动淘汰
    ///< 列表顺序决定了 ChatWindow 下拉框的显示顺序

    QString m_currentThreadId;
    ///< 当前活跃会话的线程 UUID
    ///< 切换会话时更新，NetClient 使用此 ID 构造 API 请求路径
    ///< 应用启动时从列表第一项加载（最近访问的会话）

    QString m_dataPath;
    ///< 会话元数据持久化文件的完整路径
    ///< 由 load(path) 设置，save() 使用同一路径写入
    ///< 示例："data/conversations.json"
};
