/**
 * @file    PetStatus.cpp
 * @brief   宠物状态机 —— 实现
 * @details
 * 每 10 秒 tick 一次：
 * - 饥饿值递减（-3/tick），低于 20 触发饥饿警报
 * - 无聊值递增（+4/tick），超过 70 触发无聊警报
 * - 喂食恢复 30 点饥饿值，抚摸降低 25 点无聊值
 * @author  AniPet Team
 * @date    2025
 */

#include "PetStatus.h"

PetStatus::PetStatus(QObject *parent)
    : QObject(parent)
{
    m_timer.setInterval(10000); // 每 10 秒 tick 一次
    connect(&m_timer, &QTimer::timeout, this, &PetStatus::tick);
    m_timer.start();
}

// ---------------------------------------------------------------------------
// feed —— 喂食：恢复 30 点饥饿值
// ---------------------------------------------------------------------------
void PetStatus::feed()
{
    m_hunger = qMin(100, m_hunger + 30);
    if (m_hunger > 20 && m_hungryAlerted) {
        m_hungryAlerted = false;
        emit moodChanged(SpineRenderer::Idle);
    }
}

// ---------------------------------------------------------------------------
// pet —— 抚摸：降低 25 点无聊值
// ---------------------------------------------------------------------------
void PetStatus::pet()
{
    m_boredom = qMax(0, m_boredom - 25);
    if (m_boredom < 70 && m_boredomAlerted) {
        m_boredomAlerted = false;
        emit moodChanged(SpineRenderer::Idle);
    }
}

// ---------------------------------------------------------------------------
// tick —— 定时更新饥饿值与无聊值
// ---------------------------------------------------------------------------
void PetStatus::tick()
{
    // 饥饿值下降（饥饿感增加）
    m_hunger = qMax(0, m_hunger - 3);
    if (m_hunger <= 20 && !m_hungryAlerted) {
        m_hungryAlerted = true;
        emit hungryAlert();
        emit moodChanged(SpineRenderer::Hungry);
    }

    // 无聊值上升
    m_boredom = qMin(100, m_boredom + 4);
    if (m_boredom >= 70 && !m_boredomAlerted) {
        m_boredomAlerted = true;
        emit boredomAlert();
        emit moodChanged(SpineRenderer::Bored);
    }
}
