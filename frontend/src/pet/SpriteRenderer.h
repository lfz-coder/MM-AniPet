/**
 * @file    SpriteRenderer.h
 * @brief   回退用程序化矢量精灵渲染器 —— Spine 骨骼动画不可用时的备用方案
 * @details
 * 当 Spine 骨骼动画资源无法加载时（文件缺失、格式不兼容、运行时库错误等），
 * 作为降级方案提供程序化矢量绘制的宠物角色渲染。
 *
 * 【设计动机】
 * - 保障用户体验连续性：即使 Spine 资源出问题，宠物仍然可见且可交互
 * - 零外部依赖：纯 QPainter 程序化绘制，不需要任何第三方库或外部文件
 * - 状态兼容：使用与 SpineRenderer 相同的 PetState 枚举，无缝切换
 *
 * 【渲染方式】
 * - drawFallback() 使用 QPainter 基本图元绘制 cat-ear girl 风格角色
 * - 绘制元素：圆形（头、眼睛）、三角形（猫耳）、弧线（嘴）、椭圆（身体）
 * - 颜色：基于主题色（Theme::kAccent）和状态调整
 * - 动画：通过切换帧索引（m_currentFrame）实现简易帧动画
 *
 * 【帧动画】
 * - 使用 m_timer（~500ms）驱动 advanceFrame()
 * - m_currentFrame 在 0-3 之间循环
 * - paint() 中根据 m_currentFrame 微调绘制参数（如眨眼、耳朵抖动）
 *
 * 【状态视觉反馈】
 * - Idle：正常表情，眼睛睁开
 * - Happy：嘴角上翘，脸颊粉红
 * - Sad：嘴角下垂，眼角泪水
 * - Sleep：闭眼，缓慢呼吸缩放
 * - Hungry：肚子咕噜效果，眼睛变 >< 形状
 * - Excited：放大，跳跃效果
 *
 * 使用场景：
 * @code
 *   SpriteRenderer fallback;
 *   fallback.setState(spineRenderer->currentState()); // 保持状态同步
 *   fallback.paint(&painter, bounds);                 // 替换 spineRenderer->paint()
 * @endcode
 *
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QPainter>
#include <QTimer>
#include "SpineRenderer.h"

/**
 * @class SpriteRenderer
 * @brief 程序化矢量精灵渲染器（Spine 骨骼动画的回退方案）
 *
 * 当 SpineRenderer 加载失败（m_spineLoaded == false）时，
 * PetWidget 自动切换到本渲染器。使用 QPainter 基本图元
 * 绘制简化版的 cat-ear girl 风格宠物角色，确保用户始终
 * 能看到宠物并进行交互。
 *
 * 使用 SpineRenderer::PetState 枚举保持状态一致，
 * 便于在 Spine 恢复时无缝切换回去。
 */
class SpriteRenderer : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造精灵渲染器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作：
     * - 设置 m_state = SpineRenderer::Idle（默认待机状态）
     * - 启动 m_timer 帧刷新定时器（~500ms 间隔，比 Spine 60FPS 慢很多）
     * - 设置 m_currentFrame = 0
     *
     * 注意：程序化渲染不需要加载外部文件，构造后即可使用。
     */
    explicit SpriteRenderer(QObject *parent = nullptr);

    /**
     * @brief 设置当前情绪/状态（影响程序化绘制的角色表情和姿态）
     * @param state 情绪状态（SpineRenderer::PetState 枚举值）
     *
     * 视觉映射：
     * - Idle      → 正常表情，缓慢眨眼
     * - Walk      → 身体左右微摆
     * - Sleep     → 闭眼，身体缩小，呼吸节奏
     * - Happy     → 嘴角上翘，脸颊粉红圆晕，星星眼
     * - Sad       → 嘴角下垂，眼角蓝色泪滴
     * - Hungry    → 眼睛变 >< 形，肚子上有咕噜纹理
     * - Bored     → 半睁眼，歪头
     * - Excited   → 放大 10%，跳跃位移效果
     * - Shy       → 脸颊红晕加深，微微后缩
     * - Surprised → 眼睛放大，嘴巴 O 形
     *
     * 调用时机：PetWidget::applyMood() 中，与 SpineRenderer 同步调用。
     */
    void setState(SpineRenderer::PetState state);

    /**
     * @brief 获取当前渲染状态
     * @return 当前情绪状态枚举值
     *
     * 用途：在切换回 SpineRenderer 时传递当前状态。
     */
    SpineRenderer::PetState currentState() const;

    /**
     * @brief 将当前帧绘制到指定的 QPainter 目标
     * @param painter 目标 QPainter 对象（必须处于活跃状态）
     * @param bounds 目标绘制矩形区域
     *        渲染内容会在此矩形内居中适配
     *
     * 绘制流程：
     * 1. 保存 painter 状态（save/restore）
     * 2. 将 painter 原点平移到 bounds 中心
     * 3. 应用当前状态的变换（缩放、旋转、位移）
     * 4. 调用 drawFallback() 绘制角色图形
     * 5. 恢复 painter 状态
     *
     * 调用时机：PetWidget::paintEvent → renderer.paint(&painter, rect())
     *
     * @note 与 SpineRenderer::paint() 接口一致，便于替换。
     */
    void paint(QPainter *painter, const QRect &bounds);

    /**
     * @brief 获取默认渲染尺寸
     * @return 建议的渲染区域尺寸（宽度 200、高度 250）
     *
     * 此尺寸与 cat-ear girl 角色的设计比例一致。
     * PetWidget::sizeHint() 使用此尺寸确定窗口初始大小。
     */
    QSize defaultSize() const;

signals:
    /**
     * @brief 帧已更新信号（需要触发重绘）
     *
     * 发射时机：advanceFrame() 完成后（m_currentFrame 递增）。
     * PetWidget 连接此信号 → update() → paintEvent → paint()。
     *
     * 帧率：~2 FPS（500ms 间隔），比 Spine 慢得多。
     */
    void frameChanged();

private slots:
    /**
     * @brief 推进到下一帧
     *
     * 由 m_timer（~500ms 间隔）触发：
     * 1. m_currentFrame = (m_currentFrame + 1) % 4（0-3 循环）
     * 2. emit frameChanged() → 触发重绘
     *
     * 帧序列示例（Idle 状态）：
     *   帧 0：眼睛全开
     *   帧 1：眼睛半闭
     *   帧 2：眼睛全闭（眨眼）
     *   帧 3：眼睛半开
     */
    void advanceFrame();

private:
    /**
     * @brief 使用 QPainter 基本图元绘制 cat-ear girl 风格宠物角色
     * @param painter QPainter 对象（原点已在渲染区域中心）
     * @param bounds 渲染区域边界
     *
     * 绘制元素（按 z-order 从底到顶）：
     * 1. 身体：大椭圆（填充色：浅粉/白）
     * 2. 尾巴：贝塞尔曲线
     * 3. 头部：大圆形（填充色：肤色）
     * 4. 猫耳（左/右）：三角形（填充色：比肤色深一度，内耳粉色）
     * 5. 头发（刘海）：弧线 + 填充
     * 6. 眼睛（左/右）：白色椭圆 + 深色瞳孔 + 高光白点
     * 7. 嘴巴：弧线（根据情绪改变弧度）
     * 8. 胡子：6 条细线（左 3 右 3）
     * 9. 腮红：粉色半透明椭圆（仅在 Happy/Shy 状态显示）
     * 10. 装饰：蝴蝶结/铃铛（根据配置）
     *
     * 根据 m_currentFrame 的帧动画调整：
     * - 眨眼（Idle 状态，每 4 帧眨眼一次）
     * - 耳朵抖动（Happy 状态，每帧微调耳朵角度）
     *
     * 根据 m_state 的表情调整：
     * - 眼睛大小、瞳孔位置
     * - 嘴巴弧度（上翘/下垂/O 形）
     * - 腮红透明度
     * - 眼泪显示
     */
    void drawFallback(QPainter *painter, const QRect &bounds);

    SpineRenderer::PetState m_state = SpineRenderer::Idle;
    ///< 当前情绪状态（与 SpineRenderer 保持一致的枚举值）
    ///< 影响 drawFallback() 中的表情、姿态绘制参数
    ///< 初始值：Idle（待机）

    QTimer m_timer;
    ///< 帧刷新定时器，以 ~500ms（2 FPS）间隔触发 advanceFrame()
    ///< 帧率远低于 Spine 的 60 FPS，因为程序化绘制的帧数少且变化幅度大
    ///< 在构造函数中启动

    int m_currentFrame = 0;
    ///< 当前帧索引（0-3 循环）
    ///< 在 advanceFrame() 中递增，在 drawFallback() 中用于微调绘制参数
    ///< 实现简易的 4 帧循环动画（如眨眼、呼吸、耳朵抖动）
};
