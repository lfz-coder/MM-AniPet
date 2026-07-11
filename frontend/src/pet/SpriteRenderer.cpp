/**
 * @file    SpriteRenderer.cpp
 * @brief   回退用精灵图渲染器 —— 实现
 * @details
 * 当 Spine 骨骼动画不可用时作为回退方案：
 * - 程序化矢量绘制 fallback：cat-ear girl 风格的角色
 *   (头、身体、耳朵、眼睛、腮红、嘴、胡须等)
 * - 根据 SpineRenderer::PetState 切换表情动画
 * @author  AniPet Team
 * @date    2025
 */

#include "SpriteRenderer.h"
#include "util/ThemeConstants.h"

#include <QRadialGradient>
#include <QPainterPath>
#include <QtMath>

// ── 构造函数 ————————————————————————————————————————————————————————
SpriteRenderer::SpriteRenderer(QObject *parent)
    : QObject(parent)
{
    m_timer.setTimerType(Qt::PreciseTimer);
    m_timer.setInterval(125);  // ~8 FPS — 程序化动画不需要高帧率
    connect(&m_timer, &QTimer::timeout, this, &SpriteRenderer::advanceFrame);
    m_timer.start();
}

// ============================================================================
// 状态控制
// ============================================================================
void SpriteRenderer::setState(SpineRenderer::PetState state)
{
    if (m_state == state)
        return;
    m_state = state;
    m_currentFrame = 0;
}

SpineRenderer::PetState SpriteRenderer::currentState() const
{
    return m_state;
}

// ============================================================================
// 尺寸
// ============================================================================
QSize SpriteRenderer::defaultSize() const
{
    return QSize(200, 300);
}

// ============================================================================
// paint —— 绘制当前帧
// ============================================================================
void SpriteRenderer::paint(QPainter *painter, const QRect &bounds)
{
    painter->save();
    painter->setRenderHint(QPainter::Antialiasing, true);
    painter->setRenderHint(QPainter::SmoothPixmapTransform, true);
    drawFallback(painter, bounds);
    painter->restore();
}

// ============================================================================
// advanceFrame —— 帧计数器递增并通知重绘
// ============================================================================
void SpriteRenderer::advanceFrame()
{
    ++m_currentFrame;
    emit frameChanged();
}

// ============================================================================
// drawFallback —— 程序化矢量回退图形（cat-ear girl 风格角色）
// ============================================================================
void SpriteRenderer::drawFallback(QPainter *painter, const QRect &bounds)
{
    const QSize baseSize(200, 300);

    // 缩放系数：使基础图形适配到目标矩形内
    qreal scaleX = static_cast<qreal>(bounds.width())  / baseSize.width();
    qreal scaleY = static_cast<qreal>(bounds.height()) / baseSize.height();
    qreal scale  = qMin(scaleX, scaleY);

    // 居中偏移
    qreal offsetX = bounds.x() + (bounds.width()  - baseSize.width()  * scale) / 2.0;
    qreal offsetY = bounds.y() + (bounds.height() - baseSize.height() * scale) / 2.0;

    // 辅助：缩放 + 平移坐标点
    auto pt = [&](qreal x, qreal y) -> QPointF {
        return QPointF(offsetX + x * scale, offsetY + y * scale);
    };

    // 辅助：缩放长度
    auto sz = [&](qreal v) -> qreal { return v * scale; };

    // —— 身体（圆形渐变）————————————————————————————————————
    {
        QPointF center = pt(100, 235);
        qreal radius = sz(70);

        QRadialGradient bodyGrad(center, radius);
        bodyGrad.setColorAt(0.0, QColor(0xFF, 0xE8, 0xD5));  // 浅桃色
        bodyGrad.setColorAt(1.0, QColor(0xF5, 0xCF, 0xB5));  // 稍深

        painter->setPen(Qt::NoPen);
        painter->setBrush(bodyGrad);
        painter->drawEllipse(center, radius, radius);
    }

    // —— 耳朵（在头部之后绘制，利用绘制顺序实现前后遮挡）——
    {
        // 左外耳
        {
            QPolygonF leftEar;
            leftEar << pt(100, 40)   // 尖端
                    << pt(50, 80)    // 左下
                    << pt(85, 65);   // 右下（内侧）
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xDB, 0xC5));
            painter->drawPolygon(leftEar);
        }

        // 左内耳
        {
            QPolygonF leftInner;
            leftInner << pt(100, 50)
                      << pt(62, 78)
                      << pt(83, 68);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xC0, 0xA8));
            painter->drawPolygon(leftInner);
        }

        // 右外耳
        {
            QPolygonF rightEar;
            rightEar << pt(100, 40)   // 尖端
                     << pt(150, 80)   // 右下
                     << pt(115, 65);  // 左下（内侧）
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xDB, 0xC5));
            painter->drawPolygon(rightEar);
        }

        // 右内耳
        {
            QPolygonF rightInner;
            rightInner << pt(100, 50)
                       << pt(138, 78)
                       << pt(117, 68);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xC0, 0xA8));
            painter->drawPolygon(rightInner);
        }
    }

    // —— 头部 ——————————————————————————————————————————————
    {
        QPointF headCenter = pt(100, 130);
        qreal headRadius = sz(55);

        QRadialGradient headGrad(headCenter, headRadius);
        headGrad.setColorAt(0.0, QColor(0xFF, 0xF5, 0xEE));  // 极浅
        headGrad.setColorAt(1.0, QColor(0xFF, 0xE8, 0xD8));

        painter->setPen(Qt::NoPen);
        painter->setBrush(headGrad);
        painter->drawEllipse(headCenter, headRadius, headRadius);
    }

    // —— 眼睛（含眨眼动画）————————————————————————————————
    const int blinkPhase = m_currentFrame % 26;
    const bool eyesClosed = (blinkPhase >= 24);   // 第 24-25 帧：眨眼
    const bool sleepMode  = (m_state == SpineRenderer::Sleep);

    if (eyesClosed || sleepMode) {
        // 闭眼 —— 细长水平椭圆
        auto drawClosedEye = [&](qreal cx, qreal cy) {
            qreal ew = sz(10);
            qreal eh = sz(3);
            QPointF center = pt(cx, cy);
            QRectF eyeRect(center.x() - ew, center.y() - eh, ew * 2, eh * 2);

            painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(1.0, sz(1.5))));
            painter->setBrush(Qt::NoBrush);
            painter->drawEllipse(eyeRect);

            // 眼角小睫毛
            painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(0.5, sz(0.8))));
            painter->drawLine(pt(cx - 8, cy - 3), pt(cx - 13, cy - 5));
            painter->drawLine(pt(cx + 8, cy - 3), pt(cx + 13, cy - 5));
        };
        drawClosedEye(80, 120);
        drawClosedEye(120, 120);
    } else {
        // 睁眼
        bool surprised = (m_state == SpineRenderer::Surprised);
        qreal eyeW = surprised ? sz(13) : sz(11);
        qreal eyeH = surprised ? sz(16) : sz(14);

        auto drawOpenEye = [&](qreal cx, qreal cy) {
            QPointF center = pt(cx, cy);
            QRectF eyeRect(center.x() - eyeW, center.y() - eyeH, eyeW * 2, eyeH * 2);

            // 眼白
            painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(1.0, sz(1.0))));
            painter->setBrush(Qt::white);
            painter->drawEllipse(eyeRect);

            // 瞳孔
            qreal pupilR = sz(6);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0x5D, 0x35, 0x1A));
            painter->drawEllipse(center, pupilR, pupilR);

            // 高光
            QPointF hl = pt(cx - 3, cy - 5);
            painter->setBrush(Qt::white);
            painter->drawEllipse(hl, sz(3), sz(3));
        };

        drawOpenEye(80, 120);
        drawOpenEye(120, 120);

        // 害羞状态：半透明眼睑
        if (m_state == SpineRenderer::Shy) {
            painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A, 120),
                                 qMax(1.0, sz(1.5))));
            painter->setBrush(QColor(0xFF, 0xE8, 0xD8, 140));

            auto drawEyelid = [&](qreal cx, qreal cy) {
                QPointF center = pt(cx, cy);
                QRectF lidRect(center.x() - sz(12), center.y() - sz(10),
                               sz(24), sz(8));
                painter->drawChord(lidRect, 0 * 16, 180 * 16);
            };
            drawEyelid(80, 120);
            drawEyelid(120, 120);
        }
    }

    // —— 腮红 ——————————————————————————————————————————————
    {
        QColor blushColor(0xFF, 0xB8, 0x98, 120);
        painter->setPen(Qt::NoPen);
        painter->setBrush(blushColor);

        qreal blushR = sz(10);
        painter->drawEllipse(pt(63, 140), blushR, blushR);
        painter->drawEllipse(pt(137, 140), blushR, blushR);
    }

    // —— 嘴巴（按状态变化）————————————————————————————————
    {
        painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(1.0, sz(1.5))));
        painter->setBrush(Qt::NoBrush);

        switch (m_state) {
        case SpineRenderer::Excited:
        case SpineRenderer::Happy: {
            // 张开开心的嘴
            QPointF mouthCenter = pt(100, 155);
            QRectF mouthRect(mouthCenter.x() - sz(14), mouthCenter.y() - sz(6),
                             sz(28), sz(14));
            painter->setBrush(QColor(0xE8, 0xA0, 0x90));  // 粉色内部
            painter->drawChord(mouthRect, 0 * 16, -180 * 16);
            break;
        }
        case SpineRenderer::Surprised: {
            // 小 'o'
            QPointF mouthCenter = pt(100, 155);
            painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(1.0, sz(1.5))));
            painter->setBrush(QColor(0xE8, 0xA0, 0x90));
            painter->drawEllipse(mouthCenter, sz(6), sz(7));
            break;
        }
        case SpineRenderer::Shy: {
            // 不确定/波浪嘴
            QPainterPath shyMouth;
            shyMouth.moveTo(pt(88, 153));
            shyMouth.cubicTo(pt(94, 150), pt(98, 158),  pt(100, 153));
            shyMouth.cubicTo(pt(102, 150), pt(106, 158), pt(112, 153));
            painter->drawPath(shyMouth);
            break;
        }
        case SpineRenderer::Sad: {
            // 悲伤嘴
            QPainterPath sadMouth;
            sadMouth.moveTo(pt(88, 156));
            sadMouth.cubicTo(pt(94, 152), pt(106, 152), pt(112, 156));
            painter->drawPath(sadMouth);
            break;
        }
        case SpineRenderer::Sleep: {
            // 温柔微笑
            QPainterPath sleepMouth;
            sleepMouth.moveTo(pt(88, 153));
            sleepMouth.cubicTo(pt(94, 157), pt(106, 157), pt(112, 153));
            painter->drawPath(sleepMouth);
            break;
        }
        case SpineRenderer::Hungry: {
            // 委屈嘴
            QPainterPath hungryMouth;
            hungryMouth.moveTo(pt(90, 156));
            hungryMouth.cubicTo(pt(96, 150), pt(104, 150), pt(110, 156));
            painter->drawPath(hungryMouth);
            break;
        }
        case SpineRenderer::Bored: {
            // 平淡嘴（直线）
            painter->drawLine(pt(90, 153), pt(110, 153));
            break;
        }
        case SpineRenderer::Idle:
        case SpineRenderer::Walk:
        default: {
            // 开心微笑
            QPainterPath smile;
            smile.moveTo(pt(88, 150));
            smile.cubicTo(pt(94, 158), pt(106, 158), pt(112, 150));
            painter->drawPath(smile);
            break;
        }
        }
    }

    // —— 鼻子（小弧线）————————————————————————————————————
    {
        painter->setPen(QPen(QColor(0x5D, 0x35, 0x1A), qMax(0.5, sz(0.8))));
        painter->setBrush(Qt::NoBrush);
        QPainterPath nosePath;
        nosePath.moveTo(pt(98, 142));
        nosePath.cubicTo(pt(99, 144), pt(101, 144), pt(102, 142));
        painter->drawPath(nosePath);
    }

    // —— 猫胡须 ———————————————————————————————————————————
    {
        QPen whiskerPen(QColor(0x90, 0x70, 0x55, 100), qMax(0.5, sz(0.8)));
        painter->setPen(whiskerPen);
        painter->setBrush(Qt::NoBrush);

        // 左侧胡须
        painter->drawLine(pt(60, 138), pt(30, 132));
        painter->drawLine(pt(60, 142), pt(28, 142));
        painter->drawLine(pt(60, 146), pt(30, 152));

        // 右侧胡须
        painter->drawLine(pt(140, 138), pt(170, 132));
        painter->drawLine(pt(140, 142), pt(172, 142));
        painter->drawLine(pt(140, 146), pt(170, 152));
    }
}
