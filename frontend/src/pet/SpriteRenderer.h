/**
 * @file    SpriteRenderer.h
 * @brief   回退用精灵图渲染器 —— 当 Spine 角色不可用时的备用方案
 * @details
 * 当 Spine 骨骼动画无法加载时作为回退渲染方案，
 * 使用程序化绘制（cat-ear girl 风格）来渲染宠物角色。
 *
 * 注：当前主要渲染方案为 SpineRenderer，本类作为备用。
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
 * @brief 程序化矢量渲染器（Spine 回退方案）
 *
 * 当 Spine 骨骼动画不可用时，使用程序化矢量绘图
 * 来渲染 cat-ear girl 风格的宠物角色。
 * 使用 SpineRenderer::PetState 保持状态一致。
 */
class SpriteRenderer : public QObject
{
    Q_OBJECT

public:
    explicit SpriteRenderer(QObject *parent = nullptr);

    /// 设置当前情绪状态（切换表情/姿态）
    void setState(SpineRenderer::PetState state);
    /// 获取当前状态
    SpineRenderer::PetState currentState() const;

    /// 绘制当前帧到指定矩形区域
    void paint(QPainter *painter, const QRect &bounds);
    /// 默认渲染尺寸
    QSize defaultSize() const;

signals:
    void frameChanged();  ///< 需要重绘

private slots:
    void advanceFrame();  ///< 推进到下一帧

private:
    /// 绘制程序化回退图形（cat-ear girl 风格）
    void drawFallback(QPainter *painter, const QRect &bounds);

    SpineRenderer::PetState m_state = SpineRenderer::Idle;  ///< 当前状态
    QTimer m_timer;                     ///< 帧刷新定时器
    int m_currentFrame = 0;             ///< 当前帧索引
};
