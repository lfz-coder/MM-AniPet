/**
 * @file    SettingsDialog.h
 * @brief   设置对话框 —— 宠物配置、AI 提供商、Spine 模型、情绪动画映射
 * @details
 * 提供完整的设置界面，包括：
 * - 宠物名称、API Key、AI 提供商与接口地址
 * - 广播间隔范围
 * - Spine 角色扫描与选择
 * - 情绪到动画的映射配置
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QComboBox>
#include <QWidget>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QMap>
#include <QPushButton>
#include <QSpinBox>
#include <QStringList>
#include "pet/SpineRenderer.h"

/**
 * @class SettingsDialog
 * @brief 宠物设置对话框
 *
 * 提供基本设置、Spine 模型选择、情绪动画映射的完整配置界面，
 * 修改后通过 settingsChanged 信号通知 MainWindow 和后端。
 */
class SettingsDialog : public QWidget
{
    Q_OBJECT

public:
    explicit SettingsDialog(QWidget *parent = nullptr);

    // —— 设置器 —————————————————————————————————————————————
    void setApiKey(const QString &key);
    void setPetName(const QString &name);
    void setIntervalRange(int min, int max);
    void setProvider(const QString &provider);
    void setApiBase(const QString &base);
    void setAnimations(const QStringList &names);
    void setSpinePath(const QString &path);
    void setSpineCharacter(const QString &character);
    QString spineCharacter() const { return m_spineCharacter; }
    void setMoodAnimations(const QMap<SpineRenderer::PetState, QString> &moodMap);

signals:
    /// 设置发生变更，携带全量或增量 JSON
    void settingsChanged(const QJsonObject &changes);
    /// 用户通过文件选择器选中了 Spine 角色文件（atlas, json, png）
    void spineFileSelected(const QString &atlas, const QString &json,
                          const QString &png);

private:
    /// 将情绪枚举转为 JSON key（如 Idle → "idle"）
    static QString moodKey(SpineRenderer::PetState mood);
    /// 将情绪枚举转为中文显示标签（如 Idle → "待机"）
    static QString moodLabel(SpineRenderer::PetState mood);

    // —— 基本设置 ——————————————————————————————————————————
    QLineEdit m_apiKeyEdit;         ///< API Key 输入（密码模式）
    QLineEdit m_petNameEdit;        ///< 宠物名称输入
    QSpinBox m_intervalMin;         ///< 广播最小间隔（秒）
    QSpinBox m_intervalMax;         ///< 广播最大间隔（秒）
    QComboBox m_providerCombo;      ///< AI 提供商下拉框
    QLineEdit m_apiBaseEdit;        ///< API 基础地址输入

    /// 扫描 Spine 路径下可用角色（.atlas/.json/.png 三元组）
    void scanCharacters();

    // —— Spine 设置 ————————————————————————————————————————
    QLineEdit m_spinePathEdit;      ///< Spine 资源路径输入
    QComboBox m_spineCharCombo;     ///< 角色下拉框
    QLabel m_animCountLabel;        ///< 动画数量显示
    QLabel m_animListLabel;         ///< 动画列表显示

    // —— 情绪动画映射 ——————————————————————————————————————
    QMap<SpineRenderer::PetState, QComboBox *> m_moodCombos;

    // ── MCP 服务器配置 ────────────────────────────────────
    QLineEdit m_mcpConfigPathEdit;      ///< mcp_servers.json 路径
    QPushButton m_mcpEditBtn;            ///< 编辑 MCP 配置按钮
    QPushButton m_mcpReloadBtn;          ///< 重载 MCP 工具按钮
    QLabel m_mcpStatusLabel;             ///< MCP 状态显示

    QPushButton m_saveBtn;          ///< 保存按钮
    QPushButton m_cancelBtn;        ///< 取消按钮
    QStringList m_animations;       ///< 当前可用动画列表
    QString m_spinePath;            ///< 当前 Spine 路径
    QString m_spineCharacter;       ///< 当前角色名

public:
    /// 设置 MCP 连接状态显示
    void setMCPStatus(const QString &status, bool ok);

signals:
    /// MCP 配置变更触发重载
    void mcpReloadRequested();
};
