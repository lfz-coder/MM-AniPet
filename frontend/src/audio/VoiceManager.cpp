/**
 * @file    VoiceManager.cpp
 * @brief   语音唤醒管理器 —— 留存接口
 * @details
 * 语音识别为预留功能。需要本地 STT 引擎或独立语音服务。
 * 当前保持 enable/disable 信号机制，实际语音检测待后续集成。
 * @author  AniPet Team
 * @date    2026
 */

#include "VoiceManager.h"

VoiceManager::VoiceManager(QObject *parent)
    : QObject(parent)
{
    // 语音唤醒为预留功能，暂不启动轮询
}

void VoiceManager::setEnabled(bool enabled)
{
    m_enabled = enabled;
    if (enabled) {
        emit listeningStarted();
    } else {
        emit listeningStopped();
    }
}
