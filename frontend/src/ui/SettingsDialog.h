/**
 * @file    SettingsDialog.h
 * @brief   设置对话框 —— 宠物配置、AI 提供商、Spine 模型、情绪动画映射、MCP 服务器
 * @details
 * 提供 AniPet 的完整系统设置界面，涵盖 6 大配置模块。
 * 由 ControlPanel 的 QStackedWidget 托管。
 *
 * 【配置模块】
 *
 * 【1. 基本设置】
 *   - 宠物名称：显示在气泡和聊天消息中的宠物名字
 *   - API Key：AI 服务的认证密钥（密码模式输入，不显示明文）
 *   - AI 提供商：下拉选择（OpenAI、Anthropic、本地 Ollama 等）
 *   - API 基础地址：自定义 API 代理地址（如 "https://api.openai.com"）
 *   - 广播间隔：宠物主动发起聊天的间隔范围（最小值/最大值，单位秒）
 *
 * 【2. Spine 模型设置】
 *   - Spine 路径：角色资源文件所在目录
 *   - 角色选择：扫描路径下可用的角色（.atlas/.json/.png 三元组）
 *   - 动画显示：当前选中角色的动画数量和名称列表
 *   - 用户可切换角色、手动选择角色文件
 *
 * 【3. 情绪动画映射】
 *   - 10 种情绪状态（PetState 枚举）各对应一个动画名称
 *   - 每个情绪一个下拉框（ComboBox），列表项为当前角色的可用动画
 *   - 修改后通过 settingsChanged 信号通知 MainWindow 更新映射
 *
 * 【4. MCP 服务器配置】
 *   - MCP 配置路径：mcp_servers.json 文件的位置
 *   - 编辑按钮：用系统默认编辑器打开 JSON 文件
 *   - 重载按钮：触发后端 MCP 工具热重载
 *   - 状态显示：显示 MCP 工具加载状态和数量
 *
 * 【信号机制】
 *   - settingsChanged(QJsonObject) → 携带全量或增量变更
 *   - spineFileSelected(atlas, json, png) → 用户通过文件选择器选中新角色
 *   - mcpReloadRequested() → 触发后端 MCP 重载
 *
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
 * @brief 宠物系统设置对话框（基本设置 + Spine 模型 + 情绪映射 + MCP 配置）
 *
 * 提供 6 大配置模块的完整编辑界面，修改通过信号
 * 通知 MainWindow 和后端同步。
 */
class SettingsDialog : public QWidget
{
    Q_OBJECT

public:
    /**
     * @brief 构造设置对话框
     * @param parent 父控件指针，通常为 ControlPanel 的 QStackedWidget，可为 nullptr
     *
     * 初始化工作：
     * - 创建基本设置区：宠物名、API Key、提供商、地址、广播间隔
     * - 创建 Spine 设置区：路径输入、角色下拉、动画列表
     * - 创建情绪映射区：10 行（情绪中文名 → 动画名称下拉框）
     * - 创建 MCP 配置区：路径、编辑/重载按钮、状态标签
     * - 创建底部按钮栏：保存 + 取消
     * - 对所有输入控件连接 changed 信号 → 自动收集并发射 settingsChanged
     */
    explicit SettingsDialog(QWidget *parent = nullptr);

    // —— 设置器（外部调用以加载当前配置）—————————————————

    /**
     * @brief 设置 API Key 输入框的值
     * @param key API Key 字符串（以密码掩码显示，输入框内为 ●●●●●●●●）
     */
    void setApiKey(const QString &key);

    /**
     * @brief 设置宠物名称输入框的值
     * @param name 宠物名称字符串
     */
    void setPetName(const QString &name);

    /**
     * @brief 设置广播间隔范围
     * @param min 最小间隔（秒），控制 m_intervalMin SpinBox
     * @param max 最大间隔（秒），控制 m_intervalMax SpinBox
     *
     * 广播间隔决定宠物主动发起聊天的频率。
     * 实际触发时间在 [min, max] 范围内随机选择，
     * 避免固定的机械感。
     */
    void setIntervalRange(int min, int max);

    /**
     * @brief 设置 AI 提供商下拉框的选中项
     * @param provider 提供商标识字符串
     *        支持："openai"、"anthropic"、"ollama"、"custom"
     */
    void setProvider(const QString &provider);

    /**
     * @brief 设置 API 基础地址输入框的值
     * @param base 基础 URL（如 "https://api.openai.com"）
     */
    void setApiBase(const QString &base);

    /**
     * @brief 设置可用动画列表（用于更新所有动画下拉框）
     * @param names 动画名称字符串列表
     *
     * 调用时机：loadSpineFromConfig() 完成后，
     * 将 Spine 角色的所有可用动画填充到情绪映射下拉框。
     */
    void setAnimations(const QStringList &names);

    /**
     * @brief 设置 Spine 资源路径输入框的值
     * @param path Spine 角色资源根目录路径
     */
    void setSpinePath(const QString &path);

    /**
     * @brief 设置当前 Spine 角色名称
     * @param character 角色名（如 "cat_girl"）
     */
    void setSpineCharacter(const QString &character);

    /**
     * @brief 获取当前选中的 Spine 角色名称
     * @return 角色名
     */
    QString spineCharacter() const { return m_spineCharacter; }

    /**
     * @brief 设置情绪动画映射的当前值
     * @param moodMap 情绪状态到动画名称的映射
     *
     * 对每个 PetState 枚举值，在对应的 QComboBox 中选中 moodMap[state]。
     */
    void setMoodAnimations(const QMap<SpineRenderer::PetState, QString> &moodMap);

signals:
    /**
     * @brief 设置发生变更信号
     * @param changes 变更的 JSON 对象（全量或增量）
     *        格式示例：{"petName": "大橘", "apiBase": "https://..."}
     *
     * 接收者：MainWindow → 更新 DataCenter 配置 → 持久化到 config.json
     *
     * 发射时机：用户修改任一输入控件并失焦时，自动收集所有控件的当前值
     * 构建 JSON 对象并发射。
     */
    void settingsChanged(const QJsonObject &changes);

    /**
     * @brief 用户通过文件选择器选定了新的 Spine 角色文件
     * @param atlas Spine atlas 文件路径
     * @param json  Spine skeleton JSON 文件路径
     * @param png   Spine 纹理 PNG 文件路径
     *
     * 接收者：MainWindow → PetWidget::loadSpineCharacter(atlas, json, png)
     * → 热加载新角色，无需重启应用
     */
    void spineFileSelected(const QString &atlas, const QString &json,
                          const QString &png);

    /**
     * @brief MCP 工具重载请求信号
     *
     * 接收者：MainWindow → DataCenter::reloadMCPAsync()
     */
    void mcpReloadRequested();

private:
    /**
     * @brief 将情绪枚举值转为 JSON 键名（小写蛇形命名）
     * @param mood PetState 枚举值
     * @return JSON key 字符串
     *
     * 映射示例：
     *   Idle → "idle", Happy → "happy", Surprised → "surprised"
     */
    static QString moodKey(SpineRenderer::PetState mood);

    /**
     * @brief 将情绪枚举值转为中文显示标签
     * @param mood PetState 枚举值
     * @return 中文标签字符串
     *
     * 映射：
     *   Idle→"待机", Walk→"走路", Sleep→"睡觉", Happy→"开心",
     *   Sad→"伤心", Hungry→"饥饿", Bored→"无聊", Excited→"兴奋",
     *   Shy→"害羞", Surprised→"惊讶"
     */
    static QString moodLabel(SpineRenderer::PetState mood);

    /**
     * @brief 扫描 Spine 路径下可用的角色
     *
     * 扫描逻辑：
     * 1. 读取 m_spinePathEdit 中的路径
     * 2. 在路径下搜索所有 .atlas 文件
     * 3. 对每个 .atlas 文件，检查是否存在同名的 .json 和 .png 文件
     * 4. 若三文件齐全 → 视为一个可用角色 → 添加到 m_spineCharCombo
     *
     * 调用时机：
     * - 用户修改 Spine 路径后失焦
     * - setSpinePath() 被调用后
     */
    void scanCharacters();

    // —— 基本设置 ——————————————————————————————————————————
    QLineEdit m_apiKeyEdit;
    ///< API Key 输入框（EchoMode::Password，显示为 ●●●）
    ///< 用于 OpenAI/Anthropic 等 AI 服务的认证

    QLineEdit m_petNameEdit;
    ///< 宠物名称输入框
    ///< 修改后触发 settingsChanged，ChatWindow 和气泡同步更新宠物名

    QSpinBox m_intervalMin;
    ///< 广播最小间隔（秒），范围 10-3600
    ///< 与 m_intervalMax 共同决定宠物主动说话的频率

    QSpinBox m_intervalMax;
    ///< 广播最大间隔（秒），范围 10-3600
    ///< 必须 >= m_intervalMin，实际触发时间在 [min, max] 内随机

    QComboBox m_providerCombo;
    ///< AI 提供商下拉选择框
    ///< 选项：OpenAI / Anthropic / Ollama / Custom

    QLineEdit m_apiBaseEdit;
    ///< API 基础地址输入框
    ///< 用于自定义 API 代理或本地模型地址（如 "http://localhost:11434"）

    // —— Spine 设置 ————————————————————————————————————————
    QLineEdit m_spinePathEdit;
    ///< Spine 角色资源根目录路径输入框
    ///< 修改后触发 scanCharacters() 重新扫描可用角色

    QPushButton m_spineBrowseBtn;
    ///< Spine 路径的 "浏览" 按钮 → QFileDialog::getExistingDirectory

    QComboBox m_spineCharCombo;
    ///< 可用角色下拉选择框
    ///< 列表由 scanCharacters() 填充，选中项变更时加载对应角色

    QLabel m_animCountLabel;
    ///< 动画数量显示标签
    ///< 格式："共 N 个可用动画"

    QLabel m_animListLabel;
    ///< 动画名称列表显示标签
    ///< 格式："idle, walk, sleep, happy, sad, ..."
    ///< 在 setAnimations() 调用后更新

    // —— 情绪动画映射 ——————————————————————————————————————
    QMap<SpineRenderer::PetState, QComboBox *> m_moodCombos;
    ///< 情绪状态到动画下拉框的映射
    ///< 每个 PetState 对应一个 QComboBox，列表项为可用动画名称
    ///< 修改后发射 settingsChanged，携带 moodAnimations JSON 对象

    // ── MCP 服务器配置 ────────────────────────────────────
    QLineEdit m_mcpConfigPathEdit;
    ///< MCP 配置文件路径输入框（mcp_servers.json）

    QPushButton m_mcpBrowseBtn;
    ///< MCP 配置文件的 "浏览" 按钮 → QFileDialog::getOpenFileName

    QPushButton m_mcpEditBtn;
    ///< "编辑"按钮 → 用系统默认文本编辑器打开 mcp_servers.json

    QPushButton m_mcpReloadBtn;
    ///< "重载"按钮 → emit mcpReloadRequested() → 后端热重载 MCP 工具

    QLabel m_mcpStatusLabel;
    ///< MCP 状态显示标签
    ///< 格式："✅ 已加载 5 个工具" 或 "❌ 加载失败"
    ///< 由 setMCPStatus() 更新

    QPushButton m_saveBtn;
    ///< "保存"按钮 → 收集所有设置 → emit settingsChanged(fullConfig)
    ///< 保存后自动关闭设置面板

    QPushButton m_cancelBtn;
    ///< "取消"按钮 → 恢复为修改前的值 → 关闭设置面板

    QStringList m_animations;
    ///< 当前角色可用动画名称列表
    ///< 由 setAnimations() 设置，用于填充所有情绪映射下拉框

    QString m_spinePath;
    ///< 当前 Spine 资源路径缓存

    QString m_spineCharacter;
    ///< 当前选中的 Spine 角色名称缓存

public:
    /**
     * @brief 设置 MCP 连接状态显示
     * @param status 状态文本（如 "已加载 5 个工具"）
     * @param ok true = 成功（绿色显示），false = 失败（红色显示）
     *
     * 调用时机：
     * - DataCenter::mcpReloadComplete 信号 → setMCPStatus(msg, success)
     * - 启动时加载 MCP 配置完成后
     */
    void setMCPStatus(const QString &status, bool ok);
};
