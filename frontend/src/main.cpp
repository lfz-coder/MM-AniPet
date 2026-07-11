/**
 * @file    main.cpp
 * @brief   AniPet 桌面宠物 —— 应用程序入口
 * @details
 * 创建 QApplication 实例并启动 MainWindow。
 * AniPet 是一个基于 Qt6 和 Spine 骨骼动画的桌面宠物伴侣应用，
 * 支持 AI 对话、语音交互、情绪模拟和 Agent 任务执行。
 * @author  lfz-coder
 * @date    2025
 */

#include <QApplication>
#include "app/MainWindow.h"

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName("AniPet");
    // 关闭所有窗口时不退出 —— 桌面宠物常驻系统托盘
    app.setQuitOnLastWindowClosed(false);

    MainWindow window;
    window.show();

    return app.exec();
}
