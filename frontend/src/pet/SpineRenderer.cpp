/**
 * @file    SpineRenderer.cpp
 * @brief   Spine 骨骼动画渲染器 —— 实现
 * @details
 * 使用 spine-cpp v3.8 运行时库实现：
 * - PNG 纹理加载（使用 C stdio 避免 QImage 内部分配）
 * - Atlas/Skeleton JSON 解析与绑定
 * - 通过 Region Attachment 和 Mesh Attachment 的三角变换
 *   实现骨骼动画的离屏渲染
 * - 情绪状态对应的时间缩放控制
 *
 * 第三方库依赖：spine-cpp v3.8
 * @author  lfz-coder
 * @date    2026
 */

#include "SpineRenderer.h"

#include <QPainter>
#include <QPainterPath>
#include <QPolygonF>
#include <QDebug>
#include <spine/spine.h>
#include <vector>
#include <cstdio>
#include <cstdlib>

// ============================================================================
// Spine 扩展注册（spine-cpp 运行时要求）
// ============================================================================
namespace spine {
    SpineExtension *getDefaultExtension() {
        return new DefaultSpineExtension();
    }
}

// ── 构造函数 ————————————————————————————————————————————————————————
SpineRenderer::SpineRenderer(QObject *parent)
    : QObject(parent)
{
    m_timer.setInterval(16);  // ~60 FPS【设置周期】
    m_timer.setTimerType(Qt::PreciseTimer);
    connect(&m_timer, &QTimer::timeout, this, &SpineRenderer::advanceFrame);
}

// ── 析构函数 ————————————————————————————————————————————————————————
SpineRenderer::~SpineRenderer()
{
    m_timer.stop();
    delete m_atlas;
    delete m_skeletonData;
    delete m_skeleton;
    delete m_animStateData;
    delete m_animState;
}

// ============================================================================
// loadCharacter —— 加载 Spine 角色资源（atlas/json/png）
// ============================================================================
bool SpineRenderer::loadCharacter(const char *atlasPath, const char *jsonPath,
                                   const char *pngPath)
{
    m_timer.stop();

    // —— 清理旧资源 ——————————————————————————————————————————
    delete m_atlas;
    delete m_skeletonData;
    delete m_skeleton;
    delete m_animStateData;
    delete m_animState;
    m_atlas = nullptr;
    m_skeletonData = nullptr;
    m_skeleton = nullptr;
    m_animStateData = nullptr;
    m_animState = nullptr;

    // —— 加载 PNG 纹理（使用 C stdio 避免 QImage(const char*) 内部分配）——
    {
        FILE *fp = fopen(pngPath, "rb");
        if (!fp) {
            qWarning() << "SpineRenderer: cannot open" << pngPath;
            return false;
        }
        fseek(fp, 0, SEEK_END);
        long sz = ftell(fp);
        fseek(fp, 0, SEEK_SET);
        unsigned char *buf = (unsigned char *)malloc(sz);
        if (!buf) { fclose(fp); return false; }
        fread(buf, 1, sz, fp);
        fclose(fp);
        m_textureImage = QImage();
        m_textureImage.loadFromData(buf, (int)sz, "PNG");
        free(buf);
    }

    if (m_textureImage.isNull()) {
        qWarning() << "SpineRenderer: failed to load texture" << pngPath;
        return false;
    }
    // 预乘 Alpha —— 渲染管线要求
    m_textureImage = m_textureImage.convertToFormat(QImage::Format_ARGB32_Premultiplied);

    // —— 加载 Atlas ——————————————————————————————————————————
    m_atlas = new spine::Atlas(atlasPath, nullptr);
    if (!m_atlas || m_atlas->getPages().size() == 0) {
        qWarning() << "SpineRenderer: failed to load atlas" << atlasPath;
        return false;
    }

    // —— 解析 Skeleton JSON —————————————————————————————————
    spine::SkeletonJson json(m_atlas);
    json.setScale(1.0f);
    m_skeletonData = json.readSkeletonDataFile(jsonPath);
    if (!m_skeletonData) {
        qWarning() << "SpineRenderer: failed to load skeleton" << jsonPath
                   << "error:" << json.getError().buffer();
        return false;
    }

    // —— 创建骨骼实例 ————————————————————————————————————————
    m_skeleton = new spine::Skeleton(m_skeletonData);
    m_skeleton->setPosition(0, 0);
    m_skeleton->updateWorldTransform();

    // —— 创建动画状态机（默认混合时间 0.25 秒）————————————
    m_animStateData = new spine::AnimationStateData(m_skeletonData);
    m_animStateData->setDefaultMix(0.25f);
    m_animState = new spine::AnimationState(m_animStateData);

    // 播放第一个可用动画
    auto &anims = m_skeletonData->getAnimations();
    if (anims.size() > 0) {
        m_animState->setAnimation(0, anims[0]->getName().buffer(), true);
    }

    m_loaded = true;
    m_frameTimer.start();
    m_timer.start();
    // 立即渲染第一帧
    advanceFrame();
    return true;
}

// ============================================================================
// setState —— 根据情绪状态调整动画播放速度
// ============================================================================
void SpineRenderer::setState(PetState state)
{
    m_state = state;
    switch (state) {
    case Idle:    m_timeScale = 1.0f; break;
    case Walk:    m_timeScale = 1.5f; break;
    case Sleep:   m_timeScale = 0.3f; break;
    case Happy:   m_timeScale = 1.3f; break;
    case Sad:     m_timeScale = 0.7f; break;
    case Hungry:  m_timeScale = 0.8f; break;
    case Bored:   m_timeScale = 0.9f; break;
    case Excited: m_timeScale = 2.0f; break;
    case Shy:     m_timeScale = 1.2f; break;
    case Surprised: m_timeScale = 1.8f; break;
    }
}

// ---------------------------------------------------------------------------
// playAnimation —— 按名称查找并播放动画
// ---------------------------------------------------------------------------
bool SpineRenderer::playAnimation(const QString &name, bool loop)
{
    if (!m_skeletonData || !m_animState) return false;

    auto &anims = m_skeletonData->getAnimations();
    QByteArray key = name.toUtf8();
    for (size_t i = 0; i < anims.size(); i++) {
        if (strcmp(anims[i]->getName().buffer(), key.constData()) == 0) {
            m_animState->setAnimation(0, anims[i]->getName().buffer(), loop);
            return true;
        }
    }
    return false;
}

QStringList SpineRenderer::getAnimationNames() const
{
    QStringList names;
    if (m_skeletonData) {
        auto &anims = m_skeletonData->getAnimations();
        for (size_t i = 0; i < anims.size(); i++)
            names << QString::fromUtf8(anims[i]->getName().buffer());
    }
    return names;
}

QSize SpineRenderer::defaultSize() const
{
    if (m_skeletonData) {
        float w = m_skeletonData->getWidth();
        float h = m_skeletonData->getHeight();
        const float maxDisp = 280.0f;
        float scale = maxDisp / qMax(w, h);
        if (scale < 1.0f)
            return QSize((int)(w * scale), (int)(h * scale));
        return QSize((int)w, (int)h);
    }
    return QSize(200, 300);
}

// ---------------------------------------------------------------------------
// advanceFrame —— 推进一帧动画（定时器回调）
// ---------------------------------------------------------------------------
void SpineRenderer::advanceFrame()
{
    if (!m_loaded || !m_skeleton || !m_animState) return;

    float delta = m_timeScale * (float)m_frameTimer.restart() / 1000.0f;
    if (delta <= 0.0f || delta > 0.1f) delta = m_timeScale * 0.016f;
    m_animState->update(delta);
    m_animState->apply(*m_skeleton);
    m_skeleton->updateWorldTransform();

    renderToImage();
    emit frameChanged();
}

// ============================================================================
// Region Attachment 渲染 —— 四边形到四边形的投影变换
// ============================================================================
static void renderRegion(QPainter &p, spine::RegionAttachment *region,
                         spine::Bone &bone, const QImage &texture,
                         float offsetX, float offsetY,
                         float displayScale, float frameH)
{
    float worldVerts[8];
    region->computeWorldVertices(bone, worldVerts, 0, 2);

    float texW = (float)texture.width();
    float texH = (float)texture.height();

    spine::Vector<float> &uvVec = region->getUVs();
    float *uvs = uvVec.buffer();

    // 世界坐标 → 屏幕坐标（Y 轴翻转）
    auto toX = [&](float wx) { return wx * displayScale + offsetX; };
    auto toY = [&](float wy) { return frameH - (wy * displayScale + offsetY); };

    QPolygonF target(4);
    target[0] = QPointF(toX(worldVerts[0]), toY(worldVerts[1]));
    target[1] = QPointF(toX(worldVerts[2]), toY(worldVerts[3]));
    target[2] = QPointF(toX(worldVerts[4]), toY(worldVerts[5]));
    target[3] = QPointF(toX(worldVerts[6]), toY(worldVerts[7]));

    QPolygonF source(4);
    source[0] = QPointF(uvs[0] * texW, uvs[1] * texH);
    source[1] = QPointF(uvs[2] * texW, uvs[3] * texH);
    source[2] = QPointF(uvs[4] * texW, uvs[5] * texH);
    source[3] = QPointF(uvs[6] * texW, uvs[7] * texH);

    // 四边形→四边形投影变换
    QTransform xform;
    if (QTransform::quadToQuad(source, target, xform)) {
        QPainterPath clip;
        clip.addPolygon(target);
        p.save();
        p.setClipPath(clip);
        p.setTransform(xform, true);
        p.drawImage(QPointF(0, 0), texture);
        p.restore();
    }
}

// ============================================================================
// Mesh Attachment 渲染 —— 逐三角形仿射变换
// ============================================================================

// ---------------------------------------------------------------------------
// affineFromTriangles —— 从三对三角形顶点推导仿射变换矩阵
// ---------------------------------------------------------------------------
static QTransform affineFromTriangles(const QPointF &s0, const QPointF &s1, const QPointF &s2,
                                       const QPointF &t0, const QPointF &t1, const QPointF &t2)
{
    double su1 = s1.x() - s0.x(), sv1 = s1.y() - s0.y();
    double su2 = s2.x() - s0.x(), sv2 = s2.y() - s0.y();
    double tx1 = t1.x() - t0.x(), ty1 = t1.y() - t0.y();
    double tx2 = t2.x() - t0.x(), ty2 = t2.y() - t0.y();

    double det = su1 * sv2 - su2 * sv1;
    if (qFuzzyIsNull(det)) return QTransform();

    double a = (tx1 * sv2 - tx2 * sv1) / det;
    double b = (tx2 * su1 - tx1 * su2) / det;
    double c = t0.x() - a * s0.x() - b * s0.y();

    double d = (ty1 * sv2 - ty2 * sv1) / det;
    double e_v = (ty2 * su1 - ty1 * su2) / det;
    double f = t0.y() - d * s0.x() - e_v * s0.y();

    return QTransform(a, d, 0, b, e_v, 0, c, f, 1);
}

static void renderMesh(QPainter &p, spine::MeshAttachment *mesh,
                       spine::Slot &slot, const QImage &texture,
                       float offsetX, float offsetY,
                       float displayScale, float frameH)
{
    float texW = (float)texture.width();
    float texH = (float)texture.height();

    size_t wvl = mesh->getWorldVerticesLength();
    std::vector<float> worldVerts(wvl);
    mesh->computeWorldVertices(slot, 0, wvl, worldVerts.data(), 0, 2);

    spine::Vector<float> &uvVec = mesh->getUVs();
    float *uvs = uvVec.buffer();
    spine::Vector<unsigned short> &triangles = mesh->getTriangles();

    auto toX = [&](float wx) { return wx * displayScale + offsetX; };
    auto toY = [&](float wy) { return frameH - (wy * displayScale + offsetY); };

    float *wv = worldVerts.data();
    for (size_t ti = 0; ti + 2 < triangles.size(); ti += 3) {
        int i0 = triangles[ti];
        int i1 = triangles[ti + 1];
        int i2 = triangles[ti + 2];

        QPointF s0(uvs[i0 * 2] * texW, uvs[i0 * 2 + 1] * texH);
        QPointF s1(uvs[i1 * 2] * texW, uvs[i1 * 2 + 1] * texH);
        QPointF s2(uvs[i2 * 2] * texW, uvs[i2 * 2 + 1] * texH);

        QPointF t0(toX(wv[i0 * 2]), toY(wv[i0 * 2 + 1]));
        QPointF t1(toX(wv[i1 * 2]), toY(wv[i1 * 2 + 1]));
        QPointF t2(toX(wv[i2 * 2]), toY(wv[i2 * 2 + 1]));

        QTransform xform = affineFromTriangles(s0, s1, s2, t0, t1, t2);
        if (!xform.isIdentity()) {
            QPainterPath clip;
            clip.addPolygon(QPolygonF({t0, t1, t2}));
            p.save();
            p.setClipPath(clip);
            p.setTransform(xform, true);
            p.drawImage(QPointF(0, 0), texture);
            p.restore();
        }
    }
}

// ============================================================================
// renderToImage —— 将当前骨骼状态渲染到离屏图像
// ============================================================================
void SpineRenderer::renderToImage()
{
    if (!m_loaded || !m_skeleton) return;

    float skelW = m_skeletonData->getWidth();
    float skelH = m_skeletonData->getHeight();
    if (skelW <= 0) skelW = 400;
    if (skelH <= 0) skelH = 600;

    const float renderMaxDim = 600.0f;
    float renderScale = renderMaxDim / qMax(skelW, skelH);
    if (renderScale > 1.0f) renderScale = 1.0f;

    int frameW = (int)(skelW * renderScale);
    int frameH = (int)(skelH * renderScale);
    float frameHf = (float)frameH;

    float offsetX = -m_skeletonData->getX() * renderScale;
    float offsetY = -m_skeletonData->getY() * renderScale;

    QImage frame(frameW, frameH, QImage::Format_ARGB32_Premultiplied);
    frame.fill(Qt::transparent);

    QPainter p(&frame);
    p.setRenderHint(QPainter::Antialiasing, false);

    // 按绘制顺序遍历所有 Slot，选择合适的 Attachment 渲染路径
    auto &drawOrder = m_skeleton->getDrawOrder();
    for (size_t i = 0; i < drawOrder.size(); i++) {
        spine::Slot *slot = drawOrder[i];
        if (!slot || !slot->getBone().isActive()) continue;

        spine::Attachment *attachment = slot->getAttachment();
        if (!attachment) continue;

        // Region Attachment：四边形投影变换
        if (attachment->getRTTI().isExactly(spine::RegionAttachment::rtti)) {
            spine::RegionAttachment *region = (spine::RegionAttachment *)attachment;
            renderRegion(p, region, slot->getBone(), m_textureImage,
                        offsetX, offsetY, renderScale, frameHf);
        }
        // Mesh Attachment：逐三角形仿射变换
        else if (attachment->getRTTI().isExactly(spine::MeshAttachment::rtti)) {
            spine::MeshAttachment *mesh = (spine::MeshAttachment *)attachment;
            renderMesh(p, mesh, *slot, m_textureImage,
                      offsetX, offsetY, renderScale, frameHf);
        }
    }

    p.end();
    m_cachedFrame = frame;
}

// ============================================================================
// paint —— 将缓存帧绘制到目标 Painter 的指定区域
// ============================================================================
QRect SpineRenderer::paint(QPainter *painter, const QRect &bounds)
{
    if (m_cachedFrame.isNull()) return QRect();

    QSize imgSize = m_cachedFrame.size();
    QSize renderSize = imgSize.scaled(bounds.size(), Qt::KeepAspectRatio);
    int x = bounds.x() + (bounds.width() - renderSize.width()) / 2;
    int y = bounds.y() + (bounds.height() - renderSize.height()) / 2;
    QRect target(x, y, renderSize.width(), renderSize.height());

    painter->setRenderHint(QPainter::SmoothPixmapTransform);
    painter->drawImage(target, m_cachedFrame);
    painter->setRenderHint(QPainter::SmoothPixmapTransform, false);

    return target;
}
