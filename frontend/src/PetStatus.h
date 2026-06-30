/**
 * @file    PetStatus.h
 * @brief   宠物状态机 —— 饥饿、无聊、情绪管理
 * @details
 * 模拟宠物的生理/心理状态：
 * - 饥饿值：随时间下降，投喂可恢复
 * - 无聊值：随时间上升，抚摸可降低
 * - 当饥饿/无聊达到阈值时触发警报，并影响宠物情绪
 * - 支持"偷鼠标"模式（无聊时追逐光标）
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QTimer>
#include "SpineRenderer.h"

/**
 * @class PetStatus
 * @brief 宠物状态模拟器
 *
 * 基于定时器 tick 驱动饥饿值与无聊值的衰减/增长，
 * 达到阈值时触发警报信号，驱动宠物行为和情绪变化。
 */
class PetStatus : public QObject
{
    Q_OBJECT

public:
    explicit PetStatus(QObject *parent = nullptr);

    /// 是否正在追逐鼠标
    bool isStealingMouse() const { return m_stealingMouse; }
    /// 设置鼠标追逐模式
    void setStealingMouse(bool v) { m_stealingMouse = v; }

public slots:
    void feed();  ///< 喂食：恢复饥饿值
    void pet();   ///< 抚摸：降低无聊值

signals:
    void hungryAlert();                         ///< 饥饿警报
    void boredomAlert();                        ///< 无聊警报
    void moodChanged(SpineRenderer::PetState mood);  ///< 情绪状态变更

private slots:
    void tick();  ///< 定时状态更新（每 10 秒）

private:
    QTimer m_timer;                 ///< 状态刷新定时器
    int m_hunger = 100;             ///< 饥饿值（0-100，越低越饿）
    int m_boredom = 0;              ///< 无聊值（0-100，越高越无聊）
    bool m_stealingMouse = false;   ///< 是否正在追逐鼠标
    bool m_hungryAlerted = false;   ///< 是否已发出饥饿警报（防重复）
    bool m_boredomAlerted = false;  ///< 是否已发出无聊警报（防重复）
};
