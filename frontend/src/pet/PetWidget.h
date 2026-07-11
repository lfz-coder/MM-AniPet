/**
 * @file    PetWidget.h
 * @brief   桌面宠物控件 —— Spine 动画渲染、气泡对话、拖拽交互
 * @details
 * 宠物的核心展示组件，负责：
 * - 使用 SpineRenderer 渲染 Spine 骨骼动画
 * - 显示气泡文字（对话、状态提示）
 * - 处理鼠标交互（单击/双击/右键菜单/拖拽）
 * - 接受文件拖放投喂
 * - 情绪动画映射
 * @author  lfz-coder
 * @date    2026
 */

#pragma once

#include <QWidget>
#include <QMenu>
#include <QTimer>
#include <QPropertyAnimation>
#include "SpineRenderer.h"
#include "SpriteRenderer.h"
#include "DragHandler.h"

/**
 * @class PetWidget
 * @brief 桌面宠物控件
 *
 * 集成了 Spine 骨骼动画渲染、气泡文字显示、鼠标交互
 * 和拖拽投喂功能的桌面宠物主体控件。
 */
class PetWidget : public QWidget
{
    Q_OBJECT
    Q_PROPERTY(qreal bubbleOpacity READ bubbleOpacity WRITE setBubbleOpacity)

    qreal bubbleOpacity() const { return m_bubbleOpacity; }
    void setBubbleOpacity(qreal opacity);

public:
    /**
     * @brief 构造函数
     * @param parent 父控件指针，可为空
     */
    explicit PetWidget(QWidget *parent = nullptr);

    /**
     * @brief 显示气泡文字
     * @param text 要显示的文本内容
     * @param durationMs 气泡显示时长，单位毫秒，默认 3000 ms
     *
     * 该方法会启动内部计时器，在指定时长后自动隐藏气泡。
     */
    void showBubble(const QString &text, int durationMs = 3000);

    /**
     * @brief 设置语音监听状态
     * @param active true 表示进入监听动画，false 表示停止监听
     */
    void setListening(bool active);

    /**
     * @brief 返回控件建议尺寸
     * @return 建议的控件大小
     */
    QSize sizeHint() const override;

    DragHandler m_dragHandler;  ///< 拖拽/点击手势识别器，用于处理文件投喂和拖动行为

signals:
    /// 请求打开聊天窗口
    void openChatRequested();

    /// 请求打开设置面板
    void openSettingsRequested();

    /// 请求切换到休眠状态
    void sleepRequested();

    /// 请求退出应用程序
    void exitRequested();

    /// 通知宠物被抚摸（单击触发）
    void petted();

    /**
     * @brief 语音唤醒状态切换信号
     * @param enabled 是否启用语音唤醒
     */
    void voiceToggled(bool enabled);

    /**
     * @brief 语音播报状态切换信号
     * @param enabled 是否启用语音播报
     */
    void speechToggled(bool enabled);

    /// 请求打开知识库窗口
    void openKnowledgeRequested();

protected:
    /**
     * @brief 绘制控件内容
     * @param event 绘制事件对象
     */
    void paintEvent(QPaintEvent *event) override;

    /**
     * @brief 处理鼠标按下事件
     * @param event 鼠标事件对象
     */
    void mousePressEvent(QMouseEvent *event) override;

    /**
     * @brief 处理鼠标移动事件
     * @param event 鼠标事件对象
     */
    void mouseMoveEvent(QMouseEvent *event) override;

    /**
     * @brief 处理鼠标释放事件
     * @param event 鼠标事件对象
     */
    void mouseReleaseEvent(QMouseEvent *event) override;

private:
    /**
     * @brief 初始化右键菜单项及动作
     */
    void setupMenu();

    /**
     * @brief 处理单击交互逻辑
     */
    void onSingleClick();

    /**
     * @brief 播放当前情绪反应动画或文本反馈
     */
    void playReaction();

    SpineRenderer m_renderer;       ///< Spine 骨骼动画渲染器实例
    SpriteRenderer m_fallback;      ///< 回退用程序化矢量渲染器（Spine 不可用时使用）
    bool m_spineLoaded = false;     ///< Spine 是否成功加载
    QMap<SpineRenderer::PetState, QString> m_moodAnimations;  ///< 情绪状态到动画名称的映射表

public:
    /**
     * @brief 加载 Spine 角色资源
     * @param atlasPath Spine atlas 文件路径
     * @param jsonPath Spine skeleton json 文件路径
     * @param pngPath Spine 纹理图片文件路径
     * @return 成功返回 true，否则返回 false
     */
    bool loadSpineCharacter(const QString &atlasPath, const QString &jsonPath,
                            const QString &pngPath);

    /**
     * @brief 获取当前角色的所有可用动画名称
     * @return 动画名称列表
     */
    QStringList getAnimationNames() const { return m_renderer.getAnimationNames(); }

    /**
     * @brief 应用宠物情绪状态
     * @param mood 要设置的情绪状态
     */
    void applyMood(SpineRenderer::PetState mood);

    /**
     * @brief 设置情绪状态对应的动画名称
     * @param mood 情绪状态
     * @param animName 对应的动画名称
     */
    void setMoodAnimation(SpineRenderer::PetState mood, const QString &animName);

    /**
     * @brief 获取情绪动画映射表
     * @return 情绪到动画名称的映射表副本
     */
    QMap<SpineRenderer::PetState, QString> moodAnimations() const { return m_moodAnimations; }

    QMenu m_menu;                   ///< 右键上下文菜单，用于显示系统操作入口
    QString m_bubbleText;           ///< 当前气泡显示文本内容
    QTimer m_bubbleTimer;           ///< 气泡自动隐藏定时器

    QStringList m_reactions = {"诶嘿~", "喵！", "不要戳我啦~", "好开心喵~", "哼!"};
                                  ///< 随机反应文本列表，用于单击/抚摸反馈

    bool m_listening = false;       ///< 是否处于语音监听状态
    QTimer m_listenAnimTimer;       ///< 语音监听动画更新定时器
    int m_listenDots = 0;           ///< 监听状态的点动画计数，范围通常为 0-3

    QPropertyAnimation m_bubbleAnim;     ///< 气泡透明度动画
    qreal m_bubbleOpacity = 0.0;         ///< 当前气泡透明度
    int m_bubbleTranslateY = 0;           ///< 气泡 Y 偏移（动画用）
};
