/**
 * @file    PetStatus.h
 * @brief   宠物状态机 —— 饥饿、无聊、情绪的综合模拟与管理
 * @details
 * 模拟桌面宠物的生理需求与情感状态，是 MVC 架构中 Model 层的
 * 核心辅助组件（由 DataCenter 持有）。通过定时 tick 驱动状态衰减，
 * 并根据外部互动（喂食、抚摸）实时调整状态值。
 *
 * 【核心状态值】
 * —————————————————————————————————————
 *   饥饿值 m_hunger（0-100）
 *     - 100 = 饱腹状态（初始值）
 *     - 0   = 极度饥饿
 *     - 每 tick 衰减 1 点（约每 2 秒）
 *     - < 30 触发 hungryAlert 信号
 *     - feed() 调用后重置为 100
 *
 *   无聊值 m_boredom（0-100）
 *     - 0   = 充实状态（初始值）
 *     - 100 = 极度无聊
 *     - 每 tick 增长 1 点（约每 2 秒）
 *     - > 70 触发 boredomAlert 信号
 *     - pet() 调用后减少 15 点（不低于 0）
 *
 * 【情绪映射逻辑】
 *   evaluateMood() 根据 hunger + boredom 综合判断：
 *   - hunger < 20      → Hungry（饥饿，最高优先级）
 *   - boredom > 80     → Bored（无聊）
 *   - hunger < 50      → Sad（有点饿，情绪低落）
 *   - 其他              → Idle（正常待机）
 *
 * 【防重复告警】
 *   m_hungryAlerted / m_boredomAlerted 标志位确保
 *   每个阈值跨越事件只触发一次告警信号，直到状态恢复正常
 *   （通过互动或等待自然恢复）后才重置标志位。
 *
 * 【定时器配置】
 *   m_timer 每 2000ms 触发一次 tick()，
 *   可通过 setTickInterval() 调整。
 *
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QTimer>
#include "pet/SpineRenderer.h"

/**
 * @class PetStatus
 * @brief 宠物状态机（饥饿 / 无聊 / 情绪的完整模拟）
 *
 * 维护宠物的生理和情感状态，通过定时衰减 + 外部互动
 * 驱动状态变化。状态变化通过信号通知 DataCenter，
 * 进而驱动 UI 层的动画切换和气泡提醒。
 *
 * 典型使用流程：
 * @code
 *   PetStatus status;
 *   connect(&status, &PetStatus::hungryAlert,  []{ qDebug() << "宠物饿了!"; });
 *   connect(&status, &PetStatus::moodChanged, [](auto m){ qDebug() << "情绪变化:" << m; });
 *   // 定时器自动运行...
 *   status.feed();  // 用户喂食 → 饥饿值恢复
 *   status.pet();   // 用户抚摸 → 无聊值下降
 * @endcode
 */
class PetStatus : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造宠物状态机
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作：
     * - 设置 m_hunger = 100（饱腹）、m_boredom = 0（充实）
     * - 设置 m_hungryAlerted = false、m_boredomAlerted = false
     * - 启动 m_timer，每 2000ms 触发一次 tick()
     *
     * 注意：构造函数会立即启动定时器，状态衰减从构造那一刻开始。
     */
    explicit PetStatus(QObject *parent = nullptr);

public slots:
    /**
     * @brief 投喂宠物 —— 重置饥饿值为满值，清除饥饿告警
     *
     * 调用效果：
     * - m_hunger 被设置为 100（完全饱腹）
     * - m_hungryAlerted 重置为 false（允许下次饥饿时再次告警）
     * - 重新评估情绪状态，若情绪有变化则发射 moodChanged()
     *
     * 触发来源：
     * - 用户右键菜单点击"喂食"
     * - 用户拖拽文件到宠物窗口（文件投喂）
     * - 知识库摄入完成后自动喂食作为奖励
     * - 定时自动喂食（广播/提醒触发）
     */
    void feed();

    /**
     * @brief 抚摸宠物 —— 减少无聊值，提升情绪
     *
     * 调用效果：
     * - m_boredom 减少 15 点（不低于 0）
     * - 若之前 m_boredom > 70 且减少后 ≤ 70，重置 m_boredomAlerted
     * - 重新评估情绪状态，若情绪有变化则发射 moodChanged()
     *
     * 触发来源：
     * - 用户单击宠物（PetWidget → DragHandler::clickDetected → petted 信号）
     * - 用户发送聊天消息后自动抚摸（增加互动感）
     */
    void pet();

signals:
    /**
     * @brief 饥饿警报信号
     *
     * 发射条件：m_hunger 首次降至 30 以下，且 m_hungryAlerted == false。
     * 发射后 m_hungryAlerted 设为 true，防止重复告警。
     * 直到 feed() 被调用后标志位才重置。
     *
     * UI 响应：
     * - 宠物显示饥饿动画（揉肚子）
     * - 气泡提示"好饿啊喵~"
     * - 可能触发自动语音"主人，我饿了！"
     */
    void hungryAlert();

    /**
     * @brief 无聊警报信号
     *
     * 发射条件：m_boredom 首次超过 70，且 m_boredomAlerted == false。
     * 发射后 m_boredomAlerted 设为 true，防止重复告警。
     * 直到 pet() 被调用后标志位才重置。
     *
     * UI 响应：
     * - 宠物显示无聊动画（打哈欠/转圈）
     * - 气泡提示"好无聊啊..."
     * - 可能触发自动广播（主动发起聊天）
     */
    void boredomAlert();

    /**
     * @brief 情绪状态变更信号
     * @param mood 新的情绪状态（SpineRenderer::PetState 枚举值）
     *
     * 发射时机：每次 tick() 结束后，若 evaluateMood() 结果与上次不同，
     * 或 feed() / pet() 导致情绪变化时。
     *
     * 接收者：DataCenter 转发给 PetWidget → PetWidget::applyMood()
     * → SpineRenderer::setState() → 切换骨骼动画。
     */
    void moodChanged(SpineRenderer::PetState mood);

private slots:
    /**
     * @brief 定时 tick —— 驱动状态衰减的核心循环
     *
     * 每 2000ms 由 m_timer 触发一次，执行以下步骤：
     * 1. 饥饿衰减：m_hunger -= 1（不低于 0）
     * 2. 无聊增长：m_boredom += 1（不高于 100）
     * 3. 检查告警阈值：
     *    - 若 m_hunger < 30 && !m_hungryAlerted → emit hungryAlert()
     *    - 若 m_boredom > 70 && !m_boredomAlerted → emit boredomAlert()
     * 4. 重新评估情绪：调用 evaluateMood()
     * 5. 若情绪变化 → emit moodChanged(newMood)
     */
    void tick();

private:
    /**
     * @brief 根据当前饥饿值和无聊值综合评估情绪状态
     * @return 计算出的情绪状态枚举值
     *
     * 评估规则（按优先级从高到低）：
     * 1. m_hunger < 20  → PetState::Hungry  （饥饿优先于一切）
     * 2. m_boredom > 80 → PetState::Bored   （极度无聊）
     * 3. m_hunger < 50  → PetState::Sad     （有点饿，情绪低落）
     * 4. 其他情况       → PetState::Idle    （正常待机）
     *
     * 注：当前映射较简单，后续可扩展更多情绪维度
     * （如根据时间、天气、主人互动频率等）。
     */
    SpineRenderer::PetState evaluateMood() const;

    QTimer m_timer;
    ///< 状态更新定时器，每 2000ms 触发一次 tick()
    ///< 在构造函数中启动，伴随 PetStatus 整个生命周期

    int m_hunger = 100;
    ///< 当前饥饿值（0-100）
    ///< 100 = 饱腹（初始值），0 = 极度饥饿
    ///< 每 tick 衰减 1 点，feed() 调用后重置为 100
    ///< 降至 30 以下触发 hungryAlert，降至 20 以下影响情绪

    int m_boredom = 0;
    ///< 当前无聊值（0-100）
    ///< 0 = 充实（初始值），100 = 极度无聊
    ///< 每 tick 增长 1 点，pet() 调用后减少 15 点
    ///< 超过 70 触发 boredomAlert，超过 80 影响情绪

    bool m_hungryAlerted = false;
    ///< 饥饿告警是否已触发（防重复标志位）
    ///< 设为 true 后阻止重复发射 hungryAlert()
    ///< feed() 调用后重置为 false

    bool m_boredomAlerted = false;
    ///< 无聊告警是否已触发（防重复标志位）
    ///< 设为 true 后阻止重复发射 boredomAlert()
    ///< pet() 调用后重置为 false
};
