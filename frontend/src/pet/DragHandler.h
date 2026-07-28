/**
 * @file    DragHandler.h
 * @brief   拖拽/点击手势识别器 —— 鼠标事件序列分析与屏幕边界约束
 * @details
 * 独立的鼠标手势分析器，通过分析鼠标按下/移动/释放事件序列，
 * 区分三种交互手势并发射对应信号。是 PetWidget 的交互核心组件。
 *
 * 【三种手势识别】
 * ———————————————————————————————————————————————————————————
 *   手势           | 触发条件                          | 信号
 * ———————————————————————————————————————————————————————————
 *   拖拽 (Drag)    | 移动距离 > m_threshold 像素       | dragStarted / dragEnded
 *   双击 (Double)  | 400ms 内两次单击，距离 < 10px    | doubleClickDetected
 *   单击 (Single)  | 释放后确认非拖拽、非双击          | clickDetected
 * ———————————————————————————————————————————————————————————
 *
 * 【手势识别流程】
 *   handlePress()
 *       │
 *       ├─ 记录 m_pressPos（按下位置）
 *       │
 *   handleMove()
 *       │
 *       ├─ 移动距离 < m_threshold → 不视为拖拽（可能是手抖）
 *       └─ 移动距离 ≥ m_threshold → emit dragStarted(), m_dragging = true
 *                                    输出 outDelta 用于移动窗口
 *   handleRelease()
 *       │
 *       ├─ m_dragging == true → emit dragEnded(), 返回 true
 *       └─ m_dragging == false →
 *              │
 *              ├─ 400ms 内有上次单击且距离 < 10px → emit doubleClickDetected()
 *              └─ 否则 → 延迟确认后 emit clickDetected()
 *
 * 【双击检测机制】
 * - m_lastClickTime：记录上次单击的时间戳（毫秒）
 * - m_lastClickPos：记录上次单击的屏幕位置
 * - 第二次按下时对比时间差和距离，若都在阈值内则判定为双击
 * - 防止拖拽误触：若移动超过阈值进入拖拽模式，不会触发单击/双击
 *
 * 【屏幕边界约束】
 * - setBoundary(rect) 设置屏幕可用区域（排除任务栏等）
 * - clampToScreen(pos) 将坐标钳制在边界内
 * - 拖拽过程中 DragHandler 不自动调用 clampToScreen，
 *   由 PetWidget（或 MainWindow）在 mouseMoveEvent 中主动调用
 *
 * 使用示例：
 * @code
 *   DragHandler handler;
 *   handler.setBoundary(screen->availableGeometry());
 *   // ... 在 PetWidget 的 mouseXxxEvent 中转发事件 ...
 *   handler.handlePress(event->globalPos());
 *   QPoint delta;
 *   if (handler.handleMove(event->globalPos(), &delta))
 *       window->move(window->pos() + delta);
 *   if (handler.handleRelease())
 *       ; // 拖拽结束
 * @endcode
 *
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
 * 通过分析鼠标按下/移动/释放的事件序列，区分拖拽、单击、双击
 * 三种交互手势，并发出对应信号。同时提供屏幕边界约束功能，
 * 防止宠物窗口被拖到屏幕外。
 *
 * 设计为独立组件，不依赖任何特定的 UI 控件，
 * 只处理坐标数据和发射信号。由 PetWidget 持有并转发鼠标事件。
 */
class DragHandler : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 构造手势识别器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始状态：
     * - m_threshold = 5（拖拽识别阈值为 5 像素）
     * - m_dragging = false
     * - m_lastClickTime = 0（无上次单击记录）
     * - m_boundary 未设置（需调用 setBoundary 后才能使用 clampToScreen）
     */
    explicit DragHandler(QObject *parent = nullptr);

    /**
     * @brief 设置拖拽识别的像素阈值
     * @param pixels 触发拖拽所需的最小鼠标移动像素数（默认 5）
     *
     * 原理：
     * - 鼠标按下后，移动距离 < pixels → 视为手抖/正常点击，不触发拖拽
     * - 移动距离 ≥ pixels → 触发 dragStarted()，进入拖拽模式
     *
     * 调优建议：
     * - 值过小（< 3）：手轻微抖动就会触发拖拽，影响单击体验
     * - 值过大（> 15）：拖拽响应迟钝，用户感觉"拖不动"
     * - 推荐范围：3-10 像素
     *
     * 应用场景：可配合系统 DPI 缩放动态调整（高 DPI 下适当增大阈值）。
     */
    void setDragThreshold(int pixels);

    /**
     * @brief 设置屏幕可用区域的边界
     * @param screenGeometry 屏幕可用区域的矩形（通常使用 QScreen::availableGeometry()）
     *
     * 此边界用于 clampToScreen() 方法，确保窗口位置不会超出屏幕可见区域。
     * 通常在应用启动时、屏幕分辨率变更时、多显示器切换时调用。
     *
     * 注意：
     * - QScreen::availableGeometry() 已排除任务栏/系统栏
     * - 多显示器环境下需根据窗口当前所在屏幕动态更新边界
     */
    void setBoundary(const QRect &screenGeometry);

    /**
     * @brief 处理鼠标按下事件
     * @param globalPos 鼠标按下的全局屏幕坐标（通常来自 QMouseEvent::globalPos()）
     *
     * 行为：
     * 1. 记录 m_pressPos = globalPos（作为手势起点）
     * 2. 记录 m_lastPos = globalPos（用于 handleMove 计算增量）
     * 3. 重置 m_dragging = false（每次按下都是新的手势开始）
     *
     * 调用方式：在 PetWidget::mousePressEvent 中调用此方法。
     *
     * @note 此方法不发射任何信号，仅做状态记录。
     */
    void handlePress(const QPoint &globalPos);

    /**
     * @brief 处理鼠标移动事件
     * @param globalPos 当前鼠标的全局屏幕坐标
     * @param outDelta 输出参数：本次移动相对于上次位置的增量（QPoint，单位为像素）
     *        调用者可将其用于移动窗口：window->move(window->pos() + *outDelta)
     * @return true = 当前处于拖拽模式（调用者应移动窗口），false = 未拖拽或移动不足阈值
     *
     * 行为：
     * 1. 计算本次移动增量：delta = globalPos - m_lastPos
     * 2. 若 m_dragging == false（尚未进入拖拽模式）：
     *    a. 计算总偏移：totalOffset = globalPos - m_pressPos
     *    b. 若 |totalOffset| ≥ m_threshold → emit dragStarted(), m_dragging = true
     *    c. 若未达到阈值 → 返回 false
     * 3. 若 m_dragging == true（已在拖拽中）：
     *    a. 将 delta 写入 outDelta
     *    b. 更新 m_lastPos = globalPos
     *    c. 返回 true
     *
     * 调用方式：在 PetWidget::mouseMoveEvent 中调用，根据返回值决定是否移动窗口。
     *
     * @note 进入拖拽模式后，本次手势不会再触发单击或双击。
     */
    bool handleMove(const QPoint &globalPos, QPoint *outDelta);

    /**
     * @brief 处理鼠标释放事件（包含双击检测逻辑）
     * @return true = 本次手势为拖拽结束，false = 本次手势为单击或双击
     *
     * 行为：
     * - 若 m_dragging == true：
     *   1. emit dragEnded()
     *   2. 重置拖拽状态
     *   3. 返回 true
     *
     * - 若 m_dragging == false（为单击/双击，按此顺序判定）：
     *   1. 读取当前时间戳 curTime
     *   2. 计算距上次单击的时间差：dt = curTime - m_lastClickTime
     *   3. 计算距上次单击的位置差：dist = (globalPos - m_lastClickPos).manhattanLength()
     *   4. 若 dt < DOUBLE_CLICK_MS(400) 且 dist < DOUBLE_CLICK_DIST(10)：
     *      → emit doubleClickDetected()
     *      重置 m_lastClickTime = 0（阻止连续双击）
     *   5. 否则：
     *      → emit clickDetected()
     *      更新 m_lastClickTime = curTime, m_lastClickPos = globalPos（为下次双击做准备）
     *   6. 返回 false
     *
     * 调用方式：在 PetWidget::mouseReleaseEvent 中调用此方法。
     *
     * @note 双击检测使用了曼哈顿距离（manhattanLength）而非欧几里得距离，
     * 在性能上略有优势，且对于鼠标点击的位置差异判断影响甚微。
     */
    bool handleRelease();

    /**
     * @brief 查询当前是否处于拖拽模式
     * @return true = 鼠标按键按下并已移动超过阈值，false = 未拖拽或仅按下未移动
     *
     * 用途：外部可在 paintEvent 等场景中查询，用于改变渲染状态
     * （例如拖拽时显示半透明或跟随效果）。
     */
    bool isDragging() const;

    /**
     * @brief 将全局坐标钳制在屏幕边界内
     * @param globalPos 待钳制的全局坐标点
     * @return 钳制后的合法坐标点（确保在 m_boundary 矩形内）
     *
     * 钳制规则：
     * - x 坐标：clamp(m_boundary.left(), m_boundary.right() - windowWidth)
     *   确保窗口左边缘不超出屏幕左边界，右边缘不超出屏幕右边界
     * - y 坐标：clamp(m_boundary.top(), m_boundary.bottom() - windowHeight)
     *   确保窗口顶边缘不超出屏幕上边界，底边缘不超出屏幕下边界
     *
     * 调用方式：在 PetWidget::mouseMoveEvent 中，移动窗口前调用：
     * @code
     *   QPoint newPos = m_dragHandler.clampToScreen(window->pos() + delta);
     *   window->move(newPos);
     * @endcode
     *
     * @note 若要考虑宠物窗口自身的宽高，需要将窗口右下角也纳入计算，
     * 此方法返回的是窗口左上角的合法坐标。
     */
    QPoint clampToScreen(const QPoint &globalPos) const;

signals:
    /**
     * @brief 拖拽开始信号
     *
     * 发射时机：handleMove() 中首次检测到移动距离超过 m_threshold 时。
     * 整个拖拽周期内只发射一次。
     *
     * UI 响应：可用于在拖拽开始时改变宠物外观（如显示"被抓着"的动画帧）。
     */
    void dragStarted();

    /**
     * @brief 拖拽结束信号
     *
     * 发射时机：handleRelease() 中检测到拖拽结束时（m_dragging == true）。
     *
     * UI 响应：可用于在拖拽结束时恢复宠物正常外观、保存新位置。
     */
    void dragEnded();

    /**
     * @brief 单击检测信号
     *
     * 发射时机：handleRelease() 确认非拖拽且双击时间窗口/距离超出阈值时。
     *
     * 双击判定优先于单击：若满足双击条件，发射 doubleClickDetected 而非 clickDetected。
     * 因此双击的第一次点击不会触发 clickDetected（虽然会被记录到 m_lastClickTime）。
     *
     * UI 响应：触发宠物反应动画（如跳一下、转一圈、显示"喵！"气泡）。
     */
    void clickDetected();

    /**
     * @brief 双击检测信号
     *
     * 发射时机：handleRelease() 确认两次点击在 DOUBLE_CLICK_MS(400ms) 内、
     * 且两点击位置距离 < DOUBLE_CLICK_DIST(10px)。
     *
     * UI 响应：打开控制面板（MainWindow 连接此信号到 showPanel）。
     */
    void doubleClickDetected();

private:
    QPoint m_pressPos;
    ///< 鼠标按下时的全局屏幕坐标
    ///< 用于计算拖动总偏移量（判断是否超过阈值）
    ///< 在 handlePress() 中设置，每次按下时更新

    QPoint m_lastPos;
    ///< 上一次鼠标移动事件的全局屏幕坐标
    ///< 用于计算本次移动的增量（outDelta = currentPos - m_lastPos）
    ///< 在 handlePress() 和 handleMove() 中更新

    QRect m_boundary;
    ///< 屏幕可用区域边界矩形（通常来自 QScreen::availableGeometry()）
    ///< 在 setBoundary() 中设置，clampToScreen() 使用此矩形做钳制计算

    int m_threshold = 5;
    ///< 拖拽触发的最小移动像素阈值（默认 5px）
    ///< 低于此值的移动被视为手抖/点击，不触发拖拽
    ///< 可通过 setDragThreshold() 调整

    bool m_dragging = false;
    ///< 是否处于拖拽模式
    ///< handleMove() 中移动超过阈值时设为 true
    ///< handleRelease() 中重置为 false
    ///< 设为 true 后，本次手势不会触发单击/双击

    // —— 双击检测 ——————————————————————————————————————————
    qint64 m_lastClickTime = 0;
    ///< 上一次单击的时间戳（毫秒，使用 QDateTime::currentMSecsSinceEpoch()）
    ///< 初始值为 0（表示无上次单击记录）
    ///< 在 handleRelease() 确认单击后更新

    QPoint m_lastClickPos;
    ///< 上一次单击的屏幕位置（全局坐标）
    ///< 与 m_lastClickTime 配合，用于检测双击的时空条件

    static constexpr qint64 DOUBLE_CLICK_MS = 400;
    ///< 双击检测的时间窗口（毫秒）
    ///< 两次单击间隔小于此值 → 可能判定为双击

    static constexpr int DOUBLE_CLICK_DIST = 10;
    ///< 双击检测的距离容忍度（像素，曼哈顿距离）
    ///< 两次单击位置距离小于此值 → 可能判定为双击
};
