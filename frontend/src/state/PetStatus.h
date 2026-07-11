/**
 * @file    PetStatus.h
 * @brief   宠物状态机 —— 饥饿、无聊、情绪管理
 */

#pragma once

#include <QObject>
#include <QTimer>
#include "pet/SpineRenderer.h"

class PetStatus : public QObject
{
    Q_OBJECT

public:
    explicit PetStatus(QObject *parent = nullptr);

public slots:
    void feed();
    void pet();

signals:
    void hungryAlert();
    void boredomAlert();
    void moodChanged(SpineRenderer::PetState mood);

private slots:
    void tick();

private:
    QTimer m_timer;
    int m_hunger = 100;
    int m_boredom = 0;
    bool m_hungryAlerted = false;
    bool m_boredomAlerted = false;
};
