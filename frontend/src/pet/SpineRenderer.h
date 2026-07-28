/**
 * @file    SpineRenderer.h
 * @brief   Spine 骨骼动画渲染器 —— 使用 spine-cpp v3.8 运行时
 * @details
 * 封装了 Esoteric Software Spine 骨骼动画运行时的完整加载与渲染管线。
 * 是桌面宠物动画系统的核心组件，由 PetWidget 持有。
 *
 * 【Spine 运行时架构】
 *   spine-cpp v3.8 运行时对象生命周期：
 *   - Atlas（纹理图集）→ SkeletonData（骨骼数据）→ Skeleton（骨骼实例）
 *   - AnimationStateData（动画状态数据）→ AnimationState（动画状态机）
 *   - 对象依赖链：Atlas → SkeletonData → Skeleton + AnimationState
 *   - 析构时按依赖链逆序释放：AnimationState → AnimationStateData
 *     → Skeleton → SkeletonData → Atlas
 *
 * 【资源加载】
 *   loadCharacter(atlasPath, jsonPath, pngPath)
 *   1. 从文件读取 atlas 文本数据与 PNG 纹理
 *   2. 创建 spine::Atlas（解析 atlas 格式、绑定纹理）
 *   3. 创建 spine::SkeletonJson（JSON 格式的骨骼数据读取器）
 *   4. 读取骨骼数据 → spine::SkeletonData
 *   5. 创建 spine::Skeleton（骨骼实例，设置初始姿态）
 *   6. 创建 spine::AnimationStateData + spine::AnimationState（动画状态机）
 *   7. 加载成功 → m_loaded = true
 *
 * 【渲染管线】
 *   advanceFrame()（~60 FPS 定时器触发）
 *   1. 计算帧间时间 delta（m_frameTimer.elapsed() / 1000.0f）
 *   2. 施加情绪时间缩放：delta *= m_timeScale
 *   3. AnimationState::update(delta) —— 更新动画进度、混合过渡
 *   4. AnimationState::apply(*m_skeleton) —— 将动画数据应用到骨骼
 *   5. Skeleton::updateWorldTransform() —— 更新骨骼世界变换矩阵
 *   6. renderToImage() —— 遍历 slot 渲染到 QImage
 *   7. emit frameChanged() —— 通知 PetWidget 重绘
 *
 * 【情绪状态与时间缩放】
 *   - Idle → timeScale = 1.0（正常速度）
 *   - Happy / Excited → timeScale = 1.3（加速，活泼感）
 *   - Sad → timeScale = 0.7（减速，低落感）
 *   - Sleep → timeScale = 0.3（极慢速，睡眠感）
 *   - Walk → timeScale = 1.0（正常走路速度）
 *
 * 【渲染技术细节】
 *   renderToImage() 支持的 Attachment 类型：
 *   - RegionAttachment：四边形渲染（纹理区域映射）
 *     算法：computeWorldVertices → 4 顶点 → QPainter::drawPolygon 带纹理
 *   - MeshAttachment：三角网格渲染（Free-Form Deformation）
 *     算法：computeWorldVertices → N 个三角形 → QPainter::drawPolygon
 *   - 其他 Attachment（BoundingBox、Clipping、Path）在渲染时跳过
 *
 * 【性能考虑】
 *   - m_cachedFrame 作为离屏渲染目标，避免每帧直接在屏幕上绘制
 *   - 渲染结果缓存在 QImage 中，paint() 调用时仅做缩放 blit
 *   - 定时器帧率 ≈ 60 FPS（16ms 间隔），可根据 CPU 负载调整
 *
 * 第三方库依赖：spine-cpp v3.8 (Esoteric Software)
 * 官方文档：https://esotericsoftware.com/spine-runtimes
 *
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
// 避免在头文件中包含 Spine 的完整头文件，减少编译依赖
namespace spine {
    class Atlas;                  ///< 纹理图集（解析 .atlas 文件，管理纹理页）
    class SkeletonData;           ///< 骨骼数据模板（从 .json/.skel 加载，只读）
    class Skeleton;               ///< 骨骼实例（可修改姿态，应用动画后的运行时状态）
    class AnimationStateData;     ///< 动画状态数据模板（定义动画之间的混合参数）
    class AnimationState;         ///< 动画状态机实例（跟踪当前动画、混合、时间进度）
}

/**
 * @class SpineRenderer
 * @brief Spine 骨骼动画渲染器（spine-cpp v3.8 运行时封装）
 *
 * 封装了 Spine 骨骼动画的完整生命周期：加载 → 播放 → 更新 → 离屏渲染。
 * 提供情绪状态到动画名称的映射，以及基于情绪的时间缩放控制。
 */
class SpineRenderer : public QObject
{
    Q_OBJECT

public:
    /**
     * @brief 宠物情绪/状态枚举
     *
     * 每个枚举值对应 Spine 骨架中的一个动画轨道。
     * 通过 setState() 切换状态时，SpineRenderer 会：
     * 1. 改变时间缩放系数（m_timeScale）
     * 2. 播放对应的动画
     * 3. 触发 PetWidget 重绘
     *
     * 注：枚举值顺序不影响功能，仅用于 switch-case 和映射表。
     */
    enum PetState {
        Idle,       ///< 待机（默认状态，正常速度）
        Walk,       ///< 走路（水平移动动画，正常速度）
        Sleep,      ///< 睡觉（缓慢呼吸动画，0.3x 速度）
        Happy,      ///< 开心（活泼跳跃/摇尾巴，1.3x 速度）
        Sad,        ///< 伤心（垂头丧气/慢动作，0.7x 速度）
        Hungry,     ///< 饥饿（揉肚子/舔嘴，1.0x 速度）
        Bored,      ///< 无聊（打哈欠/转圈，1.0x 速度）
        Excited,    ///< 兴奋（快速跳动/蹦跳，1.3x 速度）
        Shy,        ///< 害羞（躲闪/捂脸，1.0x 速度）
        Surprised   ///< 惊讶（瞪大眼睛/后跳，1.2x 速度）
    };

    /**
     * @brief 构造 Spine 渲染器
     * @param parent 父 QObject 指针，用于 Qt 对象树生命周期管理，可为 nullptr
     *
     * 初始化工作：
     * - 设置 m_state = Idle，m_timeScale = 1.0f
     * - 启动 m_timer 帧刷新定时器（~60 FPS / 16ms）
     * - 启动 m_frameTimer 帧间计时器
     * - 所有 Spine 运行时指针初始化为 nullptr
     *
     * 注意：构造后需要调用 loadCharacter() 加载角色资源才能开始渲染，
     * 否则 paint() 调用不会绘制任何内容。
     */
    explicit SpineRenderer(QObject *parent = nullptr);

    /**
     * @brief 析构 —— 按依赖链逆序释放 Spine 运行时对象
     *
     * 释放顺序（严格遵循 Spine 运行时要求）：
     * 1. spine::AnimationState（停止当前动画、释放状态机）
     * 2. spine::AnimationStateData（释放混合参数定义）
     * 3. spine::Skeleton（释放骨骼实例及运行时 slot/attachment 数据）
     * 4. spine::SkeletonData（释放骨骼模板数据）
     * 5. spine::Atlas（释放纹理图集和纹理页内存）
     *
     * @note 释放顺序错误可能导致段错误（SkeletonData 必须在 Skeleton 之后释放）
     */
    ~SpineRenderer();

    /**
     * @brief 加载 Spine 角色资源（atlas + skeleton JSON + 纹理 PNG）
     * @param atlasPath Spine atlas 文件的绝对或相对路径（.atlas 或 .atlas.txt）
     *        atlas 文件定义了纹理图集的区域映射和渲染参数
     * @param jsonPath Spine skeleton JSON 文件的路径（.json）
     *        包含骨骼层级、slot 定义、动画关键帧和 IK 约束等所有骨架数据
     * @param pngPath Spine 纹理图片文件的路径（.png）
     *        包含角色所有 body part 的纹理（从 Spine 导出时生成的纹理图集）
     * @return true = 加载成功（m_loaded = true），false = 任一环节失败
     *
     * 加载流程：
     * 1. 读取 PNG 纹理到 QImage（m_textureImage）
     * 2. 从文件读取 atlas 文本，创建 spine::Atlas
     *    - 解析纹理区域坐标（xy, size, offset）
     *    - 绑定纹理页引用
     * 3. 创建 spine::SkeletonJson 读取器
     * 4. 调用 readSkeletonDataFile(jsonPath) 加载骨架数据
     * 5. 创建 spine::Skeleton 实例（setToSetupPose 设置初始姿态）
     * 6. 创建 spine::AnimationStateData（设置默认混合时间）
     * 7. 创建 spine::AnimationState
     * 8. 播放默认动画（若存在 Idle/Walk 动画）
     *
     * 常见失败原因：
     * - 文件路径不正确或文件不存在
     * - atlas 格式与 spine-cpp 版本不兼容
     * - PNG 纹理尺寸与 atlas 定义不匹配
     * - JSON 骨骼数据版本不匹配（需要 v3.8 格式）
     *
     * @note 若加载失败，SpineRenderer 进入降级模式（m_loaded = false），
     * 此时 PetWidget 应切换到 SpriteRenderer 作为备用渲染方案。
     */
    bool loadCharacter(const char *atlasPath, const char *jsonPath,
                       const char *pngPath);

    /**
     * @brief 设置当前情绪/状态
     * @param state 目标情绪状态（PetState 枚举值）
     *
     * 行为：
     * 1. 更新 m_state = state
     * 2. 根据状态设置对应的时间缩放系数 m_timeScale：
     *    - Idle → 1.0   | Happy / Excited → 1.3
     *    - Sad → 0.7    | Sleep → 0.3
     *    - 其他 → 1.0
     * 3. 不自动切换动画 —— 动画切换需外部调用 playAnimation()
     *
     * 调用时机：
     * - PetWidget::applyMood() → 由 DataCenter/ConversationManager 驱动
     * - 用户互动（喂食/抚摸）后情绪变化
     *
     * @note 时间缩放只影响 animationState->update(delta) 中的 delta 值，
     * 不改变定时器实际频率（定时器仍以 ~60 FPS 触发）。
     */
    void setState(PetState state);

    /**
     * @brief 按名称播放指定的 Spine 动画
     * @param name 动画名称（在 Spine Editor 中定义的动画名称）
     *        常见名称："idle"、"walk"、"sleep"、"happy"、"sad" 等
     *        可通过 getAnimationNames() 获取可用列表
     * @param loop 是否循环播放（默认 true）
     *        true → 动画播放到末尾后自动从头开始
     *        false → 动画播放完毕后停留在最后一帧
     * @return true = 找到动画并成功开始播放，false = 动画名称不存在
     *
     * 行为：
     * 1. 在 m_skeletonData 中查找名为 name 的动画
     * 2. 若未找到 → 返回 false
     * 3. 调用 m_animState->setAnimation(0, name, loop)
     *    - trackIndex = 0（使用第 0 号动画轨道）
     *    - 与上一个动画之间的混合过渡由 AnimationStateData 的默认混合时间控制
     *
     * 使用示例：
     * @code
     *   renderer->playAnimation("idle");        // 循环播放待机动画
     *   renderer->playAnimation("jump", false); // 播放一次跳跃动画
     * @endcode
     */
    bool playAnimation(const QString &name, bool loop = true);

    /**
     * @brief 获取当前角色的所有可用动画名称列表
     * @return 动画名称字符串列表（来自 SkeletonData 的 animations 集合）
     *
     * 用途：
     * - 在设置面板中填充动画下拉框（用于情绪动画映射配置）
     * - 调试时查看角色支持哪些动画
     * - 动画名称为空表示角色可能还未加载或动画数据为空
     *
     * 实现：遍历 m_skeletonData->getAnimations() 集合，提取每个 Animation 的 name。
     */
    QStringList getAnimationNames() const;

    /**
     * @brief 获取 Spine 角色在 Spine Editor 中定义的默认尺寸
     * @return 角色默认渲染尺寸（宽度、高度）
     *
     * 计算方式：从 SkeletonData 中读取（若不可用则使用 m_textureImage 的尺寸）。
     * 用于 PetWidget::sizeHint() 确定窗口初始大小。
     *
     * @note 此尺寸可能与实际渲染输出不同（如果设置了骨骼缩放），
     * 仅用作参考值。
     */
    QSize defaultSize() const;

    /**
     * @brief 将当前缓存的渲染帧绘制到指定的 QPainter 目标
     * @param painter 目标 QPainter 对象（通常来自 PetWidget::paintEvent 的 QPainter）
     *        必须处于活跃状态（begin() 已调用）
     * @param bounds 目标绘制矩形区域
     *        渲染帧会在此矩形内居中适配，保持宽高比（Aspect Ratio Fit）
     * @return 实际渲染区域矩形（考虑宽高比适配后的绘制区域）
     *
     * 绘制流程：
     * 1. 检查 m_loaded 和 m_cachedFrame 有效性
     * 2. 计算适配缩放：保持 m_cachedFrame 的宽高比，适配到 bounds
     * 3. 执行缩放绘制：painter->drawImage(targetRect, m_cachedFrame)
     * 4. 可选：绘制调试边框/骨骼线（仅在 Debug 模式下）
     *
     * 调用时机：PetWidget::paintEvent → renderer.paint(&painter, rect())
     *
     * @note m_cachedFrame 由 advanceFrame() → renderToImage() 提前渲染好，
     * paint() 只做缩放和 blit，不执行任何 Spine 骨骼运算。
     */
    QRect paint(QPainter *painter, const QRect &bounds);

signals:
    /**
     * @brief 新帧已渲染完毕（m_cachedFrame 已更新）信号
     *
     * 发射时机：advanceFrame() → renderToImage() 完成后。
     * PetWidget 连接此信号 → 调用 update() 触发 paintEvent → paint() 渲染新帧。
     *
     * @note 此信号以 ~60 FPS 频率发射，连接的槽函数应保持轻量。
     */
    void frameChanged();

private slots:
    /**
     * @brief 推进一帧动画并重新渲染
     *
     * 帧循环（由 m_timer ~60 FPS 触发）：
     * 1. 计算帧间时间差：delta = m_frameTimer.restart() / 1000.0f
     * 2. 施加情绪时间缩放：delta *= m_timeScale
     * 3. 更新动画状态：m_animState->update(delta)
     *    - 推进当前动画时间
     *    - 处理混合过渡（cross-fade between animations）
     *    - 触发动画事件（EventTimeline）
     * 4. 应用动画到骨骼：m_animState->apply(*m_skeleton)
     *    - 将动画关键帧数据应用到每个 bone 的 transform
     *    - 处理 IK 约束
     *    - 更新 slot 的 attachment 可见性
     * 5. 更新骨骼世界变换：m_skeleton->updateWorldTransform()
     *    - 递归计算每个 bone 从本地坐标到世界坐标的变换矩阵
     * 6. 调用 renderToImage() → 更新 m_cachedFrame
     * 7. emit frameChanged() → 触发 PetWidget 重绘
     *
     * @note 若 m_loaded == false（角色未加载），advanceFrame 直接返回，
     * 不执行任何骨骼计算。
     */
    void advanceFrame();

private:
    /**
     * @brief 将当前骨骼状态渲染到离屏图像 m_cachedFrame
     *
     * 渲染流程：
     * 1. 清空 m_cachedFrame（填充透明背景）
     * 2. 创建 QPainter 指向 m_cachedFrame
     * 3. 按 slot 的渲染顺序遍历 m_skeleton->getDrawOrder()：
     *    a. 获取 slot 当前的 attachment
     *    b. 若为 RegionAttachment：
     *       - computeWorldVertices(slot) → 4 个世界坐标顶点
     *       - 将顶点映射到纹理 UV 坐标
     *       - QPainter::drawPolygon(vertices, texture coords)
     *    c. 若为 MeshAttachment：
     *       - computeWorldVertices(slot) → N 个世界坐标顶点
     *       - 按三角形索引列表构建三角形图元
     *       - QPainter::drawPolygon（每个三角形独立绘制）
     *    d. 其他类型 attachment（BoundingBox、Clipping、Path）跳过
     * 4. 混合模式处理（BlendMode::Normal / Additive / Multiply / Screen）
     * 5. 释放 QPainter
     *
     * 三角形渲染说明：
     * - 顶点着色：顶点颜色从 slot 的 color 和 darkColor 获取
     * - 纹理绑定：三角形顶点映射到 atlas 纹理页的对应 UV 区域
     * - 混合模式：Additive（发光效果）、Multiply（阴影效果）等
     *
     * 性能考虑：
     * - 每帧完整重绘所有可见 slot 的 attachment
     * - 对于复杂角色（100+ slot），QPainter 的软件渲染可能成为瓶颈
     * - 后续可考虑切换到 OpenGL 渲染（使用 QOpenGLWidget + Spine 的 GPU 扩展）
     */
    void renderToImage();

    // —— Spine C++ 运行时对象（拥有所有权，析构时按依赖链逆序释放）——
    spine::Atlas *m_atlas = nullptr;
    ///< 纹理图集对象，解析自 .atlas 文件
    ///< 包含所有纹理区域定义（xy, size, offset, rotate）
    ///< 依赖 m_textureImage（纹理数据），必须在 SkeletonData 之前创建

    spine::SkeletonData *m_skeletonData = nullptr;
    ///< 骨骼数据模板，从 .json 文件加载
    ///< 包含 bones、slots、skins、animations、IK constraints 等所有定义
    ///< 只读数据，可被多个 Skeleton 实例共享（当前只有一个实例）
    ///< 依赖 m_atlas（因为 slot 需要关联 attachment 到 atlas 纹理区域）

    spine::Skeleton *m_skeleton = nullptr;
    ///< 骨骼运行时实例（由 m_skeletonData 创建）
    ///< 包含运行时姿态数据（bone transforms、slot attachment 状态等）
    ///< 每帧由 AnimationState::apply() 修改，然后调用 updateWorldTransform()
    ///< 必须在 m_animState 之前存在（AnimationState 操作 Skeleton）

    spine::AnimationStateData *m_animStateData = nullptr;
    ///< 动画状态数据模板，定义动画之间的默认混合时间（mix duration）
    ///< 默认混合时间通常为 0.2-0.3 秒
    ///< 依赖 m_skeletonData（需要知道有哪些动画）

    spine::AnimationState *m_animState = nullptr;
    ///< 动画状态机实例，管理当前播放的动画及其混合过渡
    ///< 支持多轨道（track）同时播放不同动画（如身体动画 + 面部表情动画）
    ///< 依赖 m_animStateData 和 m_skeleton
    ///< advanceFrame() 中调用 update(delta) + apply(*m_skeleton)

    // —— 渲染缓存 ——————————————————————————————————————————
    QImage m_textureImage;
    ///< Spine 角色的纹理图集图片（从 PNG 文件加载）
    ///< 在 loadCharacter() 中加载，在 renderToImage() 中用作文理采样源
    ///< 格式通常为 RGBA8888，支持透明度

    QImage m_cachedFrame;
    ///< 当前帧的离屏渲染结果（RGBA8888，透明背景）
    ///< 由 renderToImage() 在 advanceFrame() 中更新
    ///< 由 paint() 在 paintEvent 中缩放并 blit 到窗口
    ///< 尺寸：与角色设计尺寸一致（通常 256×256 或 512×512）

    QTimer m_timer;
    ///< 帧刷新定时器，以 ~60 FPS（16ms 间隔）触发 advanceFrame()
    ///< 在构造函数中启动，持续运行直到 SpineRenderer 析构
    ///< 可通过 setInterval() 调整帧率（降低帧率以节省 CPU）

    QElapsedTimer m_frameTimer;
    ///< 高精度帧间计时器，使用系统单调时钟（不受系统时间调整影响）
    ///< 在 advanceFrame() 中调用 restart() 获取距上一帧的毫秒级时间差
    ///< 转换为秒后乘以 m_timeScale（情绪时间缩放），传给 AnimationState::update()

    PetState m_state = Idle;
    ///< 当前情绪/状态，决定时间缩放系数 m_timeScale
    ///< 初始值：Idle（待机）
    ///< 通过 setState() 修改，不自动触发动画切换

    float m_timeScale = 1.0f;
    ///< 动画时间缩放系数（由当前情绪状态决定）
    ///< 1.0 = 正常速度，> 1.0 = 加速，< 1.0 = 减速
    ///< 在 advanceFrame() 中与帧间隔 delta 相乘：delta *= m_timeScale

    bool m_loaded = false;
    ///< 是否已成功加载 Spine 角色资源
    ///< true → advanceFrame() 和 paint() 正常执行
    ///< false → 所有渲染操作跳过，PetWidget 应切换到 SpriteRenderer 备用方案
};
