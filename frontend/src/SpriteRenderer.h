/**
 * @file    SpriteRenderer.h
 * @brief   回退用精灵图渲染器 —— 当 Spine 角色不可用时的备用方案
 * @details
 * 使用 Qt 资源系统中的精灵图序列帧来渲染宠物动画。
 * 当 Spine 骨骼动画无法加载时作为回退渲染方案，
 * 同时包含一套完整的程序化绘制（cat-ear girl 风格）作为最终回退。
 *
 * 注：当前主要渲染方案为 SpineRenderer，本类作为备用。
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QPainter>
#include <QTimer>
#include <QMap>
#include <QVector>
#include <QPixmap>

/// 宠物状态枚举（与 SpineRenderer::PetState 对应）
enum class PetState {
    Idle,       ///< 待机
    Walk,       ///< 走路
    Sleep,      ///< 睡觉
    Excited,    ///< 兴奋
    Shy,        ///< 害羞
    Surprised   ///< 惊讶
};

/**
 * @class SpriteRenderer
 * @brief 精灵序列帧渲染器（回退方案）
 *
 * 当 Spine 骨骼动画不可用时，使用预制的精灵图
 * 或程序化矢量绘图来渲染宠物。
 */
class SpriteRenderer : public QObject
{
    Q_OBJECT

public:
    explicit SpriteRenderer(QObject *parent = nullptr);

    /// 设置当前状态（切换动画帧序列）
    void setState(PetState state);
    /// 获取当前状态
    PetState currentState() const;
    /// 设置帧率（FPS）
    void setFrameRate(int fps);

    /// 绘制当前帧到指定矩形区域
    void paint(QPainter *painter, const QRect &bounds);
    /// 默认渲染尺寸
    QSize defaultSize() const;

    int frameWidth() const;
    int frameHeight() const;

signals:
    void frameChanged(int frameIndex);  ///< 帧索引变更

private slots:
    void advanceFrame();  ///< 推进到下一帧

private:
    /// 从 Qt 资源系统加载精灵图序列
    void loadSprites();
    /// 绘制程序化回退图形（cat-ear girl 风格）
    void drawFallback(QPainter *painter, const QRect &bounds);

    PetState m_state = PetState::Idle;  ///< 当前状态
    QTimer m_timer;                     ///< 帧刷新定时器
    int m_currentFrame = 0;             ///< 当前帧索引
    bool m_spritesLoaded = false;       ///< 精灵图是否加载成功

    QMap<PetState, QVector<QPixmap>> m_frames;  ///< 状态→帧序列映射
};
