/**
 * @file    SpriteRenderer.cpp
 * @brief   回退用精灵图渲染器 —— 实现
 * @details
 * 当 Spine 骨骼动画不可用时作为回退方案：
 * - 从 Qt 资源系统（:/sprites/）加载序列帧精灵图
 * - 按状态（待机/走路/睡觉/兴奋/害羞/惊讶）切换帧序列
 * - 程序化矢量绘制 fallback：cat-ear girl 风格的角色
 *   (头、身体、耳朵、眼睛、腮红、嘴、胡须等)
 * @author  AniPet Team
 * @date    2025
 */

#include "SpriteRenderer.h"

#include <QRadialGradient>
#include <QPainterPath>
#include <QtMath>

// ── 构造函数 ————————————————————————————————————————————————————————
SpriteRenderer::SpriteRenderer(QObject *parent)
    : QObject(parent)
{
    m_timer.setTimerType(Qt::PreciseTimer);
    connect(&m_timer, &QTimer::timeout, this, &SpriteRenderer::advanceFrame);
    loadSprites();
    setFrameRate(8);   // 默认待机帧率
    m_timer.start();
}

// ============================================================================
// 状态 / 帧率控制
// ============================================================================
void SpriteRenderer::setState(PetState state)
{
    if (m_state == state)
        return;

    m_state = state;
    m_currentFrame = 0;

    // 按状态调整帧率
    switch (state) {
    case PetState::Idle:
        setFrameRate(8);
        break;
    case PetState::Walk:
    case PetState::Sleep:
        setFrameRate(4);
        break;
    case PetState::Excited:
    case PetState::Shy:
    case PetState::Surprised:
        setFrameRate(12);
        break;
    }
}

PetState SpriteRenderer::currentState() const
{
    return m_state;
}

void SpriteRenderer::setFrameRate(int fps)
{
    if (fps <= 0)
        return;
    m_timer.setInterval(1000 / fps);
}

// ============================================================================
// 尺寸
// ============================================================================
QSize SpriteRenderer::defaultSize() const
{
    if (m_spritesLoaded) {
        for (auto it = m_frames.cbegin(); it != m_frames.cend(); ++it) {
            if (!it.value().isEmpty())
                return it.value().first().size();
        }
    }
    return QSize(200, 300);
}

int SpriteRenderer::frameWidth() const
{
    return defaultSize().width();
}

int SpriteRenderer::frameHeight() const
{
    return defaultSize().height();
}

// ============================================================================
// paint —— 绘制当前帧（精灵图优先，回退到程序化矢量图）
// ============================================================================
void SpriteRenderer::paint(QPainter *painter, const QRect &bounds)
{
    painter->save();
    painter->setRenderHint(QPainter::Antialiasing, true);
    painter->setRenderHint(QPainter::SmoothPixmapTransform, true);

    if (m_spritesLoaded && m_frames.contains(m_state)
        && !m_frames[m_state].isEmpty()) {

        const QVector<QPixmap> &frames = m_frames[m_state];
        int idx = m_currentFrame % frames.size();
        const QPixmap &pm = frames.at(idx);

        // 等比缩放至边界矩形内
        QSize scaled = pm.size().scaled(bounds.size(), Qt::KeepAspectRatio);
        int x = bounds.x() + (bounds.width()  - scaled.width())  / 2;
        int y = bounds.y() + (bounds.height() - scaled.height()) / 2;
        painter->drawPixmap(QRect(QPoint(x, y), scaled), pm);

    } else {
        drawFallback(painter, bounds);
    }

    painter->restore();
}

// ============================================================================
// advanceFrame —— 帧计数器递增
// ============================================================================
void SpriteRenderer::advanceFrame()
{
    ++m_currentFrame;
    emit frameChanged(m_currentFrame);
}

// ============================================================================
// loadSprites —— 从 Qt 资源系统加载精灵序列帧
// ============================================================================
void SpriteRenderer::loadSprites()
{
    // 精灵图目录结构：
    //   :/sprites/idle/00.png   …  :/sprites/idle/15.png
    //   :/sprites/walk/00.png   …  :/sprites/walk/15.png
    //   以此类推
    static const QVector<PetState> states = {
        PetState::Idle,
        PetState::Walk,
        PetState::Sleep,
        PetState::Excited,
        PetState::Shy,
        PetState::Surprised
    };

    static const QMap<PetState, QString> stateFolders = {
        { PetState::Idle,      QStringLiteral("idle")      },
        { PetState::Walk,      QStringLiteral("walk")      },
        { PetState::Sleep,     QStringLiteral("sleep")     },
        { PetState::Excited,   QStringLiteral("excited")   },
        { PetState::Shy,       QStringLiteral("shy")       },
        { PetState::Surprised, QStringLiteral("surprised") },
    };

    for (PetState state : states) {
        const QString &folder = stateFolders[state];
        QVector<QPixmap> &vec = m_frames[state];

        for (int i = 0; i < 16; ++i) {
            QString path = QStringLiteral(":/sprites/%1/%2.png")
                               .arg(folder)
                               .arg(i, 2, 10, QLatin1Char('0'));
            QPixmap pm(path);
            if (!pm.isNull()) {
                vec.append(pm);
            }
        }

        if (!vec.isEmpty())
            m_spritesLoaded = true;
    }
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
        bodyGrad.setColorAt(0.0, QColor(0xFF, 0xE0, 0xD0));  // 浅桃色
        bodyGrad.setColorAt(1.0, QColor(0xF0, 0xC0, 0xA0));  // 稍深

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
            painter->setBrush(QColor(0xFF, 0xD0, 0xC0));
            painter->drawPolygon(leftEar);
        }

        // 左内耳
        {
            QPolygonF leftInner;
            leftInner << pt(100, 50)
                      << pt(62, 78)
                      << pt(83, 68);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xB0, 0xB0));
            painter->drawPolygon(leftInner);
        }

        // 右外耳
        {
            QPolygonF rightEar;
            rightEar << pt(100, 40)   // 尖端
                     << pt(150, 80)   // 右下
                     << pt(115, 65);  // 左下（内侧）
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xD0, 0xC0));
            painter->drawPolygon(rightEar);
        }

        // 右内耳
        {
            QPolygonF rightInner;
            rightInner << pt(100, 50)
                       << pt(138, 78)
                       << pt(117, 68);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0xFF, 0xB0, 0xB0));
            painter->drawPolygon(rightInner);
        }
    }

    // —— 头部 ——————————————————————————————————————————————
    {
        QPointF headCenter = pt(100, 130);
        qreal headRadius = sz(55);

        QRadialGradient headGrad(headCenter, headRadius);
        headGrad.setColorAt(0.0, QColor(0xFF, 0xF0, 0xE5));  // 极浅
        headGrad.setColorAt(1.0, QColor(0xFF, 0xDD, 0xCC));

        painter->setPen(Qt::NoPen);
        painter->setBrush(headGrad);
        painter->drawEllipse(headCenter, headRadius, headRadius);
    }

    // —— 眼睛（含眨眼动画）————————————————————————————————
    const int blinkPhase = m_currentFrame % 26;
    const bool eyesClosed = (blinkPhase >= 24);   // 第 24-25 帧：眨眼
    const bool sleepMode  = (m_state == PetState::Sleep);

    if (eyesClosed || sleepMode) {
        // 闭眼 —— 细长水平椭圆
        auto drawClosedEye = [&](qreal cx, qreal cy) {
            qreal ew = sz(10);
            qreal eh = sz(3);
            QPointF center = pt(cx, cy);
            QRectF eyeRect(center.x() - ew, center.y() - eh, ew * 2, eh * 2);

            painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(1.0, sz(1.5))));
            painter->setBrush(Qt::NoBrush);
            painter->drawEllipse(eyeRect);

            // 眼角小睫毛
            painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(0.5, sz(0.8))));
            painter->drawLine(pt(cx - 8, cy - 3), pt(cx - 13, cy - 5));
            painter->drawLine(pt(cx + 8, cy - 3), pt(cx + 13, cy - 5));
        };
        drawClosedEye(80, 120);
        drawClosedEye(120, 120);
    } else {
        // 睁眼
        bool surprised = (m_state == PetState::Surprised);
        qreal eyeW = surprised ? sz(13) : sz(11);
        qreal eyeH = surprised ? sz(16) : sz(14);

        auto drawOpenEye = [&](qreal cx, qreal cy) {
            QPointF center = pt(cx, cy);
            QRectF eyeRect(center.x() - eyeW, center.y() - eyeH, eyeW * 2, eyeH * 2);

            // 眼白
            painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(1.0, sz(1.0))));
            painter->setBrush(Qt::white);
            painter->drawEllipse(eyeRect);

            // 瞳孔
            qreal pupilR = sz(6);
            painter->setPen(Qt::NoPen);
            painter->setBrush(QColor(0x4A, 0x28, 0x00));
            painter->drawEllipse(center, pupilR, pupilR);

            // 高光
            QPointF hl = pt(cx - 3, cy - 5);
            painter->setBrush(Qt::white);
            painter->drawEllipse(hl, sz(3), sz(3));
        };

        drawOpenEye(80, 120);
        drawOpenEye(120, 120);

        // 害羞状态：半透明眼睑
        if (m_state == PetState::Shy) {
            painter->setPen(QPen(QColor(0x4A, 0x28, 0x00, 120),
                                 qMax(1.0, sz(1.5))));
            painter->setBrush(QColor(0xFF, 0xDD, 0xCC, 140));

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
        QColor blushColor(0xFF, 0xB0, 0xB0, 120);
        painter->setPen(Qt::NoPen);
        painter->setBrush(blushColor);

        qreal blushR = sz(10);
        painter->drawEllipse(pt(63, 140), blushR, blushR);
        painter->drawEllipse(pt(137, 140), blushR, blushR);
    }

    // —— 嘴巴（按状态变化）————————————————————————————————
    {
        painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(1.0, sz(1.5))));
        painter->setBrush(Qt::NoBrush);

        switch (m_state) {
        case PetState::Excited: {
            // 张开开心的嘴
            QPointF mouthCenter = pt(100, 155);
            QRectF mouthRect(mouthCenter.x() - sz(14), mouthCenter.y() - sz(6),
                             sz(28), sz(14));
            painter->setBrush(QColor(0xE0, 0x80, 0x80));  // 粉色内部
            painter->drawChord(mouthRect, 0 * 16, -180 * 16);
            break;
        }
        case PetState::Surprised: {
            // 小 'o'
            QPointF mouthCenter = pt(100, 155);
            painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(1.0, sz(1.5))));
            painter->setBrush(QColor(0xE0, 0x80, 0x80));
            painter->drawEllipse(mouthCenter, sz(6), sz(7));
            break;
        }
        case PetState::Shy: {
            // 不确定/波浪嘴
            QPainterPath shyMouth;
            shyMouth.moveTo(pt(88, 153));
            shyMouth.cubicTo(pt(94, 150), pt(98, 158),  pt(100, 153));
            shyMouth.cubicTo(pt(102, 150), pt(106, 158), pt(112, 153));
            painter->drawPath(shyMouth);
            break;
        }
        case PetState::Sleep: {
            // 温柔微笑
            QPainterPath sleepMouth;
            sleepMouth.moveTo(pt(88, 153));
            sleepMouth.cubicTo(pt(94, 157), pt(106, 157), pt(112, 153));
            painter->drawPath(sleepMouth);
            break;
        }
        case PetState::Idle:
        case PetState::Walk:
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
        painter->setPen(QPen(QColor(0x4A, 0x28, 0x00), qMax(0.5, sz(0.8))));
        painter->setBrush(Qt::NoBrush);
        QPainterPath nosePath;
        nosePath.moveTo(pt(98, 142));
        nosePath.cubicTo(pt(99, 144), pt(101, 144), pt(102, 142));
        painter->drawPath(nosePath);
    }

    // —— 猫胡须 ———————————————————————————————————————————
    {
        QPen whiskerPen(QColor(0x80, 0x60, 0x50, 100), qMax(0.5, sz(0.8)));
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
