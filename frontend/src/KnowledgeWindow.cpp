/**
 * @file    KnowledgeWindow.cpp — 知识库管理窗口（Cream Latte 风格）
 */
#include "KnowledgeWindow.h"
#include "ThemeConstants.h"

#include <QCloseEvent>
#include <QFileDialog>
#include <QFileInfo>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QScrollBar>
#include <QVBoxLayout>

// ── 本地样式函数 ——————————————————————————————————————————————
static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:7px 12px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kAccent);
}

static QString resultsStyle() {
    return QStringLiteral(
        "QTextEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:8px;font-size:%4px;color:%5;}"
        "QScrollBar:vertical{width:5px;background:transparent;border:none;margin:3px 0;}"
        "QScrollBar::handle:vertical{background:%6;border-radius:2px;min-height:16px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusLg))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kTextMuted);
}

static QString listStyle() {
    return QStringLiteral(
        "QListWidget{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:4px;font-size:%4px;color:%5;}"
        "QListWidget::item{padding:6px 8px;border-bottom:1px solid %6;}"
        "QListWidget::item:hover{background:%7;border-radius:%8px;}"
    ).arg(Theme::kBgCard, Theme::kBorder, QString::number(Theme::kRadiusLg))
     .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary, Theme::kBorder)
     .arg(Theme::kAccentSoft, QString::number(Theme::kRadiusSm));
}

static QString pinkBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:6px 14px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody), Theme::kAccentHover);
}

static QString grayBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:%2;border:1px solid %3;"
        "border-radius:%4px;padding:6px 14px;font-size:%5px;}"
        "QPushButton:hover{background:%6;color:%7;}"
    ).arg(Theme::kBgPrimary, Theme::kTextSecondary, Theme::kBorder)
     .arg(QString::number(Theme::kRadiusPill), QString::number(Theme::kFontBody),
          Theme::kBgHover, Theme::kTextPrimary);
}

static QString orangeBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:6px 14px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:#F57C00;}"
    ).arg(Theme::kWarning, QString::number(Theme::kRadiusPill))
     .arg(QString::number(Theme::kFontBody));
}

static QString tabStyle() {
    return QStringLiteral(
        "QTabWidget::pane{border:none;}"
        "QTabBar::tab{padding:6px 18px;font-size:%1px;color:%2;"
        "border-bottom:2px solid transparent;}"
        "QTabBar::tab:selected{color:%3;border-bottom-color:%3;font-weight:bold;}"
        "QTabBar::tab:hover{color:%3;}"
    ).arg(QString::number(Theme::kFontBody), Theme::kTextMuted, Theme::kAccent);
}

static QString closeBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:transparent;border:none;font-size:16px;"
        "color:%1;padding:2px 8px;}"
        "QPushButton:hover{color:%2;}"
    ).arg(Theme::kTextMuted, Theme::kAccent);
}

// ── 构造函数 ──────────────────────────────────────────────────
KnowledgeWindow::KnowledgeWindow(QWidget *parent)
    : QWidget(parent)
{
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_DeleteOnClose, false);
    resize(420, 500);
    setMinimumSize(340, 380);
    setWindowTitle(QStringLiteral("小麦知识库"));

    auto *bg = new QVBoxLayout(this);
    bg->setContentsMargins(Theme::kSpacingSm, Theme::kSpacingSm,
                           Theme::kSpacingSm, Theme::kSpacingSm);
    bg->setSpacing(Theme::kSpacingSm - 2);

    auto *card = new QVBoxLayout;
    card->setContentsMargins(0, 0, 0, 0);
    card->setSpacing(Theme::kSpacingSm - 2);

    // 标题栏
    auto *titleRow = new QHBoxLayout;
    m_titleLabel.setText(QStringLiteral("📚 知识库"));
    m_titleLabel.setStyleSheet(
        QStringLiteral(
            "QLabel{background:transparent;font-size:%1px;"
            "font-weight:bold;color:%2;padding:2px 8px;}")
        .arg(QString::number(Theme::kFontH2), Theme::kAccent));
    titleRow->addWidget(&m_titleLabel);
    titleRow->addStretch();
    m_closeBtn.setText(QStringLiteral("✕"));
    m_closeBtn.setStyleSheet(closeBtnStyle());
    m_closeBtn.setFixedSize(26, 26);
    connect(&m_closeBtn, &QPushButton::clicked, this, &QWidget::hide);
    titleRow->addWidget(&m_closeBtn);
    card->addLayout(titleRow);

    // 标签页
    m_tabWidget.setStyleSheet(tabStyle());

    // === Tab 1: 文档管理 ===
    m_docPage.setContentsMargins(0, 0, 0, 0);
    auto *dl = new QVBoxLayout(&m_docPage);
    dl->setContentsMargins(0, Theme::kSpacingXs, 0, 0);
    dl->setSpacing(Theme::kSpacingSm - 2);

    m_docList.setStyleSheet(listStyle());
    m_docList.setAlternatingRowColors(true);
    dl->addWidget(&m_docList, 1);

    auto *btnRow = new QHBoxLayout;
    m_uploadBtn.setText(QStringLiteral("📁 上传文件"));
    m_uploadBtn.setStyleSheet(pinkBtnStyle());
    m_uploadBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_uploadBtn, &QPushButton::clicked, this, &KnowledgeWindow::uploadFiles);
    m_refreshBtn.setText(QStringLiteral("🔄 刷新"));
    m_refreshBtn.setStyleSheet(grayBtnStyle());
    m_refreshBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_refreshBtn, &QPushButton::clicked, this, &KnowledgeWindow::refreshDocumentList);
    btnRow->addWidget(&m_uploadBtn);
    btnRow->addWidget(&m_refreshBtn);
    btnRow->addStretch();
    dl->addLayout(btnRow);

    auto *urlRow = new QHBoxLayout;
    m_urlInput.setPlaceholderText(QStringLiteral("输入文档 URL…"));
    m_urlInput.setStyleSheet(inputStyle());
    urlRow->addWidget(&m_urlInput, 1);
    m_importUrlBtn.setText(QStringLiteral("导入 URL"));
    m_importUrlBtn.setStyleSheet(orangeBtnStyle());
    m_importUrlBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_importUrlBtn, &QPushButton::clicked, this, &KnowledgeWindow::importUrl);
    urlRow->addWidget(&m_importUrlBtn);
    dl->addLayout(urlRow);
    m_tabWidget.addTab(&m_docPage, QStringLiteral("文档管理"));

    // === Tab 2: 检索 ===
    m_searchPage.setContentsMargins(0, 0, 0, 0);
    auto *sl = new QVBoxLayout(&m_searchPage);
    sl->setContentsMargins(0, Theme::kSpacingXs, 0, 0);
    sl->setSpacing(Theme::kSpacingSm - 2);

    auto *sr = new QHBoxLayout;
    m_searchInput.setPlaceholderText(QStringLiteral("搜索知识库…"));
    m_searchInput.setStyleSheet(inputStyle());
    sr->addWidget(&m_searchInput, 1);
    m_searchBtn.setText(QStringLiteral("🔍 检索"));
    m_searchBtn.setStyleSheet(pinkBtnStyle());
    m_searchBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_searchBtn, &QPushButton::clicked, this, &KnowledgeWindow::searchKnowledge);
    connect(&m_searchInput, &QLineEdit::returnPressed, this, &KnowledgeWindow::searchKnowledge);
    sr->addWidget(&m_searchBtn);
    sl->addLayout(sr);

    m_searchResults.setReadOnly(true);
    m_searchResults.setStyleSheet(resultsStyle());
    sl->addWidget(&m_searchResults, 1);
    m_tabWidget.addTab(&m_searchPage, QStringLiteral("知识检索"));

    card->addWidget(&m_tabWidget, 1);
    bg->addLayout(card);
}

// ── 方法 ──────────────────────────────────────────────────────
void KnowledgeWindow::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    // FIX: Use chop(1) instead of while loop
    if (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void KnowledgeWindow::uploadFiles()
{
    QStringList files = QFileDialog::getOpenFileNames(
        this, QStringLiteral("选择要导入的文档"),
        QString(),
        QStringLiteral("文档 (*.pdf *.doc *.docx *.md *.txt *.png *.jpg *.csv *.pptx *.xlsx);;所有 (*.*)"));
    if (files.isEmpty()) return;
    for (const auto &f : files) addPendingFile(f);
    QString cmd = QStringLiteral("/import");
    for (const auto &f : files) cmd += QStringLiteral(" \"") + f + QStringLiteral("\"");
    emit chatCommandRequested(cmd);
    showStatus(QStringLiteral("✅ 已提交 %1 个文件").arg(files.size()),
               Theme::kSuccess);
}

void KnowledgeWindow::importUrl()
{
    QString url = m_urlInput.text().trimmed();
    if (url.isEmpty()) return;
    addPendingFile(url);
    m_urlInput.clear();
    emit chatCommandRequested(QStringLiteral("/import \"") + url + QStringLiteral("\""));
    showStatus(QStringLiteral("✅ 已提交 URL"), Theme::kSuccess);
}

void KnowledgeWindow::searchKnowledge()
{
    QString query = m_searchInput.text().trimmed();
    if (query.isEmpty()) return;
    showStatus(QStringLiteral("检索中…"), Theme::kWarning);

    if (!m_baseUrl.isEmpty()) {
        auto *nam = new QNetworkAccessManager(this);
        QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/api/knowledge/search")));
        req.setHeader(QNetworkRequest::ContentTypeHeader,
                      QStringLiteral("application/json"));
        QJsonObject body; body[QStringLiteral("query")] = query;
        auto *reply = nam->post(req, QJsonDocument(body).toJson(QJsonDocument::Compact));
        connect(reply, &QNetworkReply::finished, this, [=]() {
            reply->deleteLater(); nam->deleteLater();
            if (reply->error() == QNetworkReply::NoError) {
                auto obj = QJsonDocument::fromJson(reply->readAll()).object();
                QString r = obj.value(QStringLiteral("context")).toString(
                    obj.value(QStringLiteral("results")).toString());
                if (!r.isEmpty()) showSearchResults(r);
                else showStatus(QStringLiteral("未找到相关内容"), Theme::kTextMuted);
            } else {
                showStatus(QStringLiteral("后端未连接"), Theme::kTextMuted);
                emit chatCommandRequested(
                    QStringLiteral("搜索知识库：%1").arg(query));
            }
        });
    } else {
        emit chatCommandRequested(QStringLiteral("搜索知识库：%1").arg(query));
        showStatus(QStringLiteral("已发送到对话"), Theme::kTextMuted);
    }
}

void KnowledgeWindow::refreshDocumentList()
{
    m_docList.clear();
    if (m_baseUrl.isEmpty()) {
        showStatus(QStringLiteral("后端未连接"), Theme::kTextMuted);
        return;
    }
    auto *nam = new QNetworkAccessManager(this);
    auto *reply = nam->get(QNetworkRequest(
        QUrl(m_baseUrl + QStringLiteral("/api/knowledge/documents"))));
    connect(reply, &QNetworkReply::finished, this, [=]() {
        reply->deleteLater(); nam->deleteLater();
        if (reply->error() == QNetworkReply::NoError) {
            auto arr = QJsonDocument::fromJson(reply->readAll()).object()
                .value(QStringLiteral("documents")).toArray();
            m_docList.clear();
            for (const auto &d : arr) {
                auto o = d.toObject();
                m_docList.addItem(QStringLiteral("%1  [%2, %3块]")
                    .arg(o.value(QStringLiteral("title")).toString(),
                         o.value(QStringLiteral("type")).toString().toUpper())
                    .arg(o.value(QStringLiteral("chunks")).toInt()));
            }
            showStatus(arr.size()
                ? QStringLiteral("共 %1 个文档").arg(arr.size())
                : QStringLiteral("知识库为空"), Theme::kTextMuted);
        } else {
            showStatus(QStringLiteral("获取失败"), Theme::kDanger);
        }
    });
}

void KnowledgeWindow::addPendingFile(const QString &path) {
    m_docList.insertItem(0, QFileInfo(path).fileName()
                         + QStringLiteral("  [处理中…]"));
}

void KnowledgeWindow::showSearchResults(const QString &r) {
    m_searchResults.clear();
    QString html;
    for (const auto &line : r.split(QStringLiteral("\n"))) {
        QString e = line.toHtmlEscaped();
        if (e.startsWith(QStringLiteral("[来源")))
            html += QStringLiteral(
                "<div style='color:#1976D2;font-weight:bold;"
                "margin-top:4px;'>%1</div>").arg(e);
        else if (!e.trimmed().isEmpty())
            html += QStringLiteral("<div style='margin:1px 0;'>%1</div>").arg(e);
    }
    m_searchResults.setHtml(html);
    showStatus(QStringLiteral("检索完成"), Theme::kSuccess);
}

void KnowledgeWindow::showStatus(const QString &msg, const QString &color) {
    if (m_tabWidget.currentIndex() == 1 && m_searchResults.toPlainText().isEmpty())
        m_searchResults.setHtml(
            QStringLiteral(
                "<div style='color:%1;text-align:center;"
                "padding:20px;'>%2</div>")
            .arg(color, msg.toHtmlEscaped()));
}

// ── 事件 ──────────────────────────────────────────────────────
void KnowledgeWindow::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void KnowledgeWindow::keyPressEvent(QKeyEvent *e) {
    if (e->key() == Qt::Key_Escape) { hide(); return; }
    QWidget::keyPressEvent(e);
}
void KnowledgeWindow::mousePressEvent(QMouseEvent *e) {
    if (e->button() == Qt::LeftButton && e->pos().y() < 40)
        m_dragPos = e->globalPosition().toPoint() - frameGeometry().topLeft();
    QWidget::mousePressEvent(e);
}
void KnowledgeWindow::mouseMoveEvent(QMouseEvent *e) {
    if (!m_dragPos.isNull() && (e->buttons() & Qt::LeftButton))
        move(e->globalPosition().toPoint() - m_dragPos);
    QWidget::mouseMoveEvent(e);
}
