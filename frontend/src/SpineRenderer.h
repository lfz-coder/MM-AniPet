/**
 * @file    SpineRenderer.h
 * @brief   Spine 骨骼动画渲染器 —— 使用 spine-cpp v3.8 运行时
 * @details
 * 封装了 Spine 运行时库的加载与渲染流程：
 * - 加载 Spine 角色资源（atlas/skeleton atlas/json/png 三元组）
 * - 每帧更新骨骼动画状态并离屏渲染到 QImage
 * - 支持 Region Attachment 和 Mesh Attachment 的三角变换渲染
 * - 提供情绪状态对应的时间缩放控制
 *
 * 第三方库依赖：spine-cpp v3.8 (Esoteric Software)
 * 官方文档：https://esotericsoftware.com/spine-runtimes
 * @author  lfz-coder
 * @date    2026
 */

#pragma once

#include <QObject>
#include <QPainter>
#include <QTimer>
#include <QImage>
#include <QElapsedTimer>
#include <QStringList>

// ---- 前向声明 Spine 命名空间下的类型 ------------------------
namespace spine {
    class Atlas;
    class SkeletonData;
    class Skeleton;
    class AnimationStateData;
    class AnimationState;
}

/**
 * @class SpineRenderer
 * @brief Spine 骨骼动画渲染器
 *
 * 封装 spine-cpp v3.8 运行时，提供角色加载、动画播放、
 * 状态控制与离屏渲染功能。
 */
class SpineRenderer : public QObject
{
    Q_OBJECT

public:
    /// 宠物情绪/状态枚举（对应 Spine 动画轨道）
    enum PetState {
        Idle,       ///< 待机
        Walk,       ///< 走路
        Sleep,      ///< 睡觉
        Happy,      ///< 开心
        Sad,        ///< 伤心
        Hungry,     ///< 饥饿
        Bored,      ///< 无聊
        Excited,    ///< 兴奋
        Shy,        ///< 害羞
        Surprised   ///< 惊讶
    };

    explicit SpineRenderer(QObject *parent = nullptr);
    ~SpineRenderer();

    /// 加载 Spine 角色资源
    /// @param atlasPath  atlas 文件路径
    /// @param jsonPath   skeleton JSON 文件路径
    /// @param pngPath    纹理 PNG 文件路径
    /// @return 加载成功返回 true
    bool loadCharacter(const char *atlasPath, const char *jsonPath,
                       const char *pngPath);

    /// 设置当前情绪状态（影响时间缩放）
    void setState(PetState state);

    /// 按名称播放动画
    /// @param name  动画名称
    /// @param loop  是否循环播放
    /// @return 找到动画并播放成功返回 true
    bool playAnimation(const QString &name, bool loop = true);

    /// 获取所有可用动画名称列表
    QStringList getAnimationNames() const;

    /// 获取 Spine 角色默认尺寸
    QSize defaultSize() const;

    /// 将当前缓存帧绘制到指定矩形区域
    /// @param painter  绘制目标 QPainter
    /// @param bounds   绘制边界矩形
    /// @return 实际渲染区域
    QRect paint(QPainter *painter, const QRect &bounds);

signals:
    void frameChanged();  ///< 新帧已就绪，需要重绘

private slots:
    void advanceFrame();  ///< 推进一帧动画

private:
    /// 将当前骨骼状态渲染到离屏图像
    void renderToImage();

    // —— Spine C 运行时对象（拥有所有权）———————————————
    spine::Atlas *m_atlas = nullptr;
    spine::SkeletonData *m_skeletonData = nullptr;
    spine::Skeleton *m_skeleton = nullptr;
    spine::AnimationStateData *m_animStateData = nullptr;
    spine::AnimationState *m_animState = nullptr;

    // —— 渲染缓存 ——————————————————————————————————————————
    QImage m_textureImage;          ///< 纹理图集（PNG）
    QImage m_cachedFrame;           ///< 当前帧的离屏渲染结果
    QTimer m_timer;                 ///< 帧刷新定时器（~60 FPS）
    QElapsedTimer m_frameTimer;     ///< 帧间计时器
    PetState m_state = Idle;        ///< 当前情绪状态
    float m_timeScale = 1.0f;       ///< 时间缩放系数（由情绪决定）
    bool m_loaded = false;          ///< 是否已成功加载角色
};
