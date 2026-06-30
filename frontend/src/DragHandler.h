/**
 * @file    DragHandler.h
 * @brief   拖拽/点击手势识别器
 * @details
 * 区分用户的拖拽、单击和双击操作：
 * - 移动超过阈值 → 拖拽（emit dragStarted / dragEnded）
 * - 快速双击（400ms 内） → emit doubleClickDetected
 * - 单击 → 延迟确认后 emit clickDetected
 *
 * 同时提供屏幕边界约束功能，防止宠物窗口被拖出屏幕。
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QPoint>
#include <QRect>
#include <QTimer>

/**
 * @class DragHandler
 * @brief 拖拽与点击手势识别器
 *
 * 通过鼠标按下/移动/释放事件序列，区分拖拽、单击、双击操作。
 * 内置屏幕边界约束，确保宠物窗口不会移出可见区域。
 */
class DragHandler : public QObject
{
    Q_OBJECT

public:
    explicit DragHandler(QObject *parent = nullptr);

    /// 设置拖拽识别阈值（像素）
    void setDragThreshold(int pixels);
    /// 设置屏幕边界（用于 clampToScreen）
    void setBoundary(const QRect &screenGeometry);

    /// 处理鼠标按下事件
    void handlePress(const QPoint &globalPos);
    /// 处理鼠标移动事件
    /// @param outDelta  输出参数：本次移动的增量
    /// @return 是否正在拖拽中
    bool handleMove(const QPoint &globalPos, QPoint *outDelta);
    /// 处理鼠标释放事件（含双击检测）
    /// @return 是否为拖拽结束
    bool handleRelease();

    /// 是否正在拖拽中
    bool isDragging() const;
    /// 将全局坐标钳制在屏幕边界内
    QPoint clampToScreen(const QPoint &globalPos) const;

signals:
    void dragStarted();         ///< 拖拽开始
    void dragEnded();           ///< 拖拽结束
    void clickDetected();       ///< 检测到单击
    void doubleClickDetected(); ///< 检测到双击

private:
    QPoint m_pressPos;          ///< 鼠标按下位置
    QPoint m_lastPos;           ///< 上一次鼠标位置
    QRect m_boundary;           ///< 屏幕边界矩形
    int m_threshold = 5;        ///< 拖拽触发阈值（像素）
    bool m_dragging = false;    ///< 是否正在拖拽

    // —— 双击检测 ——————————————————————————————————————————
    qint64 m_lastClickTime = 0;             ///< 上一次单击时间戳（ms）
    QPoint m_lastClickPos;                  ///< 上一次单击位置
    static constexpr qint64 DOUBLE_CLICK_MS = 400;    ///< 双击时间窗口
    static constexpr int DOUBLE_CLICK_DIST = 10;      ///< 双击距离容忍度
};
