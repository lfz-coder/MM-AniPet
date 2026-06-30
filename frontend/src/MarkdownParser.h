/**
 * @file    MarkdownParser.h
 * @brief   轻量级 Markdown → HTML 转换器
 * @details
 * 将 AI 返回的 Markdown 文本转换为聊天窗口可显示的 HTML。
 * 支持以下 Markdown 语法：
 * - 标题（# ## ###）
 * - 代码块（```lang ... ```）
 * - 行内代码（`...`）
 * - 粗体（**...**）和斜体（*...*）
 * - 链接（[text](url)）
 * - 有序/无序列表
 * - 硬换行（行末两个空格）
 *
 * 注：本类所有方法均为静态，无需实例化。
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QString>
#include <QStringList>
#include <QRegularExpression>

/**
 * @class MarkdownParser
 * @brief 静态 Markdown → HTML 转换器
 *
 * 纯静态工具类，提供 toHtml() 方法将 Markdown 文本转为
 * 内联样式的 HTML，用于聊天窗口的富文本渲染。
 */
class MarkdownParser
{
public:
    /// 将 Markdown 文本转换为 HTML
    static QString toHtml(const QString &markdown);

private:
    /// 解析器内部状态（代码块/列表追踪）
    struct State {
        bool inCodeBlock = false;   ///< 是否在代码块内
        bool inUL = false;          ///< 是否在无序列表中
        bool inOL = false;          ///< 是否在有序列表中
        QString codeLang;           ///< 代码块语言标识
        QString codeContent;        ///< 代码块累积内容
    };

    /// HTML 转义
    static QString escapeHtml(const QString &s);
    /// 处理行内元素（代码、粗体、斜体、链接）
    static QString processInlines(const QString &line);
    /// 代码块 CSS 样式
    static QString codeBlockStyle();
    /// 行内代码 CSS 样式
    static QString inlineCodeStyle();
};

// ===================================================================
// 内联实现（header-only）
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
    static const QRegularExpression codeRe(QStringLiteral("`([^`]+)`"));
    result.replace(codeRe, QStringLiteral("<code style='%1'>\\1</code>").arg(inlineCodeStyle()));

    // 粗体 **text**
    static const QRegularExpression boldRe(QStringLiteral("\\*\\*(.+?)\\*\\*"));
    result.replace(boldRe, QStringLiteral("<b>\\1</b>"));

    // 斜体 *text*（单个 *，不匹配 **）
    static const QRegularExpression italicRe(QStringLiteral("(?<!\\*)\\*([^*]+)\\*(?!\\*)"));
    result.replace(italicRe, QStringLiteral("<i>\\1</i>"));

    // 链接 [text](url)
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
    html.reserve(markdown.size() * 2);

    const QStringList lines = markdown.split(QStringLiteral("\n"));

    for (int i = 0; i < lines.size(); ++i) {
        const QString rawLine = lines[i];
        const QString trimmed = rawLine.trimmed();

        // —— 代码块切换 ————————————————————————————————————
        if (trimmed.startsWith(QStringLiteral("```"))) {
            if (!st.inCodeBlock) {
                // 进入代码块
                st.inCodeBlock = true;
                st.codeLang = trimmed.mid(3).trimmed();
                st.codeContent.clear();
                continue;
            } else {
                // 退出代码块
                html += QStringLiteral("<pre style='%1'>").arg(codeBlockStyle());
                html += escapeHtml(st.codeContent);
                html += QStringLiteral("</pre>");
                st.inCodeBlock = false;
                st.codeLang.clear();
                st.codeContent.clear();
                continue;
            }
        }

        if (st.inCodeBlock) {
            if (!st.codeContent.isEmpty())
                st.codeContent += QLatin1Char('\n');
            st.codeContent += rawLine;
            continue;
        }

        // —— 空行 —— 关闭列表 ————————————————————————————
        if (trimmed.isEmpty()) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            continue;
        }

        // —— 标题 ——————————————————————————————————————————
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

        // —— 无序列表 ————————————————————————————————————
        if (trimmed.startsWith(QStringLiteral("- ")) || trimmed.startsWith(QStringLiteral("* "))) {
            if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }
            if (!st.inUL) { html += QStringLiteral("<ul style='margin:2px 0;padding-left:20px;'>"); st.inUL = true; }
            html += QStringLiteral("<li style='margin:1px 0;'>");
            html += processInlines(escapeHtml(trimmed.mid(2)));
            html += QStringLiteral("</li>");
            continue;
        }

        // —— 有序列表 ————————————————————————————————————
        static const QRegularExpression olRe(QStringLiteral("^\\d+\\.\\s"));
        if (olRe.match(trimmed).hasMatch()) {
            if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
            if (!st.inOL) { html += QStringLiteral("<ol style='margin:2px 0;padding-left:20px;'>"); st.inOL = true; }
            int spaceIdx = trimmed.indexOf(QStringLiteral(" "));
            html += QStringLiteral("<li style='margin:1px 0;'>");
            html += processInlines(escapeHtml(trimmed.mid(spaceIdx + 1)));
            html += QStringLiteral("</li>");
            continue;
        }

        // —— 普通段落 ————————————————————————————————————
        if (st.inUL) { html += QStringLiteral("</ul>"); st.inUL = false; }
        if (st.inOL) { html += QStringLiteral("</ol>"); st.inOL = false; }

        // 检测行末两个空格 → 硬换行
        bool hardBreak = rawLine.endsWith(QStringLiteral("  "));
        QString content = hardBreak ? trimmed.chopped(2) : trimmed;

        html += QStringLiteral("<p style='margin:2px 0;'>");
        html += processInlines(escapeHtml(content));
        html += QStringLiteral("</p>");
        if (hardBreak)
            html += QStringLiteral("<br>");
    }

    // 关闭所有未闭合的容器
    if (st.inCodeBlock) {
        html += QStringLiteral("<pre style='%1'>").arg(codeBlockStyle());
        html += escapeHtml(st.codeContent);
        html += QStringLiteral("</pre>");
    }
    if (st.inUL) html += QStringLiteral("</ul>");
    if (st.inOL) html += QStringLiteral("</ol>");

    return html;
}
