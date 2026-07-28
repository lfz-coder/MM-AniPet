/**
 * @file    KnowledgeWindow.h
 * @brief   知识库管理窗口 —— RAG 文档上传、URL 导入、全文检索
 * @details
 * 提供 RAG（Retrieval-Augmented Generation）知识库的完整管理界面。
 * 用户可以通过此窗口管理宠物 AI 的知识来源，让 AI 基于
 * 自定义文档回答问题。
 *
 * 【功能模块】
 *
 * 【1. 文档列表（文档管理页）】
 *   - 显示已导入文档的名称、大小、导入时间等元数据
 *   - QListWidget 列表形式，支持滚动查看
 *   - 刷新按钮：手动同步后端文档列表
 *
 * 【2. 文件上传】
 *   - 支持通过 QFileDialog 选择本地文件
 *   - 文件类型：.txt, .pdf, .md, .docx, .html 等常见文本格式
 *   - 上传流程：选择文件 → 添加到待处理列表 → 调用后端摄入 API
 *   - 后端 API：POST /api/knowledge/ingest { files: [...] }
 *
 * 【3. URL 导入】
 *   - 输入框输入 URL → 后端抓取网页内容并摄入知识库
 *   - 后端 API：POST /api/knowledge/ingest { urls: [...] }
 *   - 支持批量导入（以逗号或换行分隔多个 URL）
 *
 * 【4. 知识检索】
 *   - 输入查询文本 → 后端在知识库中做语义检索
 *   - 后端 API：POST /api/knowledge/search { query: "..." }
 *   - 结果展示：相关文档片段 + 相似度评分
 *
 * 【窗口行为】
 *   - 无边框可拖拽窗口
 *   - 由 ControlPanel 的 QStackedWidget 托管
 *   - closeEvent → hide()（不销毁）
 *   - Esc 键 → hide()
 *
 * 【后端 API（待完整对接）】
 *   POST /api/knowledge/ingest     —— 文档摄入（上传文件或 URL）
 *   POST /api/knowledge/search     —— 知识库语义检索
 *   GET  /api/knowledge/documents  —— 获取已导入文档列表
 *   DELETE /api/knowledge/documents/{id} —— 删除指定文档
 *
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QWidget>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QListWidget>
#include <QTabWidget>

/**
 * @class KnowledgeWindow
 * @brief 知识库管理窗口（文档上传 + URL 导入 + 语义检索）
 *
 * 提供 RAG 知识库的完整管理界面，包含文档管理、文件上传、
 * URL 导入和全文检索四个功能模块。
 */
class KnowledgeWindow : public QWidget
{
    Q_OBJECT

public:
    /**
     * @brief 构造知识库管理窗口
     * @param parent 父控件指针，通常为 ControlPanel 的 QStackedWidget，可为 nullptr
     *
     * 初始化工作：
     * - 创建标题栏（m_titleBar）：标题 + 关闭按钮
     * - 创建 QTabWidget（m_tabWidget），含两个标签页：
     *   1. "文档管理"页（m_docPage）：文档列表 + 上传/URL/刷新按钮
     *   2. "知识检索"页（m_searchPage）：检索输入框 + 结果展示区
     * - 设置无边框窗口标志
     * - 应用 Theme 命名空间的样式常量
     *
     * 构造时不连接后端 API，需要外部（MainWindow）将 DataCenter 的信号
     * 连接到本窗口的槽函数（showSearchResults、showStatus 等）。
     */
    explicit KnowledgeWindow(QWidget *parent = nullptr);

private slots:
    /**
     * @brief 选择本地文件并触发上传
     *
     * 流程：
     * 1. 弹出 QFileDialog::getOpenFileNames() 选择文件
     * 2. 文件过滤器：(*.txt *.pdf *.md *.docx *.html *.csv *.json)
     * 3. 对每个选中的文件调用 addPendingFile(path)
     * 4. 调用后端 API 触发文档摄入（通过 DataCenter）
     * 5. 显示上传进度状态
     */
    void uploadFiles();

    /**
     * @brief 导入 URL 指向的网页内容
     *
     * 流程：
     * 1. 读取 m_urlInput 中的 URL 文本
     * 2. 验证 URL 格式（必须以 http:// 或 https:// 开头）
     * 3. 调用后端 API 触发网页抓取 + 摄入
     * 4. 显示导入状态
     *
     * @note URL 导入是异步操作，网页抓取可能耗时较长，
     * 状态由 showStatus() 更新。
     */
    void importUrl();

    /**
     * @brief 执行知识库检索
     *
     * 流程：
     * 1. 读取 m_searchInput 中的查询文本
     * 2. 若查询为空则返回
     * 3. 调用后端 API：POST /api/knowledge/search
     * 4. 结果通过 showSearchResults() 显示
     */
    void searchKnowledge();

    /**
     * @brief 刷新文档列表（从后端重新拉取）
     *
     * 流程：
     * 1. 调用后端 API：GET /api/knowledge/documents
     * 2. 清空并重新填充 m_docList
     * 3. 显示刷新状态
     */
    void refreshDocumentList();

private:
    /**
     * @brief 将选中的文件路径添加到待处理列表
     * @param path 文件的完整路径
     *
     * 行为：
     * - 在 m_docList 顶部插入一条新条目
     * - 条目格式："📄 {文件名} — 等待上传..."
     * - 上传成功后更新为 "✅ {文件名} — {文件大小}"
     * - 上传失败后更新为 "❌ {文件名} — 上传失败"
     *
     * @note 此方法仅做 UI 更新，实际上传由 uploadFiles() 触发。
     */
    void addPendingFile(const QString &path);

    /**
     * @brief 在结果展示区显示检索结果
     * @param results 检索结果的 HTML 格式文本（由后端生成或前端拼装）
     *
     * 行为：
     * - 清空 m_searchResults 现有内容
     * - 设置 results 为新的 HTML 内容
     * - 自动滚动到顶部
     *
     * 结果格式示例：
     * @code
     *   <div style='margin:8px 0;'>
     *     <b>文档：user_manual.pdf</b> (相似度: 0.87)<br>
     *     <p>匹配片段：AniPet 是一款桌面宠物应用...</p>
     *   </div>
     * @endcode
     */
    void showSearchResults(const QString &results);

    /**
     * @brief 在结果区或状态栏显示状态信息
     * @param msg 状态消息文本
     * @param color CSS 颜色值（默认 "#aaa" = 灰色）
     *        常用值："#66BB6A"（绿色/成功）、"#EF5350"（红色/错误）、"#FFA726"（橙色/警告）
     *
     * 用途：
     * - showStatus("文档上传中...", "#FFA726") —— 上传进度
     * - showStatus("上传成功！", "#66BB6A") —— 成功反馈
     * - showStatus("网络错误，请稍后重试", "#EF5350") —— 错误提示
     */
    void showStatus(const QString &msg, const QString &color = "#aaa");

    // —— UI 组件 ————————————————————————————————————————————
    QWidget m_titleBar;
    ///< 标题栏容器，位于窗口顶部
    ///< 水平布局：m_titleLabel（标题） + 弹性空间 + m_closeBtn（关闭按钮）

    QLabel m_titleLabel;
    ///< 标题文字标签，显示 "📖 AniPet 知识库"
    ///< 字体使用 Theme::kFontH1

    QPushButton m_closeBtn;
    ///< 关闭按钮（× 图标），点击 → close() → closeEvent() → hide()

    QTabWidget m_tabWidget;
    ///< 标签页容器，包含两个页面：
    ///<   Tab 0: m_docPage（文档管理）
    ///<   Tab 1: m_searchPage（知识检索）

    // -- 文档列表页 --
    QWidget m_docPage;
    ///< "文档管理"标签页的容器控件

    QListWidget m_docList;
    ///< 已导入文档列表控件
    ///< 每条目显示文档名 + 元数据（大小、时间）
    ///< 由 refreshDocumentList() 填充

    QPushButton m_uploadBtn;
    ///< "上传文件"按钮
    ///< 点击 → uploadFiles() → QFileDialog → 选择文件

    QLineEdit m_urlInput;
    ///< URL 输入框
    ///< 占位文本："输入网页 URL，按 Enter 导入..."
    ///< Enter 键触发 importUrl()

    QPushButton m_importUrlBtn;
    ///< "导入 URL"按钮
    ///< 点击 → importUrl()

    QPushButton m_refreshBtn;
    ///< "刷新列表"按钮
    ///< 点击 → refreshDocumentList()

    // -- 检索页 --
    QWidget m_searchPage;
    ///< "知识检索"标签页的容器控件

    QLineEdit m_searchInput;
    ///< 检索查询输入框
    ///< 占位文本："输入检索内容，按 Enter 搜索..."
    ///< Enter 键触发 searchKnowledge()

    QPushButton m_searchBtn;
    ///< "搜索"按钮
    ///< 点击 → searchKnowledge()

    QTextEdit m_searchResults;
    ///< 检索结果展示区（只读 HTML 模式）
    ///< 显示匹配的文档片段和相关度评分

    // —— 拖拽 ——————————————————————————————————————————————
    QPoint m_dragPos;
    ///< 窗口拖拽的基准鼠标位置（全局屏幕坐标）
    ///< 在 mousePressEvent 中记录，在 mouseMoveEvent 中用于计算偏移

protected:
    /**
     * @brief 窗口关闭事件 —— 隐藏而非销毁
     * @param event 关闭事件对象
     */
    void closeEvent(QCloseEvent *event) override;

    /**
     * @brief 键盘事件 —— Esc 关闭窗口
     * @param event 键盘事件对象
     */
    void keyPressEvent(QKeyEvent *event) override;

    /**
     * @brief 鼠标按下 —— 记录拖拽起始位置
     * @param event 鼠标事件对象
     */
    void mousePressEvent(QMouseEvent *event) override;

    /**
     * @brief 鼠标移动 —— 执行无边框窗口拖拽
     * @param event 鼠标事件对象
     */
    void mouseMoveEvent(QMouseEvent *event) override;
};
