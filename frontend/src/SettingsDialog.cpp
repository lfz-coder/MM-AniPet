/**
 * @file    SettingsDialog.cpp
 * @brief   设置对话框 —— 实现
 * @details
 * 实现宠物设置的完整界面与交互逻辑：
 * - 基本设置（名称、API Key、提供商、间隔）
 * - Spine 角色扫描（自动检测 atlas/json/png 三元组）
 * - 情绪→动画映射配置
 * - 通过 settingsChanged 信号将变更通知 MainWindow 和后端
 * @author  AniPet Team
 * @date    2025
 */

#include "SettingsDialog.h"

#include <QDir>
#include <QFile>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QScrollArea>
#include <QSet>
#include <QVBoxLayout>

// ============================================================================
// 情绪枚举 ↔ JSON key / 中文标签 映射
// ============================================================================

/// 情绪枚举 → JSON key（如 Idle → "idle"）
QString SettingsDialog::moodKey(SpineRenderer::PetState mood)
{
    switch (mood) {
    case SpineRenderer::Idle:      return QStringLiteral("idle");
    case SpineRenderer::Walk:      return QStringLiteral("walk");
    case SpineRenderer::Sleep:     return QStringLiteral("sleep");
    case SpineRenderer::Happy:     return QStringLiteral("happy");
    case SpineRenderer::Sad:       return QStringLiteral("sad");
    case SpineRenderer::Hungry:    return QStringLiteral("hungry");
    case SpineRenderer::Bored:     return QStringLiteral("bored");
    case SpineRenderer::Excited:   return QStringLiteral("excited");
    case SpineRenderer::Shy:       return QStringLiteral("shy");
    case SpineRenderer::Surprised: return QStringLiteral("surprised");
    }
    return {};
}

/// 情绪枚举 → 中文显示标签（如 Idle → "待机"）
QString SettingsDialog::moodLabel(SpineRenderer::PetState mood)
{
    switch (mood) {
    case SpineRenderer::Idle:      return QStringLiteral("待机");
    case SpineRenderer::Walk:      return QStringLiteral("走路");
    case SpineRenderer::Sleep:     return QStringLiteral("睡觉");
    case SpineRenderer::Happy:     return QStringLiteral("开心");
    case SpineRenderer::Sad:       return QStringLiteral("伤心");
    case SpineRenderer::Hungry:    return QStringLiteral("饥饿");
    case SpineRenderer::Bored:     return QStringLiteral("无聊");
    case SpineRenderer::Excited:   return QStringLiteral("兴奋");
    case SpineRenderer::Shy:       return QStringLiteral("害羞");
    case SpineRenderer::Surprised: return QStringLiteral("惊讶");
    }
    return {};
}

// ── 构造函数 ————————————————————————————————————————————————————————
SettingsDialog::SettingsDialog(QWidget *parent)
    : QDialog(parent)
{
    setWindowTitle(QStringLiteral("小咪设置"));
    setMinimumSize(420, 600);
    setStyleSheet(QStringLiteral("QDialog { background-color: #FFF8F5; }"));

    // ====================================================================
    // 基本设置
    // ====================================================================
    m_petNameEdit.setPlaceholderText(QStringLiteral("小咪"));

    m_apiKeyEdit.setEchoMode(QLineEdit::Password);
    m_apiKeyEdit.setPlaceholderText(QStringLiteral("sk-ant-..."));

    m_providerCombo.addItem(QStringLiteral("Anthropic"), QStringLiteral("anthropic"));
    m_providerCombo.addItem(QStringLiteral("DeepSeek"), QStringLiteral("deepseek"));

    m_apiBaseEdit.setPlaceholderText(QStringLiteral("https://api.deepseek.com"));

    m_intervalMin.setRange(30, 3600);
    m_intervalMin.setValue(300);

    m_intervalMax.setRange(30, 3600);
    m_intervalMax.setValue(900);

    // ====================================================================
    // Spine 模型设置
    // ====================================================================
    m_spinePathEdit.setPlaceholderText(QStringLiteral("E:/GameResource/Spine/Resources"));

    auto *basicGroup = new QGroupBox(QStringLiteral("基本设置"));
    auto *basicForm = new QFormLayout(basicGroup);
    basicForm->addRow(QStringLiteral("宠物名称:"), &m_petNameEdit);
    basicForm->addRow(QStringLiteral("API Key:"), &m_apiKeyEdit);
    basicForm->addRow(QStringLiteral("AI 提供商:"), &m_providerCombo);
    basicForm->addRow(QStringLiteral("API 地址:"), &m_apiBaseEdit);
    basicForm->addRow(QStringLiteral("最小间隔(秒):"), &m_intervalMin);
    basicForm->addRow(QStringLiteral("最大间隔(秒):"), &m_intervalMax);

    // ====================================================================
    // Spine 信息组
    // ====================================================================
    auto *spineGroup = new QGroupBox(QStringLiteral("Spine 模型"));
    auto *spineForm = new QFormLayout(spineGroup);
    spineForm->addRow(QStringLiteral("Spine 路径:"), &m_spinePathEdit);
    spineForm->addRow(QStringLiteral("角色素材:"), &m_spineCharCombo);
    spineForm->addRow(QStringLiteral("动画数量:"), &m_animCountLabel);
    spineForm->addRow(QStringLiteral("动画列表:"), &m_animListLabel);
    m_animListLabel.setWordWrap(true);

    // 路径变更时自动扫描角色
    connect(&m_spinePathEdit, &QLineEdit::editingFinished, this, &SettingsDialog::scanCharacters);

    // ====================================================================
    // 情绪动画配置组
    // ====================================================================
    auto *moodGroup = new QGroupBox(QStringLiteral("情绪动画配置"));
    auto *moodForm = new QFormLayout(moodGroup);

    static const SpineRenderer::PetState allMoods[] = {
        SpineRenderer::Idle, SpineRenderer::Walk, SpineRenderer::Sleep,
        SpineRenderer::Happy, SpineRenderer::Sad,
        SpineRenderer::Hungry, SpineRenderer::Bored,
        SpineRenderer::Excited, SpineRenderer::Shy, SpineRenderer::Surprised,
    };

    for (auto mood : allMoods) {
        auto *combo = new QComboBox;
        combo->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        m_moodCombos[mood] = combo;
        moodForm->addRow(moodLabel(mood) + QStringLiteral(":"), combo);
    }

    // ====================================================================
    // 按钮
    // ====================================================================
    m_saveBtn.setText(QStringLiteral("保存"));
    m_saveBtn.setStyleSheet(QStringLiteral(
        "QPushButton {"
        "  background-color: #E91E63;"
        "  color: white;"
        "  border-radius: 4px;"
        "  padding: 6px 16px;"
        "}"
        "QPushButton:hover {"
        "  background-color: #D81B60;"
        "}"
        "QPushButton:pressed {"
        "  background-color: #C2185B;"
        "}"));

    m_cancelBtn.setText(QStringLiteral("取消"));

    auto *btnLayout = new QHBoxLayout;
    btnLayout->addStretch();
    btnLayout->addWidget(&m_saveBtn);
    btnLayout->addWidget(&m_cancelBtn);

    // ====================================================================
    // 根布局（带滚动区域）
    // ====================================================================
    auto *scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);

    auto *scrollWidget = new QWidget;
    auto *root = new QVBoxLayout(scrollWidget);
    root->addWidget(basicGroup);
    root->addWidget(spineGroup);
    root->addWidget(moodGroup);
    root->addLayout(btnLayout);
    root->addStretch();

    scroll->setWidget(scrollWidget);

    auto *outerLayout = new QVBoxLayout(this);
    outerLayout->setContentsMargins(0, 0, 0, 0);
    outerLayout->addWidget(scroll);

    // ====================================================================
    // 连接
    // ====================================================================
    connect(&m_saveBtn, &QPushButton::clicked, this, [this]() {
        QJsonObject changes;

        QJsonObject pet;
        pet[QStringLiteral("name")] = m_petNameEdit.text();
        changes[QStringLiteral("pet")] = pet;

        QString apiKey = m_apiKeyEdit.text();
        if (!apiKey.isEmpty()) {
            QJsonObject auth;
            auth[QStringLiteral("api_key")] = apiKey;
            changes[QStringLiteral("auth")] = auth;
        }

        QJsonObject broadcast;
        broadcast[QStringLiteral("interval_min")] = m_intervalMin.value();
        broadcast[QStringLiteral("interval_max")] = m_intervalMax.value();
        changes[QStringLiteral("broadcast")] = broadcast;

        QJsonObject ai;
        ai[QStringLiteral("provider")] = m_providerCombo.currentData().toString();
        ai[QStringLiteral("api_base")] = m_apiBaseEdit.text();
        changes[QStringLiteral("ai")] = ai;

        // Spine 路径 + 角色
        QJsonObject spine;
        spine[QStringLiteral("path")] = m_spinePathEdit.text();
        spine[QStringLiteral("character")] = m_spineCharCombo.currentText();
        changes[QStringLiteral("spine")] = spine;

        // 情绪动画映射
        QJsonObject petMoods;
        for (auto it = m_moodCombos.cbegin(); it != m_moodCombos.cend(); ++it) {
            petMoods[moodKey(it.key())] = it.value()->currentText();
        }
        changes[QStringLiteral("pet_moods")] = petMoods;

        emit settingsChanged(changes);
        accept();
    });

    connect(&m_cancelBtn, &QPushButton::clicked, this, &QDialog::reject);
}

// ============================================================================
// 设置器
// ============================================================================
void SettingsDialog::setApiKey(const QString &key) { m_apiKeyEdit.setText(key); }
void SettingsDialog::setPetName(const QString &name) { m_petNameEdit.setText(name); }
void SettingsDialog::setIntervalRange(int min, int max)
{
    m_intervalMin.setValue(min);
    m_intervalMax.setValue(max);
}
void SettingsDialog::setProvider(const QString &provider)
{
    int idx = m_providerCombo.findData(provider);
    if (idx >= 0) m_providerCombo.setCurrentIndex(idx);
}
void SettingsDialog::setApiBase(const QString &base) { m_apiBaseEdit.setText(base); }

// ---------------------------------------------------------------------------
// setAnimations —— 更新动画列表并刷新所有情绪下拉框
// ---------------------------------------------------------------------------
void SettingsDialog::setAnimations(const QStringList &names)
{
    m_animations = names;
    m_animCountLabel.setText(QString::number(names.size()));
    m_animListLabel.setText(names.join(QStringLiteral(", ")));

    // 重新填充所有情绪下拉框
    for (auto &combo : m_moodCombos) {
        QString current = combo->currentText();
        combo->blockSignals(true);
        combo->clear();
        combo->addItems(names);
        if (names.contains(current))
            combo->setCurrentText(current);
        combo->blockSignals(false);
    }
}

void SettingsDialog::setSpinePath(const QString &path)
{
    m_spinePath = path;
    m_spinePathEdit.setText(path);
    scanCharacters();
}

void SettingsDialog::setSpineCharacter(const QString &character)
{
    m_spineCharacter = character;
    int idx = m_spineCharCombo.findText(character);
    if (idx >= 0) m_spineCharCombo.setCurrentIndex(idx);
}

// ---------------------------------------------------------------------------
// scanCharacters —— 扫描 Spine 路径下可用的角色三元组
// ---------------------------------------------------------------------------
void SettingsDialog::scanCharacters()
{
    QString path = m_spinePathEdit.text();
    if (path.isEmpty()) return;

    QDir dir(path);
    if (!dir.exists()) return;

    QString current = m_spineCharCombo.currentText();
    m_spineCharCombo.blockSignals(true);
    m_spineCharCombo.clear();

    // 查找唯一的 .atlas/.json/.png 三元组基名
    QSet<QString> seen;
    const auto entries = dir.entryInfoList(QDir::Files);
    for (const auto &fi : entries) {
        QString base = fi.completeBaseName();
        if (seen.contains(base)) continue;
        // 检查三个文件是否都存在
        QString atlasPath = path + QLatin1Char('/') + base + QStringLiteral(".atlas");
        QString jsonPath  = path + QLatin1Char('/') + base + QStringLiteral(".json");
        QString pngPath   = path + QLatin1Char('/') + base + QStringLiteral(".png");
        if (QFile::exists(atlasPath) && QFile::exists(jsonPath) && QFile::exists(pngPath)) {
            seen.insert(base);
            m_spineCharCombo.addItem(base);
        }
    }

    m_spineCharCombo.blockSignals(false);
    if (!current.isEmpty()) {
        int idx = m_spineCharCombo.findText(current);
        if (idx >= 0) m_spineCharCombo.setCurrentIndex(idx);
    }

    if (m_spineCharCombo.count() > 0)
        m_spineCharacter = m_spineCharCombo.currentText();
}

// ---------------------------------------------------------------------------
// setMoodAnimations —— 从 QMap 恢复情绪动画映射
// ---------------------------------------------------------------------------
void SettingsDialog::setMoodAnimations(const QMap<SpineRenderer::PetState, QString> &moodMap)
{
    for (auto it = moodMap.cbegin(); it != moodMap.cend(); ++it) {
        auto *combo = m_moodCombos.value(it.key());
        if (combo && m_animations.contains(it.value())) {
            combo->setCurrentText(it.value());
        }
    }
}
