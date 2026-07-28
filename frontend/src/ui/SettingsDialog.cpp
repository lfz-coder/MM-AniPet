/**
 * @file    SettingsDialog.cpp — 设置对话框（Cream Latte 风格）
 */
#include "SettingsDialog.h"
#include "util/ThemeConstants.h"

#include <QCoreApplication>
#include <QDesktopServices>
#include <QDir>
#include <QFile>
#include <QFileDialog>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QScrollArea>
#include <QSet>
#include <QUrl>
#include <QVBoxLayout>

// ── 样式 — Cream Latte ─────────────────────────────────────────
static QString groupBoxStyle() {
    return QStringLiteral(
        "QGroupBox{font-size:%1px;font-weight:bold;color:%2;"
        "border:1px solid %3;border-radius:%4px;"
        "margin-top:10px;padding:14px 10px 10px 10px;}"
        "QGroupBox::title{subcontrol-origin:margin;left:14px;padding:0 8px;}"
    ).arg(QString::number(Theme::kFontH1), Theme::kAccent,
          Theme::kBorder, QString::number(Theme::kRadiusLg));
}

static QString saveBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:7px 20px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kAccentHover);
}

static QString cancelBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:%2;border:1px solid %3;"
        "border-radius:%4px;padding:7px 20px;font-size:%5px;}"
        "QPushButton:hover{background:%6;color:%7;}"
    ).arg(Theme::kBgPrimary, Theme::kTextSecondary, Theme::kBorder)
     .arg(QString::number(Theme::kRadiusPill),
          QString::number(Theme::kFontBody),
          Theme::kBgHover, Theme::kTextPrimary);
}

static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 10px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString comboStyle() {
    return QStringLiteral(
        "QComboBox{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 10px;font-size:%4px;color:%5;}"
        "QComboBox:hover{border-color:%6;}"
        "QComboBox::drop-down{border:none;width:24px;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString browseBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:%2;border:1px solid %3;"
        "border-radius:%4px;padding:6px 10px;font-size:%5px;}"
        "QPushButton:hover{background:%6;border-color:%7;}"
    ).arg(Theme::kBgCard, Theme::kAccent, Theme::kAccent)
     .arg(QString::number(Theme::kRadiusMd),
          QString::number(Theme::kFontCaption),
          Theme::kBgHover, Theme::kAccent);
}

static QString spinStyle() {
    return QStringLiteral(
        "QSpinBox{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:6px 8px;font-size:%4px;color:%5;}"
        "QSpinBox:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusMd))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

// ── 情绪映射 ——————————————————————————————————————————————————
QString SettingsDialog::moodKey(SpineRenderer::PetState mood) {
    switch (mood) {
    case SpineRenderer::Idle: return QStringLiteral("idle");
    case SpineRenderer::Walk: return QStringLiteral("walk");
    case SpineRenderer::Sleep: return QStringLiteral("sleep");
    case SpineRenderer::Happy: return QStringLiteral("happy");
    case SpineRenderer::Sad: return QStringLiteral("sad");
    case SpineRenderer::Hungry: return QStringLiteral("hungry");
    case SpineRenderer::Bored: return QStringLiteral("bored");
    case SpineRenderer::Excited: return QStringLiteral("excited");
    case SpineRenderer::Shy: return QStringLiteral("shy");
    case SpineRenderer::Surprised: return QStringLiteral("surprised");
    }
    return {};
}

QString SettingsDialog::moodLabel(SpineRenderer::PetState mood) {
    switch (mood) {
    case SpineRenderer::Idle: return QStringLiteral("待机");
    case SpineRenderer::Walk: return QStringLiteral("走路");
    case SpineRenderer::Sleep: return QStringLiteral("睡觉");
    case SpineRenderer::Happy: return QStringLiteral("开心");
    case SpineRenderer::Sad: return QStringLiteral("伤心");
    case SpineRenderer::Hungry: return QStringLiteral("饥饿");
    case SpineRenderer::Bored: return QStringLiteral("无聊");
    case SpineRenderer::Excited: return QStringLiteral("兴奋");
    case SpineRenderer::Shy: return QStringLiteral("害羞");
    case SpineRenderer::Surprised: return QStringLiteral("惊讶");
    }
    return {};
}

// ── 构造函数 ──────────────────────────────────────────────────
SettingsDialog::SettingsDialog(QWidget *parent)
    : QWidget(parent)
{
    setMinimumSize(380, 500);
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    setAttribute(Qt::WA_DeleteOnClose, false);

    // ── 基本设置
    m_petNameEdit.setPlaceholderText(QStringLiteral("小咪"));
    m_petNameEdit.setStyleSheet(inputStyle());
    m_apiKeyEdit.setEchoMode(QLineEdit::Password);
    m_apiKeyEdit.setPlaceholderText(QStringLiteral("sk-ant-..."));
    m_apiKeyEdit.setStyleSheet(inputStyle());
    m_providerCombo.addItem(QStringLiteral("Anthropic"), QStringLiteral("anthropic"));
    m_providerCombo.addItem(QStringLiteral("DeepSeek"), QStringLiteral("deepseek"));
    m_providerCombo.setStyleSheet(comboStyle());
    m_apiBaseEdit.setPlaceholderText(QStringLiteral("https://api.deepseek.com"));
    m_apiBaseEdit.setStyleSheet(inputStyle());
    m_intervalMin.setRange(30, 3600); m_intervalMin.setValue(300);
    m_intervalMin.setStyleSheet(spinStyle());
    m_intervalMax.setRange(30, 3600); m_intervalMax.setValue(900);
    m_intervalMax.setStyleSheet(spinStyle());

    auto *basicGroup = new QGroupBox(QStringLiteral("基本设置"));
    basicGroup->setStyleSheet(groupBoxStyle());
    auto *bf = new QFormLayout(basicGroup);
    bf->setSpacing(Theme::kSpacingSm);
    bf->addRow(QStringLiteral("宠物名称"), &m_petNameEdit);
    bf->addRow(QStringLiteral("API Key"), &m_apiKeyEdit);
    bf->addRow(QStringLiteral("AI 提供商"), &m_providerCombo);
    bf->addRow(QStringLiteral("API 地址"), &m_apiBaseEdit);
    bf->addRow(QStringLiteral("广播间隔(秒)"), &m_intervalMin);
    bf->addRow(QStringLiteral("最大间隔(秒)"), &m_intervalMax);

    // ── Spine 设置
    m_spinePathEdit.setPlaceholderText(
        QStringLiteral("输入 Spine 资源目录路径，如 D:/Spine/Resources"));
    m_spinePathEdit.setStyleSheet(inputStyle());
    m_spineCharCombo.setStyleSheet(comboStyle());
    m_animListLabel.setWordWrap(true);
    m_animListLabel.setStyleSheet(
        QStringLiteral("color:%1;font-size:%2px;")
        .arg(Theme::kTextMuted, QString::number(Theme::kFontCaption)));

    auto *spineGroup = new QGroupBox(QStringLiteral("Spine 模型"));
    spineGroup->setStyleSheet(groupBoxStyle());
    auto *sf = new QFormLayout(spineGroup);
    sf->setSpacing(Theme::kSpacingSm);
    // Spine 路径行：[路径输入框 + 浏览按钮]
    auto *spinePathRow = new QHBoxLayout;
    spinePathRow->setSpacing(4);
    spinePathRow->addWidget(&m_spinePathEdit, 1);
    m_spineBrowseBtn.setText(QStringLiteral("浏览…"));
    m_spineBrowseBtn.setStyleSheet(browseBtnStyle());
    m_spineBrowseBtn.setCursor(Qt::PointingHandCursor);
    spinePathRow->addWidget(&m_spineBrowseBtn);
    sf->addRow(QStringLiteral("Spine 路径"), spinePathRow);
    sf->addRow(QStringLiteral("角色素材"), &m_spineCharCombo);
    sf->addRow(QStringLiteral("动画数量"), &m_animCountLabel);
    sf->addRow(QStringLiteral("动画列表"), &m_animListLabel);

    // Spine 路径输入完毕 → 扫描角色
    connect(&m_spinePathEdit, &QLineEdit::editingFinished,
            this, &SettingsDialog::scanCharacters);

    // Spine 浏览按钮 → 打开目录选择对话框
    connect(&m_spineBrowseBtn, &QPushButton::clicked, this, [this]() {
        QString dir = QFileDialog::getExistingDirectory(
            this, QStringLiteral("选择 Spine 资源目录"),
            m_spinePathEdit.text(),
            QFileDialog::ShowDirsOnly | QFileDialog::DontResolveSymlinks);
        if (!dir.isEmpty()) {
            m_spinePathEdit.setText(dir);
            scanCharacters();
        }
    });
    connect(&m_spineCharCombo, QOverload<int>::of(&QComboBox::currentIndexChanged),
            this, [this](int idx) {
        if (idx < 0) return;
        QString base = m_spineCharCombo.currentText();
        QString dir = m_spinePathEdit.text();
        if (base.isEmpty() || dir.isEmpty()) return;
        QString a = dir + QStringLiteral("/") + base + QStringLiteral(".atlas");
        QString j = dir + QStringLiteral("/") + base + QStringLiteral(".json");
        QString p = dir + QStringLiteral("/") + base + QStringLiteral(".png");
        if (QFile::exists(a) && QFile::exists(j) && QFile::exists(p))
            emit spineFileSelected(a, j, p);
    });

    // ── 情绪动画
    auto *moodGroup = new QGroupBox(QStringLiteral("情绪动画映射"));
    moodGroup->setStyleSheet(groupBoxStyle());
    auto *mf = new QFormLayout(moodGroup);
    mf->setSpacing(Theme::kSpacingSm - 2);
    static const SpineRenderer::PetState moods[] = {
        SpineRenderer::Idle, SpineRenderer::Walk, SpineRenderer::Sleep,
        SpineRenderer::Happy, SpineRenderer::Sad,
        SpineRenderer::Hungry, SpineRenderer::Bored,
        SpineRenderer::Excited, SpineRenderer::Shy, SpineRenderer::Surprised,
    };
    for (auto mood : moods) {
        auto *combo = new QComboBox;
        combo->setStyleSheet(comboStyle());
        combo->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        m_moodCombos[mood] = combo;
        mf->addRow(moodLabel(mood), combo);
    }

    // ── MCP 服务器配置
    m_mcpConfigPathEdit.setPlaceholderText(
        QStringLiteral("agent/mcp_servers.json（默认 agent/ 目录下）"));
    m_mcpConfigPathEdit.setStyleSheet(inputStyle());
    m_mcpEditBtn.setText(QStringLiteral("编辑 JSON"));
    m_mcpEditBtn.setStyleSheet(cancelBtnStyle());
    m_mcpEditBtn.setCursor(Qt::PointingHandCursor);
    m_mcpReloadBtn.setText(QStringLiteral("重载 MCP 工具"));
    m_mcpReloadBtn.setStyleSheet(saveBtnStyle());
    m_mcpReloadBtn.setCursor(Qt::PointingHandCursor);
    m_mcpStatusLabel.setText(QStringLiteral("未连接"));
    m_mcpStatusLabel.setStyleSheet(
        QStringLiteral("color:%1;font-size:%2px;")
        .arg(Theme::kTextMuted, QString::number(Theme::kFontCaption)));

    auto *mcpGroup = new QGroupBox(QStringLiteral("MCP 服务器"));
    mcpGroup->setStyleSheet(groupBoxStyle());
    auto *mcpLayout = new QFormLayout(mcpGroup);
    mcpLayout->setSpacing(Theme::kSpacingSm);
    // MCP 配置文件路径行：[路径输入框 + 浏览按钮]
    auto *mcpPathRow = new QHBoxLayout;
    mcpPathRow->setSpacing(4);
    mcpPathRow->addWidget(&m_mcpConfigPathEdit, 1);
    m_mcpBrowseBtn.setText(QStringLiteral("浏览…"));
    m_mcpBrowseBtn.setStyleSheet(browseBtnStyle());
    m_mcpBrowseBtn.setCursor(Qt::PointingHandCursor);
    mcpPathRow->addWidget(&m_mcpBrowseBtn);
    mcpLayout->addRow(QStringLiteral("配置文件"), mcpPathRow);

    // MCP 浏览按钮 → 打开 JSON 文件选择对话框
    connect(&m_mcpBrowseBtn, &QPushButton::clicked, this, [this]() {
        QString file = QFileDialog::getOpenFileName(
            this, QStringLiteral("选择 MCP 配置文件"),
            m_mcpConfigPathEdit.text(),
            QStringLiteral("JSON 文件 (*.json);;所有文件 (*)"));
        if (!file.isEmpty())
            m_mcpConfigPathEdit.setText(file);
    });
    mcpLayout->addRow(QStringLiteral("状态"), &m_mcpStatusLabel);

    auto *mcpBtnRow = new QHBoxLayout();
    mcpBtnRow->addWidget(&m_mcpEditBtn);
    mcpBtnRow->addWidget(&m_mcpReloadBtn);
    mcpLayout->addRow(mcpBtnRow);

    // 编辑按钮 → 用外部编辑器打开 mcp_servers.json
    connect(&m_mcpEditBtn, &QPushButton::clicked, this, [this]() {
        QString path = m_mcpConfigPathEdit.text();
        if (path.isEmpty()) {
            path = QDir::cleanPath(QCoreApplication::applicationDirPath()
                    + QStringLiteral("/../../agent/mcp_servers.json"));
        }
        QDesktopServices::openUrl(QUrl::fromLocalFile(path));
    });

    // 重载按钮 → 通知 MainWindow 触发后端重载
    connect(&m_mcpReloadBtn, &QPushButton::clicked, this, [this]() {
        emit mcpReloadRequested();
    });

    // ── 按钮
    m_saveBtn.setText(QStringLiteral("保存"));
    m_saveBtn.setStyleSheet(saveBtnStyle());
    m_saveBtn.setCursor(Qt::PointingHandCursor);
    m_cancelBtn.setText(QStringLiteral("取消"));
    m_cancelBtn.setStyleSheet(cancelBtnStyle());
    m_cancelBtn.setCursor(Qt::PointingHandCursor);
    auto *btnRow = new QHBoxLayout;
    btnRow->addStretch();
    btnRow->addWidget(&m_saveBtn);
    btnRow->addWidget(&m_cancelBtn);

    // ── 滚动区域
    auto *scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    scroll->setStyleSheet(
        QStringLiteral(
            "QScrollArea{border:none;background:%1;}"
            "QScrollBar:vertical{width:5px;background:transparent;"
            "border:none;margin:3px 0;}"
            "QScrollBar::handle:vertical{background:%2;border-radius:3px;"
            "min-height:20px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical"
            "{height:0;}"
        ).arg(Theme::kBgPrimary, Theme::kTextMuted));
    auto *sw = new QWidget;
    sw->setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    auto *root = new QVBoxLayout(sw);
    root->setSpacing(Theme::kSpacingXs);
    root->addWidget(basicGroup);
    root->addWidget(spineGroup);
    root->addWidget(moodGroup);
    root->addWidget(mcpGroup);
    root->addLayout(btnRow);
    root->addStretch();
    scroll->setWidget(sw);

    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(Theme::kSpacingMd, Theme::kSpacingMd,
                              Theme::kSpacingMd, Theme::kSpacingMd);
    outer->addWidget(scroll);

    // ── 保存/取消
    connect(&m_saveBtn, &QPushButton::clicked, this, [this]() {
        QJsonObject ch;
        QJsonObject pet; pet[QStringLiteral("name")] = m_petNameEdit.text();
        ch[QStringLiteral("pet")] = pet;
        if (!m_apiKeyEdit.text().isEmpty()) {
            QJsonObject auth; auth[QStringLiteral("api_key")] = m_apiKeyEdit.text();
            ch[QStringLiteral("auth")] = auth;
        }
        QJsonObject bc;
        bc[QStringLiteral("interval_min")] = m_intervalMin.value();
        bc[QStringLiteral("interval_max")] = m_intervalMax.value();
        ch[QStringLiteral("broadcast")] = bc;
        QJsonObject ai;
        ai[QStringLiteral("provider")] = m_providerCombo.currentData().toString();
        ai[QStringLiteral("api_base")] = m_apiBaseEdit.text();
        ch[QStringLiteral("ai")] = ai;
        QJsonObject sp;
        sp[QStringLiteral("path")] = m_spinePathEdit.text();
        sp[QStringLiteral("character")] = m_spineCharCombo.currentText();
        ch[QStringLiteral("spine")] = sp;
        QJsonObject pm;
        for (auto it = m_moodCombos.cbegin(); it != m_moodCombos.cend(); ++it)
            pm[moodKey(it.key())] = it.value()->currentText();
        ch[QStringLiteral("pet_moods")] = pm;
        QJsonObject mcp;
        mcp[QStringLiteral("config_path")] = m_mcpConfigPathEdit.text();
        ch[QStringLiteral("mcp")] = mcp;
        emit settingsChanged(ch);
    });
    connect(&m_cancelBtn, &QPushButton::clicked, this, [this]() {});
}

// ── 设置器 ─────────────────────────────────────────────────────
void SettingsDialog::setApiKey(const QString &k) { m_apiKeyEdit.setText(k); }
void SettingsDialog::setPetName(const QString &n) { m_petNameEdit.setText(n); }
void SettingsDialog::setIntervalRange(int a, int b)
{ m_intervalMin.setValue(a); m_intervalMax.setValue(b); }
void SettingsDialog::setProvider(const QString &p) {
    int i = m_providerCombo.findData(p);
    if (i >= 0) m_providerCombo.setCurrentIndex(i);
}
void SettingsDialog::setApiBase(const QString &b) { m_apiBaseEdit.setText(b); }

void SettingsDialog::setMCPStatus(const QString &status, bool ok)
{
    m_mcpStatusLabel.setText(QStringLiteral("状态: ") + status);
    m_mcpStatusLabel.setStyleSheet(
        QStringLiteral("color:%1;font-size:%2px;")
        .arg(ok ? Theme::kAccent : Theme::kTextMuted,
             QString::number(Theme::kFontCaption)));
}

void SettingsDialog::setAnimations(const QStringList &names)
{
    m_animations = names;
    m_animCountLabel.setText(QString::number(names.size()));
    m_animListLabel.setText(names.join(QStringLiteral(", ")));
    for (auto &combo : m_moodCombos) {
        QString cur = combo->currentText();
        combo->blockSignals(true);
        combo->clear();
        combo->addItems(names);
        if (names.contains(cur)) combo->setCurrentText(cur);
        combo->blockSignals(false);
    }
}

void SettingsDialog::setSpinePath(const QString &p)
{ m_spinePath = p; m_spinePathEdit.setText(p); scanCharacters(); }
void SettingsDialog::setSpineCharacter(const QString &c) {
    m_spineCharacter = c;
    int i = m_spineCharCombo.findText(c);
    if (i >= 0) m_spineCharCombo.setCurrentIndex(i);
}

void SettingsDialog::scanCharacters()
{
    QString path = m_spinePathEdit.text();
    if (path.isEmpty()) return;
    QDir dir(path);
    if (!dir.exists()) return;
    QString cur = m_spineCharCombo.currentText();
    m_spineCharCombo.blockSignals(true);
    m_spineCharCombo.clear();
    QSet<QString> seen;
    for (const auto &fi : dir.entryInfoList(QDir::Files)) {
        QString base = fi.completeBaseName();
        if (seen.contains(base)) continue;
        if (QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".atlas"))
            && QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".json"))
            && QFile::exists(path + QStringLiteral("/") + base + QStringLiteral(".png"))) {
            seen.insert(base);
            m_spineCharCombo.addItem(base);
        }
    }
    m_spineCharCombo.blockSignals(false);
    if (!cur.isEmpty()) {
        int i = m_spineCharCombo.findText(cur);
        if (i >= 0) m_spineCharCombo.setCurrentIndex(i);
    }
    if (m_spineCharCombo.count() > 0) {
        m_spineCharacter = m_spineCharCombo.currentText();
        // FIX: Emit signal to trigger character load and update animation list
        int idx = m_spineCharCombo.currentIndex();
        if (idx >= 0) {
            emit m_spineCharCombo.currentIndexChanged(idx);
        }
    }
}

void SettingsDialog::setMoodAnimations(const QMap<SpineRenderer::PetState, QString> &mm)
{
    for (auto it = mm.cbegin(); it != mm.cend(); ++it)
        if (auto *c = m_moodCombos.value(it.key()))
            if (m_animations.contains(it.value())) c->setCurrentText(it.value());
}
