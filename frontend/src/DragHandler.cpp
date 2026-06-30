/**
 * @file    DragHandler.cpp
 * @brief   拖拽/点击手势识别器 —— 实现
 * @details
 * 实现了鼠标拖拽与点击的区分逻辑：
 * - 移动距离超过阈值 → 触发拖拽
 * - 400ms 内双击 → 触发双击事件
 * - 单击通过延迟定时器确认，避免与双击冲突
 * @author  lfz-coder
 * @date    2026
 */

#include "DragHandler.h"

#include <QDateTime>
#include <QRect>

DragHandler::DragHandler(QObject *parent)
    : QObject(parent)
{
}

void DragHandler::setDragThreshold(int pixels)
{
    m_threshold = pixels;
}

void DragHandler::setBoundary(const QRect &screenGeometry)
{
    m_boundary = screenGeometry;
}

// ---------------------------------------------------------------------------
// handlePress —— 记录按下位置，重置拖拽状态
// ---------------------------------------------------------------------------
void DragHandler::handlePress(const QPoint &globalPos)
{
    m_pressPos = globalPos;
    m_lastPos = globalPos;
    m_dragging = false;
}

// ---------------------------------------------------------------------------
// handleMove —— 移动超过阈值即进入拖拽模式
// ---------------------------------------------------------------------------
bool DragHandler::handleMove(const QPoint &globalPos, QPoint *outDelta)
{
    QPoint delta = globalPos - m_lastPos;
    m_lastPos = globalPos;

    if (!m_dragging) {
        QPoint totalMovement = globalPos - m_pressPos;
        if (totalMovement.manhattanLength() > m_threshold) {
            m_dragging = true;
            emit dragStarted();
        }
    }

    if (m_dragging && outDelta) {
        *outDelta = delta;
    }

    return m_dragging;
}

// ---------------------------------------------------------------------------
// handleRelease —— 拖拽结束 / 双击检测 / 单击延迟确认
// ---------------------------------------------------------------------------
bool DragHandler::handleRelease()
{
    if (m_dragging) {
        m_dragging = false;
        emit dragEnded();
        return true;
    }

    // ── 双击检测 ────────────────────────────────────────────
    qint64 now = QDateTime::currentMSecsSinceEpoch();

    if (m_lastClickTime > 0
        && (now - m_lastClickTime) < DOUBLE_CLICK_MS
        && (m_pressPos - m_lastClickPos).manhattanLength() < DOUBLE_CLICK_DIST) {
        // 第二次点击在双击时间窗口内 → 触发双击
        emit doubleClickDetected();
        m_lastClickTime = 0;
    } else {
        // 第一次点击 → 延迟确认单击（等待可能的第二次点击）
        qint64 recordTime = now;
        m_lastClickTime = now;
        m_lastClickPos = m_pressPos;

        QTimer::singleShot(DOUBLE_CLICK_MS + 10, this, [this, recordTime]() {
            if (m_lastClickTime == recordTime) {
                emit clickDetected();
                m_lastClickTime = 0;
            }
        });
    }

    return false;
}

bool DragHandler::isDragging() const
{
    return m_dragging;
}

// ---------------------------------------------------------------------------
// clampToScreen —— 将坐标钳制在屏幕边界内（保留 80px 边距）
// ---------------------------------------------------------------------------
QPoint DragHandler::clampToScreen(const QPoint &globalPos) const
{
    int x = qBound(m_boundary.x(), globalPos.x(),
                   m_boundary.x() + m_boundary.width() - 80);
    int y = qBound(m_boundary.y(), globalPos.y(),
                   m_boundary.y() + m_boundary.height() - 80);
    return {x, y};
}
