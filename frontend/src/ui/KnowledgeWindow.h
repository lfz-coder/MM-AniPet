/**
 * @file    KnowledgeWindow.h
 * @brief   知识库管理窗口 —— 文档上传、URL 导入、检索查询
 * @details
 * 提供 RAG 知识库的完整管理界面：
 * - 已导入文档列表（带元数据展示）
 * - 文件上传（本地文件选择 → 调用 rag_ingest 流水线）
 * - URL 导入（输入 URL → 后端抓取并摄入）
 * - 知识库检索（输入查询 → 调用 rag_graph 检索并展示结果）
 * - 无边框可拖拽窗口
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
 * @brief 知识库管理窗口
 *
 * 提供文档上传、URL 导入、全文检索的知识库管理界面。
 * 后端 API（待连接）：
 *   - POST /api/knowledge/ingest  （文档摄入）
 *   - POST /api/knowledge/search   （知识库检索）
 *   - GET  /api/knowledge/documents（已导入文档列表）
 */
class KnowledgeWindow : public QWidget
{
    Q_OBJECT

public:
    explicit KnowledgeWindow(QWidget *parent = nullptr);

signals:
    /// 请求通过聊天发送命令（如 /import）
    void chatCommandRequested(const QString &command);

private slots:
    void uploadFiles();          ///< 选择文件并上传
    void importUrl();            ///< 导入 URL
    void searchKnowledge();      ///< 执行知识库检索
    void refreshDocumentList();  ///< 刷新文档列表

private:
    /// 添加上传文件到待处理列表
    void addPendingFile(const QString &path);
    /// 在结果区显示检索结果
    void showSearchResults(const QString &results);
    /// 在结果区显示状态信息
    void showStatus(const QString &msg, const QString &color = "#aaa");

    // —— UI 组件 ————————————————————————————————————————————
    QWidget m_titleBar;             ///< 标题栏
    QLabel m_titleLabel;            ///< 标题文字
    QPushButton m_closeBtn;         ///< 关闭按钮

    QTabWidget m_tabWidget;         ///< 标签页（文档列表 / 检索）

    // -- 文档列表页 --
    QWidget m_docPage;
    QListWidget m_docList;          ///< 已导入文档列表
    QPushButton m_uploadBtn;        ///< 上传文件按钮
    QLineEdit m_urlInput;           ///< URL 输入框
    QPushButton m_importUrlBtn;     ///< 导入 URL 按钮
    QPushButton m_refreshBtn;       ///< 刷新文档列表

    // -- 检索页 --
    QWidget m_searchPage;
    QLineEdit m_searchInput;        ///< 检索输入框
    QPushButton m_searchBtn;        ///< 检索按钮
    QTextEdit m_searchResults;      ///< 检索结果区域

    // —— 拖拽 ——————————————————————————————————————————————
    QPoint m_dragPos;               ///< 窗口拖拽起始位置

protected:
    void closeEvent(QCloseEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
    void mousePressEvent(QMouseEvent *event) override;
    void mouseMoveEvent(QMouseEvent *event) override;
};
