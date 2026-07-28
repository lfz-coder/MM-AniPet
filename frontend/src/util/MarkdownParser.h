/**
 * @file    MarkdownParser.h
 * @brief   轻量级 Markdown → HTML 转换器（header-only，纯静态方法）
 * @details
 * 将 AI 返回的 Markdown 格式文本转换为聊天窗口可显示的
 * 内联样式 HTML，用于 ChatWindow 的 QTextEdit 富文本渲染。
 *
 * 【支持的 Markdown 语法】
 * ———————————————————————————————————————————————————
 *   语法              | 示例                          | HTML 输出
 * ———————————————————————————————————————————————————
 *   标题 (H1-H3)      | # Title                       | <h1 style='...'>Title</h1>
 *   代码块            | ```lang\ncode\n```            | <pre style='...'>code</pre>
 *   行内代码          | `code`                        | <code style='...'>code</code>
 *   粗体              | **text**                      | <b>text</b>
 *   斜体              | *text*                        | <i>text</i>
 *   链接              | [text](url)                   | <a href='url'>text</a>
 *   无序列表          | - item / * item               | <ul><li>item</li></ul>
 *   有序列表          | 1. item                      | <ol><li>item</li></ol>
 *   硬换行            | 行末两个空格                   | <br>
 * ———————————————————————————————————————————————————
 *
 * 【处理顺序（toHtml 内部）】
 * 1. 按 \n 拆分为行
 * 2. 逐行解析：
 *    a. 代码块切换（``` → 进入/退出代码块）
 *    b. 代码块内：原样保留，最后包在 <pre> 中
 *    c. 标题识别（# ## ###）
 *    d. 无序列表（- item / * item）
 *    e. 有序列表（1. item / 2. item）
 *    f. 普通段落 → <p> + processInlines()
 * 3. processInlines() 处理行内元素（代码 → 粗体 → 斜体 → 链接）
 * 4. 关闭所有未闭合的容器（代码块、列表）
 *
 * 【inline 函数说明】
 * 本文件中的 escapeHtml()、processInlines()、codeBlockStyle()、
 * inlineCodeStyle() 和 toHtml() 均声明为 inline 并在头部实现，
 * 属于 header-only 设计。优点：链接时无需单独编译 .cpp 文件，
 * 缺点：多个翻译单元包含时可能增加编译时间（当前仅 ChatWindow.cpp 使用）。
 *
 * 【安全性】
 * - escapeHtml() 使用 Qt 内置的 toHtmlEscaped() 防止 XSS
 * - 所有用户输入的 Markdown 文本先 HTML 转义再渲染
 *
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QString>
#include <QStringList>
#include <QRegularExpression>

/**
 * @class MarkdownParser
 * @brief 静态 Markdown → HTML 转换工具类
 *
 * 纯静态方法工具类，无需实例化。
 * 提供 toHtml() 作为唯一公开接口，
 * 将 Markdown 文本转为内联样式的 HTML 片段。
 *
 * 使用方式：
 * @code
 *   QString html = MarkdownParser::toHtml(markdownText);
 *   chatLog->insertHtml(html);
 * @endcode
 */
class MarkdownParser
{
public:
    /**
     * @brief 将 Markdown 文本转换为内联样式 HTML
     * @param markdown 输入的 Markdown 格式字符串
     *        支持：标题（# ## ###）、代码块（```）、行内代码（`）、
     *        粗体（**）、斜体（*）、链接、有序/无序列表、硬换行
     * @return 内联样式 HTML 字符串，可直接插入 QTextEdit
     *         空输入 → 返回空 QString
     *
     * 实现要点：
     * - 逐行解析（基于 \n 拆分），维护 State 结构体跟踪上下文
     * - 代码块（```）在解析过程中不进行 HTML 转义，只在闭合时包 <pre>
     * - 标题和列表自动关闭前一个列表容器
     * - 硬换行检测：行末两个空格 → 追加 <br>
     * - 所有 HTML 标签使用内联样式（style='...'），不依赖外部 CSS
     *
     * 性能特征：
     * - 输入文本 < 100KB 时延迟可忽略（< 1ms）
     * - 预分配 HTML 缓冲区为输入大小的 2 倍（reserve）
     * - static QRegularExpression 避免重复编译正则
     */
    static QString toHtml(const QString &markdown);

private:
    /**
     * @struct State
     * @brief 解析器内部状态（跟踪代码块和列表的打开/关闭）
     *
     * Markdown 是上下文相关的语法（代码块和列表跨越多行），
     * 需要状态机跟踪。此结构体在 toHtml() 中作为栈上变量使用。
     */
    struct State {
        bool inCodeBlock = false;
        ///< 是否处于代码块内部（``` 打开后、闭合前）
        ///< 在代码块内不做 Markdown 解析，原样保留文本

        bool inUL = false;
        ///< 是否处于无序列表内部（<ul> 打开后、段落或空行关闭前）

        bool inOL = false;
        ///< 是否处于有序列表内部（<ol> 打开后、段落或空行关闭前）

        QString codeLang;
        ///< 代码块语言标识（```lang 的 lang 部分）
        ///< 摘取自 ``` 开启行，当前未使用，预留用于语法高亮

        QString codeContent;
        ///< 代码块内累积的文本内容
        ///< 逐行追加（保持原始换行），代码块关闭时整体包入 <pre>
    };

    /**
     * @brief 将文本中的特殊 HTML 字符转义
     * @param s 原始文本（可能包含 < > & " 等 HTML 敏感字符）
     * @return HTML 转义后的安全文本
     *
     * 委托调用：QString::toHtmlEscaped()
     * 转义映射：< → &lt;, > → &gt;, & → &amp;, " → &quot;
     *
     * 用途：防止 Markdown 文本中的 HTML 标签被误解析，
     * 以及防止 XSS（用户输入 <script>alert('xss')</script>）。
     */
    static QString escapeHtml(const QString &s);

    /**
     * @brief 处理一行文本中的行内 Markdown 元素
     * @param line 已转义 HTML 的文本行
     * @return 处理完行内元素后的 HTML 片段
     *
     * 处理顺序（此顺序很重要，避免嵌套冲突）：
     * 1. 行内代码 `code` → <code style='...'>code</code>
     *    （必须在粗体/斜体之前处理，防止 `**code**` 被误解析）
     * 2. 粗体 **text** → <b>text</b>
     * 3. 斜体 *text* → <i>text</i>
     *    （使用负向 lookbehind (?<!\*) 排除 ** 匹配）
     * 4. 链接 [text](url) → <a href='url' style='...'>text</a>
     *
     * 正则表达式使用 static const QRegularExpression 缓存编译结果。
     */
    static QString processInlines(const QString &line);

    /**
     * @brief 返回代码块（<pre>）的内联 CSS 样式
     * @return CSS 样式字符串
     *
     * 样式特征：
     * - 背景：深色（#1E1E1E ≈ VS Code 深色主题背景）
     * - 文字：浅灰（#D4D4D4）
     * - 字体：等宽字体（Consolas / Courier New）
     * - 字号：12px
     * - 圆角：6px，内边距 8px×12px
     * - white-space: pre-wrap（保留空格和换行，溢出自动换行）
     */
    static QString codeBlockStyle();

    /**
     * @brief 返回行内代码（<code>）的内联 CSS 样式
     * @return CSS 样式字符串
     *
     * 样式特征：
     * - 背景：浅灰（#EEEEEE）
     * - 文字：粉红（#C7254E）
     * - 字体：等宽字体，字号 12px
     * - 圆角：3px，内边距 1px×4px
     */
    static QString inlineCodeStyle();
};

// ===================================================================
// 内联实现（header-only）
// 以下函数声明为 inline，在头文件中直接实现，
// 避免需要单独的 MarkdownParser.cpp 文件。
// ===================================================================

inline QString MarkdownParser::escapeHtml(const QString &s)
{
    return s.toHtmlEscaped();
}

inline QString MarkdownParser::codeBlockStyle()
{
    return QStringLiteral(
        "background:#1E1E1E;color:#D4D4D4;border-radius:6px;"
        "padding:8px 12px;font-family:'Consolas','Courier New',monospace;"
        "font-size:12px;white-space:pre-wrap;margin:4px 0;");
}

inline QString MarkdownParser::inlineCodeStyle()
{
    return QStringLiteral(
        "background:#EEEEEE;color:#C7254E;border-radius:3px;"
        "padding:1px 4px;font-family:'Consolas','Courier New',monospace;"
        "font-size:12px;");
}

inline QString MarkdownParser::processInlines(const QString &line)
{
    QString result = line;

    // 行内代码 —— 必须在粗体/斜体之前处理，避免冲突
    // 匹配 `...` 中间的非反引号字符序列
    static const QRegularExpression codeRe(QStringLiteral("`([^`]+)`"));
    result.replace(codeRe, QStringLiteral("<code style='%1'>\\1</code>").arg(inlineCodeStyle()));

    // 粗体 **text**
    // 匹配 ** 包围的任意字符（非贪婪）
    static const QRegularExpression boldRe(QStringLiteral("\\*\\*(.+?)\\*\\*"));
    result.replace(boldRe, QStringLiteral("<b>\\1</b>"));

    // 斜体 *text*（单个 *，不匹配 ** 的情况）
    // (?<!\\*)  = 负向 lookbehind：前面不能是 *
    // (?!\\*)   = 负向 lookahead：后面不能是 *
    static const QRegularExpression italicRe(QStringLiteral("(?<!\\*)\\*([^*]+)\\*(?!\\*)"));
    result.replace(italicRe, QStringLiteral("<i>\\1</i>"));

    // 链接 [text](url)
    // \\1 = 链接文本，\\2 = URL
    static const QRegularExpression linkRe(QStringLiteral("\\[([^\\]]+)\\]\\(([^)]+)\\)"));
    result.replace(linkRe, QStringLiteral("<a href='\\2' style='color:#1976D2;'>\\1</a>"));

    return result;
}

inline QString MarkdownParser::toHtml(const QString &markdown)
{
    if (markdown.isEmpty())
        return {};

    State st;
    QString html;
    // 预分配缓冲区：输出 HTML 通常比输入 Markdown 大 1.5-2 倍
    html.reserve(markdown.size() * 2);

    // 按换行符拆分为行
    const QStringList lines = markdown.split(QStringLiteral("\n"));

    for (int i = 0; i < lines.size(); ++i) {
        const QString rawLine = lines[i];
        const QString trimmed = rawLine.trimmed();

        // —— 代码块切换 ————————————————————————————————————
        if (trimmed.startsWith(QStringLiteral("```"))) {
            if (!st.inCodeBlock) {
                // 进入代码块：记录语言标识，初始化内容缓冲区
                st.inCodeBlock = true;
                st.codeLang = trimmed.mid(3).trimmed();  // 提取 ``` 后面的语言标识
                st.codeContent.clear();
                continue;
            } else {
                // 退出代码块：将累积的内容包入 <pre> 并输出
                html += QStringLiteral("<pre style='%1'>").arg(codeBlockStyle());
                html += escapeHtml(st.codeContent);
                html += QStringLiteral("</pre>");
                st.inCodeBlock = false;
                st.codeLang.clear();
                st.codeContent.clear();
                continue;
            }
        }

        // 代码块内部：原样保留文本（不做 Markdown 解析），逐行累积
        if (st.inCodeBlock) {
            if (!st.codeContent.isEmpty())
                st.codeContent += QLatin1Char('\n');
            st.codeContent += rawLine;
            continue;
        }

        // —— 空行 —— 关闭所有打开的列表 —————————————————
        if (trimmed.isEmpty()) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            continue;
        }

        // —— 标题（H1-H3）——————————————————————————————
        // 标题行出现时先关闭所有列表，确保标题不在列表内部
        if (trimmed.startsWith(QStringLiteral("### "))) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            html += QStringLiteral("<h3 style='margin:4px 0;font-size:14px;'>");
            html += processInlines(escapeHtml(trimmed.mid(4)));
            html += QStringLiteral("</h3>");
            continue;
        }
        if (trimmed.startsWith(QStringLiteral("## "))) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            html += QStringLiteral("<h2 style='margin:4px 0;font-size:15px;'>");
            html += processInlines(escapeHtml(trimmed.mid(3)));
            html += QStringLiteral("</h2>");
            continue;
        }
        if (trimmed.startsWith(QStringLiteral("# "))) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            html += QStringLiteral("<h1 style='margin:4px 0;font-size:16px;font-weight:bold;'>");
            html += processInlines(escapeHtml(trimmed.mid(2)));
            html += QStringLiteral("</h1>");
            continue;
        }

        // —— 无序列表（- item 或 * item）———————————————
        if (trimmed.startsWith(QStringLiteral("- ")) || trimmed.startsWith(QStringLiteral("* "))) {
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            // 第一个列表项时打开 <ul>
            if (!st.inUL) { html += QStringLiteral("<ul style='margin:2px 0;padding-left:20px;'>"); st.inUL = true; }
            html += QStringLiteral("<li style='margin:1px 0;'>");
            html += processInlines(escapeHtml(trimmed.mid(2)));
            html += QStringLiteral("</li>");
            continue;
        }

        // —— 有序列表（1. item, 2. item, ...）————————————
        // 匹配行首的数字+.+空格模式
        static const QRegularExpression olRe(QStringLiteral("^\\d+\\.\\s"));
        if (olRe.match(trimmed).hasMatch()) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            // 第一个列表项时打开 <ol>
            if (!st.inOL) { html += QStringLiteral("<ol style='margin:2px 0;padding-left:20px;'>"); st.inOL = true; }
            int spaceIdx = trimmed.indexOf(QStringLiteral(" "));
            html += QStringLiteral("<li style='margin:1px 0;'>");
            // 跳过 "1. " 前缀，只取后面的内容
            html += processInlines(escapeHtml(trimmed.mid(spaceIdx + 1)));
            html += QStringLiteral("</li>");
            continue;
        }

        // —— 普通段落 ——————————————————————————————————
        // 遇到段落时关闭所有列表
        if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
        if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }

        // 检测硬换行（行末两个空格）
        bool hardBreak = rawLine.endsWith(QStringLiteral("  "));
        QString content = hardBreak ? trimmed.chopped(2) : trimmed;

        html += QStringLiteral("<p style='margin:2px 0;'>");
        html += processInlines(escapeHtml(content));
        html += QStringLiteral("</p>");
        if (hardBreak)
            html += QStringLiteral("<br>");
    }

    // 关闭所有未闭合的容器（代码块、列表可能在文件末尾仍打开）
    if (st.inCodeBlock) {
        html += QStringLiteral("<pre style='%1'>").arg(codeBlockStyle());
        html += escapeHtml(st.codeContent);
        html += QStringLiteral("</pre>");
    }
    if (st.inUL) html += QStringLiteral("</ul>");
    if (st.inOL) html += QStringLiteral("</ol>");

    return html;
}
