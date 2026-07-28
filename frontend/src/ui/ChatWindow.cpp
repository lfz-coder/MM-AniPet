#include "ChatWindow.h"
#include "state/DataCenter.h"
#include "util/MarkdownParser.h"
#include "util/ThemeConstants.h"
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonValue>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QMap>
#include <QBoxLayout>
#include <QGraphicsDropShadowEffect>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QScrollBar>
#include <QTime>
#include <QTimer>

// ── 样式辅助 ——————————————————————————————————————————————————
static QString thinkingPanelStyle() {
    return QStringLiteral(
        "QWidget#thinkingPanel{"
        "background:%1;border:1px solid %2;border-radius:%3px;"
        "}"
    ).arg(QStringLiteral("#FFF8F0"), Theme::kAccent,
          QString::number(Theme::kRadiusMd));
}

static QString chatLogStyle() {
    return QStringLiteral(
        "QTextEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:8px;font-size:%4px;color:%5;}"
        "QScrollBar:vertical{width:5px;background:transparent;border:none;margin:3px 0;}"
        "QScrollBar::handle:vertical{background:%6;border-radius:3px;min-height:20px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
    ).arg(Theme::kBgCard, Theme::kBorder)
     .arg(Theme::kRadiusLg)
     .arg(Theme::kFontBody)
     .arg(Theme::kTextPrimary, Theme::kTextMuted);
}

static QString inputStyle() {
    return QStringLiteral(
        "QLineEdit{background:%1;border:1px solid %2;border-radius:%3px;"
        "padding:7px 12px;font-size:%4px;color:%5;}"
        "QLineEdit:focus{border-color:%6;}"
    ).arg(Theme::kBgCard, Theme::kBorder)
     .arg(Theme::kRadiusPill)
     .arg(Theme::kFontBody)
     .arg(Theme::kTextPrimary, Theme::kAccent);
}

static QString sendBtnStyle() {
    return QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;"
        "border-radius:%2px;padding:7px 16px;"
        "font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}"
    ).arg(Theme::kAccent)
     .arg(Theme::kRadiusPill)
     .arg(Theme::kFontBody)
     .arg(Theme::kAccentHover);
}

// ══════════════════════════════════════════════════════════════════════
// 思考卡片工厂 —— 真 QFrame 卡片，不再是 HTML
// ══════════════════════════════════════════════════════════════════════

// —— 通用小标签 ——
static QLabel *chipLabel(const QString &text, const QString &bg, const QString &fg)
{
    auto *l = new QLabel(text);
    l->setStyleSheet(QStringLiteral(
        "QLabel{background:%1;color:%2;border-radius:3px;"
        "padding:1px 6px;font-size:%3px;font-weight:bold;}")
        .arg(bg, fg, QString::number(Theme::kFontCaption - 2)));
    l->setFixedHeight(18);
    return l;
}

// —— 工具执行卡片 ——
static QFrame *makeToolCard(const QString &name, const QString &status,
                             const QString &preview, const QString &latency)
{
    bool ok = (status == QStringLiteral("success"));
    QString accent = ok ? QStringLiteral("#4CAF50") : Theme::kDanger;
    QString statusText = ok ? QStringLiteral("完成") : QStringLiteral("失败");

    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#tc{background:%1;border:1px solid %2;border-left:3px solid %3;"
        "border-radius:%4px;padding:6px 10px;}")
        .arg(QStringLiteral("#FAFAFA"), Theme::kBorder,
             accent, QString::number(Theme::kRadiusMd)));
    card->setObjectName(QStringLiteral("tc"));
    auto *root = new QVBoxLayout(card);
    root->setContentsMargins(0, 0, 0, 0);
    root->setSpacing(4);

    // 顶行：图标 + 工具名 + 状态标签 + 延迟
    auto *top = new QHBoxLayout;
    top->setSpacing(6);
    auto *icon = new QLabel(QStringLiteral("🔧"));
    icon->setFixedWidth(18);
    icon->setStyleSheet(QStringLiteral("background:transparent;font-size:13px;"));
    top->addWidget(icon);
    auto *nm = new QLabel(name);
    nm->setStyleSheet(QStringLiteral(
        "font-weight:bold;font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption), Theme::kTextPrimary));
    top->addWidget(nm);
    top->addStretch();
    top->addWidget(chipLabel(statusText,
        ok ? QStringLiteral("#E8F5E9") : QStringLiteral("#FFEBEE"),
        ok ? QStringLiteral("#2E7D32") : QStringLiteral("#C62828")));
    auto *lat = new QLabel(QStringLiteral("⚡ %1ms").arg(latency));
    lat->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption - 2), Theme::kTextMuted));
    top->addWidget(lat);
    root->addLayout(top);

    // 结果预览行
    if (!preview.isEmpty()) {
        QString p = preview.left(100);
        if (preview.length() > 100) p += QStringLiteral("…");
        auto *prev = new QLabel(QStringLiteral("📄 %1").arg(p));
        prev->setWordWrap(true);
        prev->setStyleSheet(QStringLiteral(
            "font-size:%1px;color:%2;background:%3;border-radius:3px;"
            "padding:3px 6px;font-family:'Consolas','Courier New',monospace;")
            .arg(QString::number(Theme::kFontCaption - 1),
                 Theme::kTextSecondary, QStringLiteral("#F5F5F5")));
        root->addWidget(prev);
    }
    return card;
}

// —— 模型推理卡片 ——
static QFrame *makeModelCard(int inTok, int outTok,
                              const QString &latency, int toolCount)
{
    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#mc{background:%1;border:1px solid %2;border-left:3px solid %3;"
        "border-radius:%4px;padding:5px 10px;}")
        .arg(QStringLiteral("#F5F5FF"), Theme::kBorder,
             Theme::kAccent, QString::number(Theme::kRadiusMd)));
    card->setObjectName(QStringLiteral("mc"));
    auto *row = new QHBoxLayout(card);
    row->setContentsMargins(0, 0, 0, 0);
    row->setSpacing(8);

    auto *icon = new QLabel(QStringLiteral("🧠"));
    icon->setStyleSheet(QStringLiteral("background:transparent;font-size:13px;"));
    row->addWidget(icon);
    auto *title = new QLabel(QStringLiteral("推理完成"));
    title->setStyleSheet(QStringLiteral(
        "font-weight:bold;font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption), Theme::kTextPrimary));
    row->addWidget(title);
    row->addStretch();
    row->addWidget(chipLabel(QStringLiteral("📥%1").arg(inTok),
        QStringLiteral("#E8EAF6"), QStringLiteral("#3949AB")));
    row->addWidget(chipLabel(QStringLiteral("📤%1").arg(outTok),
        QStringLiteral("#E8EAF6"), QStringLiteral("#3949AB")));
    auto *lat = new QLabel(QStringLiteral("⚡%1ms").arg(latency));
    lat->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption - 2), Theme::kTextMuted));
    row->addWidget(lat);
    if (toolCount > 0)
        row->addWidget(chipLabel(QStringLiteral("🔧×%1").arg(toolCount),
            QStringLiteral("#FFF3E0"), QStringLiteral("#E65100")));
    return card;
}

// —— 情感标签 ——
static QFrame *makeEmotionChip(const QString &emotion)
{
    static const QMap<QString, QPair<QString, QString>> emojiMap = {
        {QStringLiteral("joy"),      {QStringLiteral("😄"), QStringLiteral("开心")}},
        {QStringLiteral("love"),     {QStringLiteral("💕"), QStringLiteral("喜欢")}},
        {QStringLiteral("praise"),   {QStringLiteral("👍"), QStringLiteral("点赞")}},
        {QStringLiteral("surprise"), {QStringLiteral("😲"), QStringLiteral("惊讶")}},
        {QStringLiteral("thinking"), {QStringLiteral("🤔"), QStringLiteral("思考")}},
        {QStringLiteral("sad"),      {QStringLiteral("😢"), QStringLiteral("伤心")}},
        {QStringLiteral("angry"),    {QStringLiteral("😠"), QStringLiteral("生气")}},
        {QStringLiteral("sleepy"),   {QStringLiteral("😴"), QStringLiteral("困倦")}},
        {QStringLiteral("greet"),    {QStringLiteral("👋"), QStringLiteral("招呼")}},
    };
    auto pair = emojiMap.value(emotion, {emotion, emotion});

    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#ec{background:%1;border:1px solid %2;border-left:3px solid #FFA726;"
        "border-radius:%4px;padding:4px 10px;}")
        .arg(QStringLiteral("#FFFDE7"), Theme::kBorder,
             QString::number(Theme::kRadiusMd)));
    card->setObjectName(QStringLiteral("ec"));
    auto *row = new QHBoxLayout(card);
    row->setContentsMargins(0, 0, 0, 0);
    auto *l = new QLabel(QStringLiteral("%1 %2").arg(pair.first, pair.second));
    l->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;font-weight:bold;")
        .arg(QString::number(Theme::kFontCaption), Theme::kTextPrimary));
    row->addWidget(l);
    row->addStretch();
    return card;
}

// —— 防御介入卡片 ——
static QFrame *makeDefenseCard(int level, int step)
{
    QStringList names = {QStringLiteral("正常"), QStringLiteral("L1 温和提醒"),
                         QStringLiteral("L2 强制反思"), QStringLiteral("L3 强干预"),
                         QStringLiteral("L4 熔断")};
    QString label = (level >= 0 && level < names.size()) ? names[level]
                    : QString::number(level);

    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#dc{background:%1;border:1px solid %2;border-left:3px solid %3;"
        "border-radius:%4px;padding:4px 10px;}")
        .arg(QStringLiteral("#FFF0F0"), Theme::kBorder,
             Theme::kDanger, QString::number(Theme::kRadiusMd)));
    card->setObjectName(QStringLiteral("dc"));
    auto *row = new QHBoxLayout(card);
    row->setContentsMargins(0, 0, 0, 0);
    auto *l = new QLabel(QStringLiteral("🛡️ %1 (第%2步)").arg(label).arg(step));
    l->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;font-weight:bold;")
        .arg(QString::number(Theme::kFontCaption), Theme::kDanger));
    row->addWidget(l);
    row->addStretch();
    return card;
}

// —— 节点状态更新行 ——
static QFrame *makeStateUpdateRow(const QString &node)
{
    static const QMap<QString, QPair<QString, QString>> nodeMap = {
        {QStringLiteral("think"),        {QStringLiteral("🤔"), QStringLiteral("分析")}},
        {QStringLiteral("tools"),        {QStringLiteral("🔧"), QStringLiteral("执行工具")}},
        {QStringLiteral("chat"),         {QStringLiteral("💬"), QStringLiteral("生成回复")}},
        {QStringLiteral("finalize"),     {QStringLiteral("📋"), QStringLiteral("整理输出")}},
        {QStringLiteral("chain_execute"),{QStringLiteral("⛓️"), QStringLiteral("链式执行")}},
        {QStringLiteral("rag_retrieve"), {QStringLiteral("📚"), QStringLiteral("检索知识")}},
        {QStringLiteral("supervisor"),   {QStringLiteral("👁️"), QStringLiteral("监督决策")}},
    };
    auto pair = nodeMap.value(node, {QStringLiteral("⚙️"), node});

    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#su{background:transparent;border:none;"
        "padding:2px 10px;}"));
    card->setObjectName(QStringLiteral("su"));
    auto *row = new QHBoxLayout(card);
    row->setContentsMargins(0, 0, 0, 0);
    row->setSpacing(4);
    auto *dot = new QLabel(pair.first);
    dot->setStyleSheet(QStringLiteral(
        "background:transparent;font-size:12px;"));
    row->addWidget(dot);
    auto *l = new QLabel(pair.second);
    l->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption - 1), Theme::kTextMuted));
    row->addWidget(l);
    row->addStretch();
    return card;
}

// —— 审批交互卡片（控件化：每个字段独立 QLabel）——
static QFrame *makeInterruptCard(const QString &tool, const QString &paramsJson,
                                  const QString &approvalId)
{
    Q_UNUSED(approvalId)

    QJsonParseError pe;
    QJsonDocument pd = QJsonDocument::fromJson(paramsJson.toUtf8(), &pe);
    QJsonObject pv = (pe.error == QJsonParseError::NoError && pd.isObject())
                     ? pd.object() : QJsonObject();

    QString actionName  = pv.value(QStringLiteral("action")).toString(tool);
    QString description = pv.value(QStringLiteral("description")).toString();
    QJsonObject argsObj = pv.value(QStringLiteral("args")).toObject();

    // 公共样式字符串
    static const QString kKeyStyle = QStringLiteral(
        "font-size:%1px;color:%2;font-weight:bold;background:transparent;")
        .arg(QString::number(Theme::kFontCaption - 1), Theme::kTextMuted);
    static const QString kValStyle = QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;"
        "padding:1px 4px;")
        .arg(QString::number(Theme::kFontCaption - 1), Theme::kTextPrimary);
    static const QString kDescStyle = QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;font-style:italic;")
        .arg(QString::number(Theme::kFontCaption - 1), Theme::kTextSecondary);
    static const QString kFieldBg = QStringLiteral(
        "background:%1;border-radius:3px;padding:2px 6px;")
        .arg(QStringLiteral("#FFFDE7"));

    // ── 卡片框架 ──────────────────────────────────────────────
    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame#ic{background:%1;border:1px solid %2;border-left:3px solid %3;"
        "border-radius:%4px;padding:8px 10px;}")
        .arg(QStringLiteral("#FFF8E1"), Theme::kBorder,
             QStringLiteral("#FF8F00"), QString::number(Theme::kRadiusMd)));
    card->setObjectName(QStringLiteral("ic"));
    auto *root = new QVBoxLayout(card);
    root->setContentsMargins(0, 0, 0, 0);
    root->setSpacing(4);

    // —— 标题行 ——
    auto *hd = new QHBoxLayout; hd->setSpacing(6);
    auto *iconLbl = new QLabel(QStringLiteral("⚠️"));
    iconLbl->setStyleSheet(QStringLiteral("background:transparent;font-size:14px;"));
    hd->addWidget(iconLbl);
    auto *titleLbl = new QLabel(QStringLiteral("需要批准 · %1").arg(actionName));
    titleLbl->setStyleSheet(QStringLiteral(
        "font-weight:bold;font-size:%1px;color:#E65100;background:transparent;")
        .arg(QString::number(Theme::kFontCaption)));
    hd->addWidget(titleLbl); hd->addStretch();
    root->addLayout(hd);

    // —— 字段容器（储存动态创建的 value labels / edits，编辑时切换）——
    auto *fieldsWidget = new QWidget;
    fieldsWidget->setStyleSheet(QStringLiteral("background:transparent;"));
    auto *fieldsLayout = new QVBoxLayout(fieldsWidget);
    fieldsLayout->setContentsMargins(0, 0, 0, 0);
    fieldsLayout->setSpacing(3);

    // 存储每个 arg 的 key + 显示/编辑控件
    struct FieldPair { QString key; QLabel *label; QWidget *edit; };
    QList<FieldPair> fieldPairs;

    // —— 描述行 ——
    if (!description.isEmpty()) {
        auto *descLbl = new QLabel(QStringLiteral("📝 %1").arg(description));
        descLbl->setWordWrap(true);
        descLbl->setStyleSheet(kDescStyle);
        fieldsLayout->addWidget(descLbl);
    }

    // —— 参数字段：每行 key: value ——
    if (!argsObj.isEmpty()) {
        for (auto it = argsObj.begin(); it != argsObj.end(); ++it) {
            auto *row = new QHBoxLayout;
            row->setSpacing(6);
            row->setContentsMargins(4, 1, 4, 1);

            auto *keyLbl = new QLabel(it.key() + QStringLiteral(":"));
            keyLbl->setStyleSheet(kKeyStyle);
            keyLbl->setFixedWidth(80);
            keyLbl->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
            row->addWidget(keyLbl);

            QString val = it.value().isString()
                ? it.value().toString()
                : QString::fromUtf8(QJsonDocument(
                    QJsonObject{{it.key(), it.value()}}).toJson(QJsonDocument::Compact));

            // 只读 value label
            auto *valLbl = new QLabel(val);
            valLbl->setWordWrap(true);
            valLbl->setStyleSheet(kValStyle + kFieldBg);
            valLbl->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
            row->addWidget(valLbl, 1);

            // 编辑控件（初始隐藏）
            auto *valEdit = new QLineEdit(val);
            valEdit->setStyleSheet(kValStyle + kFieldBg +
                QStringLiteral("border:1px solid %1;").arg(Theme::kAccent));
            valEdit->hide();
            QObject::connect(valEdit, &QLineEdit::returnPressed, valEdit, &QWidget::hide);
            row->addWidget(valEdit, 1);

            fieldsLayout->addLayout(row);
            fieldPairs.append({it.key(), valLbl, valEdit});
        }
    } else {
        auto *noArgs = new QLabel(QStringLiteral("(无参数)"));
        noArgs->setStyleSheet(kDescStyle);
        fieldsLayout->addWidget(noArgs);
    }

    root->addWidget(fieldsWidget);

    // —— 按钮行 ——
    auto *btns = new QHBoxLayout; btns->setSpacing(8);
    auto mkBtn = [](const QString &t, const QString &bg, const QString &fg,
                    const QString &hb) {
        auto *b = new QPushButton(t); b->setCursor(Qt::PointingHandCursor);
        b->setStyleSheet(QStringLiteral(
            "QPushButton{background:%1;color:%2;border:none;border-radius:%3px;"
            "padding:4px 14px;font-size:%4px;font-weight:bold;}"
            "QPushButton:hover{background:%5;}")
            .arg(bg, fg, QString::number(Theme::kRadiusPill),
                 QString::number(Theme::kFontCaption), hb));
        return b;
    };
    auto *editBtn   = mkBtn(QStringLiteral("✏️ 编辑"), QStringLiteral("#FFF3E0"),
                            QStringLiteral("#E65100"), QStringLiteral("#FFE0B2"));
    auto *approveBtn = mkBtn(QStringLiteral("✓ 批准"), QStringLiteral("#E8F5E9"),
                             QStringLiteral("#2E7D32"), QStringLiteral("#C8E6C9"));
    auto *rejectBtn  = mkBtn(QStringLiteral("✗ 拒绝"), QStringLiteral("#FFEBEE"),
                             QStringLiteral("#C62828"), QStringLiteral("#FFCDD2"));
    btns->addWidget(editBtn); btns->addStretch();
    btns->addWidget(approveBtn); btns->addWidget(rejectBtn);
    root->addLayout(btns);

    // ★ 按钮行为 —— LangChain HITL decisions 格式 ★
    auto disableAll = [card]() {
        for (auto *c : card->findChildren<QPushButton *>()) c->setEnabled(false);
    };

    QObject::connect(approveBtn, &QPushButton::clicked, [disableAll]() {
        QJsonArray decisions;
        QJsonObject d; d[QStringLiteral("type")] = QStringLiteral("approve");
        decisions.append(d);
        QJsonObject r; r[QStringLiteral("decisions")] = decisions;
        DataCenter::instance()->resumeRunAsync(r);
        disableAll();
    });

    QObject::connect(rejectBtn, &QPushButton::clicked, [disableAll]() {
        QJsonArray decisions;
        QJsonObject d;
        d[QStringLiteral("type")] = QStringLiteral("reject");
        d[QStringLiteral("message")] = QStringLiteral("用户拒绝");
        decisions.append(d);
        QJsonObject r; r[QStringLiteral("decisions")] = decisions;
        DataCenter::instance()->resumeRunAsync(r);
        disableAll();
    });

    QObject::connect(editBtn, &QPushButton::clicked,
        [editBtn, approveBtn, fieldPairs, actionName]() {
        bool editing = editBtn->text() == QStringLiteral("✏️ 编辑");
        if (editing) {
            // 进入编辑模式：lbl → edit
            for (auto &fp : fieldPairs) {
                auto *edit = qobject_cast<QLineEdit *>(fp.edit);
                if (edit) edit->setText(fp.label->text());
                fp.label->hide();
                fp.edit->show();
            }
            editBtn->setText(QStringLiteral("💾 确认"));
            approveBtn->setEnabled(false);
        } else {
            // 提交编辑：收集每个 QLineEdit 的值 → 重建 args
            QJsonObject newArgs;
            for (auto &fp : fieldPairs) {
                auto *edit = qobject_cast<QLineEdit *>(fp.edit);
                QString newVal = edit ? edit->text() : fp.label->text();
                fp.label->setText(newVal);
                newArgs[fp.key] = QJsonValue(newVal);
                fp.edit->hide();
                fp.label->show();
            }
            QJsonArray decisions;
            QJsonObject d;
            d[QStringLiteral("type")] = QStringLiteral("edit");
            QJsonObject ea;
            ea[QStringLiteral("name")] = actionName;
            ea[QStringLiteral("args")] = newArgs;
            d[QStringLiteral("editedAction")] = ea;
            decisions.append(d);
            QJsonObject r; r[QStringLiteral("decisions")] = decisions;
            DataCenter::instance()->resumeRunAsync(r);
            editBtn->setText(QStringLiteral("✏️ 已改 ✓"));
            editBtn->setEnabled(false);
            approveBtn->setEnabled(false);
        }
    });

    return card;
}

// ── 构造函数 ——————————————————————————————————————————————————
ChatWindow::ChatWindow(QWidget *parent) : QWidget(parent)
{
    setStyleSheet(QStringLiteral("background:%1;").arg(Theme::kBgPrimary));
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(Theme::kSpacingSm, Theme::kSpacingSm,
                            Theme::kSpacingSm, Theme::kSpacingSm - 2);
    lay->setSpacing(Theme::kSpacingSm - 2);

    // ── 对话区 + 阴影 ──────────────────────────────────────
    m_chatLog.setReadOnly(true);
    m_chatLog.setStyleSheet(chatLogStyle());
    m_chatLog.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_chatLog.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    m_shadow = new QGraphicsDropShadowEffect(this);
    m_shadow->setBlurRadius(Theme::kShadow1Blur);
    m_shadow->setOffset(0, Theme::kShadow1Offset);
    m_shadow->setColor(QColor(0, 0, 0, Theme::kShadowAlpha));
    m_chatLog.setGraphicsEffect(m_shadow);
    lay->addWidget(&m_chatLog, 1);

    // ── 会话管理栏 ─────────────────────────────────────
    m_convBar.setFixedHeight(30);
    m_convBar.setStyleSheet(QStringLiteral("background:transparent;"));
    auto *convRow = new QHBoxLayout(&m_convBar);
    convRow->setContentsMargins(0, 0, 0, 0);
    convRow->setSpacing(6);

    m_convTitle.setText(QStringLiteral("新对话"));
    m_convTitle.setStyleSheet(QStringLiteral(
        "QLabel{font-size:%1px;color:%2;font-weight:bold;background:transparent;padding:2px 6px;}")
        .arg(QString::number(Theme::kFontBody), Theme::kTextPrimary));
    convRow->addWidget(&m_convTitle);

    m_convCombo.setFixedWidth(100);
    m_convCombo.setStyleSheet(QStringLiteral(
        "QComboBox{font-size:%1px;background:%2;border:1px solid %3;border-radius:%4px;"
        "padding:2px 6px;color:%5;}"
        "QComboBox::drop-down{border:none;width:18px;}")
        .arg(QString::number(Theme::kFontCaption), Theme::kBgCard,
             Theme::kBorder, QString::number(Theme::kRadiusSm), Theme::kTextSecondary));
    m_convCombo.setMaxVisibleItems(12);
    // ★ findFriend 模式：disconnect → connect → call
    connect(&m_convCombo, QOverload<int>::of(&QComboBox::currentIndexChanged),
            this, [this](int idx) {
        DataCenter *dc = DataCenter::instance();
        disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
        connect(dc, &DataCenter::conversationChanged, this,
                [this](const QString &, const QString &title) {
            setConversationTitle(title);
        });
        dc->switchConversationAsync(idx);
    });
    convRow->addWidget(&m_convCombo);

    m_newConvBtn.setText(QStringLiteral("＋ 新对话"));
    m_newConvBtn.setFixedHeight(24);
    m_newConvBtn.setCursor(Qt::PointingHandCursor);
    m_newConvBtn.setStyleSheet(QStringLiteral(
        "QPushButton{background:%1;color:white;border:none;border-radius:%2px;"
        "padding:2px 10px;font-size:%3px;font-weight:bold;}"
        "QPushButton:hover{background:%4;}")
        .arg(Theme::kAccent, QString::number(Theme::kRadiusPill),
             QString::number(Theme::kFontCaption), Theme::kAccentHover));
    connect(&m_newConvBtn, &QPushButton::clicked, this, [this]() {
        DataCenter *dc = DataCenter::instance();
        disconnect(dc, &DataCenter::conversationChanged, this, nullptr);
        connect(dc, &DataCenter::conversationChanged, this,
                [this](const QString &, const QString &title) {
            setConversationTitle(title);
        });
        disconnect(dc, &DataCenter::conversationListUpdated, this, nullptr);
        connect(dc, &DataCenter::conversationListUpdated, this, [this]() {
            auto *dc2 = DataCenter::instance();
            setConversationList(dc2->conversationTitles(),
                                dc2->currentConversationIndex());
        });
        dc->newConversationAsync();
    });
    convRow->addWidget(&m_newConvBtn);

    lay->addWidget(&m_convBar);

    // ── 琥珀色思考卡片流 ────────────────────────────────
    m_thinkingPanel.setObjectName(QStringLiteral("thinkingPanel"));
    m_thinkingPanel.setStyleSheet(thinkingPanelStyle());
    auto *tl = new QVBoxLayout(&m_thinkingPanel);
    tl->setContentsMargins(Theme::kSpacingSm, 4, Theme::kSpacingSm, 4);
    tl->setSpacing(2);

    m_thinkingTitle.setText(QStringLiteral("▎小咪的思考过程"));
    m_thinkingTitle.setStyleSheet(QStringLiteral(
        "QLabel{font-size:%1px;font-weight:bold;color:%2;background:transparent;padding:2px 4px;}")
        .arg(QString::number(Theme::kFontCaption + 1), Theme::kAccent));
    tl->addWidget(&m_thinkingTitle);

    // 卡片流：QScrollArea > QWidget + QVBoxLayout
    m_thinkingScroll.setWidgetResizable(true);
    m_thinkingScroll.setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    m_thinkingScroll.setVerticalScrollBarPolicy(Qt::ScrollBarAsNeeded);
    m_thinkingScroll.setFixedHeight(180);
    m_thinkingScroll.setStyleSheet(QStringLiteral(
        "QScrollArea{background:transparent;border:none;}"
        "QScrollBar:vertical{width:4px;background:transparent;border:none;}"
        "QScrollBar::handle:vertical{background:%1;border-radius:2px;min-height:12px;}"
        "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        .arg(Theme::kAccent));
    m_thinkingCards.setStyleSheet(QStringLiteral("background:transparent;"));
    m_thinkingCardLayout = new QVBoxLayout(&m_thinkingCards);
    m_thinkingCardLayout->setContentsMargins(4, 2, 4, 2);
    m_thinkingCardLayout->setSpacing(3);
    m_thinkingCardLayout->addStretch();  // 底部弹簧，保持卡片从上往下堆
    m_thinkingScroll.setWidget(&m_thinkingCards);
    tl->addWidget(&m_thinkingScroll, 1);

    m_thinkingPanel.hide();
    lay->addWidget(&m_thinkingPanel);

    // ── 审批栏 ────────────────────────────────────────────
    m_approvalBar.setContentsMargins(0, 0, 0, 0);
    auto *ab = new QHBoxLayout(&m_approvalBar);
    ab->setContentsMargins(0, 0, 0, 0);
    m_approvalLabel.setStyleSheet(
        QStringLiteral("background:%1;border-radius:%2px;padding:5px 10px;"
                       "font-size:%3px;color:%4;")
        .arg(Theme::kBgHover, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption)
        .arg(Theme::kTextSecondary));
    m_approvalLabel.setWordWrap(true);
    m_approveBtn.setText(QStringLiteral("✓ 批准"));
    m_approveBtn.setStyleSheet(
        QStringLiteral("QPushButton{background:%1;color:white;border:none;"
                       "border-radius:%2px;padding:5px 12px;font-size:%3px;font-weight:bold;}"
                       "QPushButton:hover{background:#4CAF50;}")
        .arg(Theme::kSuccess, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption));
    m_approveBtn.setCursor(Qt::PointingHandCursor);
    m_rejectBtn.setText(QStringLiteral("✗ 拒绝"));
    m_rejectBtn.setStyleSheet(
        QStringLiteral("QPushButton{background:%1;color:white;border:none;"
                       "border-radius:%2px;padding:5px 12px;font-size:%3px;font-weight:bold;}"
                       "QPushButton:hover{background:#D32F2F;}")
        .arg(Theme::kDanger, QString::number(Theme::kRadiusSm))
        .arg(Theme::kFontCaption));
    m_rejectBtn.setCursor(Qt::PointingHandCursor);
    ab->addWidget(&m_approvalLabel, 1);
    ab->addWidget(&m_approveBtn);
    ab->addWidget(&m_rejectBtn);
    m_approvalBar.hide();
    lay->addWidget(&m_approvalBar);

    connect(&m_approveBtn, &QPushButton::clicked, this, [this]() {
        DataCenter::instance()->resumeRunAsync(true);
        clearApproval();
    });
    connect(&m_rejectBtn, &QPushButton::clicked, this, [this]() {
        DataCenter::instance()->resumeRunAsync(false);
        clearApproval();
    });

    // ── 输入行 ────────────────────────────────────────────
    auto *ir = new QHBoxLayout;
    ir->setSpacing(Theme::kSpacingSm - 2);
    m_input.setPlaceholderText(QStringLiteral("想说点什么…"));
    m_input.setStyleSheet(inputStyle());
    m_input.setFixedHeight(34);
    ir->addWidget(&m_input, 1);
    m_sendBtn.setText(QStringLiteral("发送"));
    m_sendBtn.setStyleSheet(sendBtnStyle());
    m_sendBtn.setCursor(Qt::PointingHandCursor);
    connect(&m_sendBtn, &QPushButton::clicked, this, &ChatWindow::sendInput);
    ir->addWidget(&m_sendBtn);
    lay->addLayout(ir);

    connect(&m_input, &QLineEdit::returnPressed, this, &ChatWindow::sendInput);
}

// ── 思考日志卡片样式 ──────────────────────────────────────────
static QString toolCardStyle(const QString &status, const QString &name,
                              const QString &preview, const QString &latency)
{
    // 成功=绿色，失败=红色
    bool ok = (status == QStringLiteral("success"));
    QString borderColor = ok ? QStringLiteral("#66BB6A") : Theme::kDanger;
    QString bgStart     = ok ? QStringLiteral("#F0FFF0") : QStringLiteral("#FFF0F0");
    QString statusIcon  = ok ? QStringLiteral("✅") : QStringLiteral("❌");
    QString statusText  = ok ? QStringLiteral("完成") : QStringLiteral("失败");

    // truncate preview
    QString shortPreview = preview;
    if (shortPreview.length() > 120)
        shortPreview = shortPreview.left(120) + QStringLiteral("…");

    return QStringLiteral(
        "<div style='margin:3px 0;padding:6px 10px;"
        "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 %1,stop:1 transparent);"
        "border-left:3px solid %2;border-radius:4px;"
        "font-size:%3px;color:%4;line-height:1.4;'>"
        "<div style='display:flex;align-items:center;'>"
        "<span style='font-size:%5px;font-weight:bold;color:%6;'>🔧 %7</span>"
        "<span style='margin-left:auto;font-size:%8px;color:%9;'>⚡ %10 ms</span>"
        "<span style='margin-left:6px;font-size:%5px;'>%11 %12</span>"
        "</div>"
        "<div style='margin-top:3px;padding:4px 8px;background:%13;"
        "border-radius:3px;font-family:monospace;color:%14;"
        "white-space:pre-wrap;word-break:break-all;max-height:52px;overflow:hidden;'>"
        "📄 %15</div>"
        "</div>")
        .arg(bgStart, borderColor,
             QString::number(Theme::kFontCaption - 1), Theme::kTextSecondary,
             QString::number(Theme::kFontCaption), Theme::kTextMuted,
             name.toHtmlEscaped(),
             QString::number(Theme::kFontCaption - 2), Theme::kTextMuted,
             latency, statusIcon, statusText,
             QStringLiteral("#F8F8F8"), Theme::kTextSecondary,
             shortPreview.toHtmlEscaped());
}

static QString modelCardStyle(int inputTokens, int outputTokens,
                               const QString &latency, int toolCount)
{
    return QStringLiteral(
        "<div style='margin:3px 0;padding:5px 10px;"
        "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
        "stop:0 #F0F0FF,stop:1 transparent);"
        "border-left:3px solid %1;border-radius:4px;"
        "font-size:%2px;color:%3;'>"
        "<span style='font-weight:bold;color:%1;'>🧠 推理完成</span>"
        "&nbsp;&nbsp;📥<b>%4</b>&nbsp;📤<b>%5</b>&nbsp;⚡%6 ms"
        "%7"
        "</div>")
        .arg(Theme::kAccent,
             QString::number(Theme::kFontCaption - 1), Theme::kTextSecondary,
             QString::number(inputTokens), QString::number(outputTokens),
             latency,
             toolCount > 0
                 ? QStringLiteral("&nbsp;🔧<b>%1</b>次调用").arg(toolCount)
                 : QString());
}

static QString emotionCardStyle(const QString &emotion)
{
    // emoji 映射
    QMap<QString, QString> emoji;
    emoji[QStringLiteral("joy")]      = QStringLiteral("😄 开心");
    emoji[QStringLiteral("love")]     = QStringLiteral("💕 喜欢");
    emoji[QStringLiteral("praise")]   = QStringLiteral("👍 点赞");
    emoji[QStringLiteral("surprise")] = QStringLiteral("😲 惊讶");
    emoji[QStringLiteral("thinking")] = QStringLiteral("🤔 思考");
    emoji[QStringLiteral("sad")]      = QStringLiteral("😢 伤心");
    emoji[QStringLiteral("angry")]    = QStringLiteral("😠 生气");
    emoji[QStringLiteral("sleepy")]   = QStringLiteral("😴 困倦");
    emoji[QStringLiteral("greet")]    = QStringLiteral("👋 打招呼");

    QString label = emoji.value(emotion, emotion);
    return QStringLiteral(
        "<div style='margin:3px 0;padding:4px 10px;"
        "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
        "stop:0 #FFF8E0,stop:1 transparent);"
        "border-left:3px solid #FFA726;border-radius:4px;"
        "font-size:%1px;color:%2;'>"
        "🎭 情感: <b>%3</b></div>")
        .arg(QString::number(Theme::kFontCaption - 1), Theme::kTextSecondary, label);
}

static QString defenseCardStyle(int level, int step)
{
    QStringList labels = {QStringLiteral("正常"), QStringLiteral("L1·温和提醒"),
                          QStringLiteral("L2·强制反思"), QStringLiteral("L3·强干预"),
                          QStringLiteral("L4·熔断")};
    QString label = (level >= 0 && level < labels.size()) ? labels[level]
                    : QString::number(level);
    return QStringLiteral(
        "<div style='margin:3px 0;padding:4px 10px;"
        "background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
        "stop:0 #FFF0F0,stop:1 transparent);"
        "border-left:3px solid %1;border-radius:4px;"
        "font-size:%2px;color:%3;'>"
        "🛡️ 防御介入: <b>%4</b> (第%5步)</div>")
        .arg(Theme::kDanger, QString::number(Theme::kFontCaption - 1),
             Theme::kTextSecondary, label, QString::number(step));
}

static QString stateUpdateStyle(const QString &node, const QString &updatesPreview)
{
    // 给节点名做友好映射
    QMap<QString, QString> nodeLabels;
    nodeLabels[QStringLiteral("think")]       = QStringLiteral("🤔 分析中");
    nodeLabels[QStringLiteral("tools")]       = QStringLiteral("🔧 执行工具");
    nodeLabels[QStringLiteral("chat")]        = QStringLiteral("💬 生成回复");
    nodeLabels[QStringLiteral("finalize")]    = QStringLiteral("📋 整理输出");
    nodeLabels[QStringLiteral("chain_execute")] = QStringLiteral("⛓️ 链式执行");
    nodeLabels[QStringLiteral("rag_retrieve")]  = QStringLiteral("📚 检索知识");
    nodeLabels[QStringLiteral("supervisor")]    = QStringLiteral("👁️ 监督决策");

    QString label = nodeLabels.value(node, node);
    return QStringLiteral(
        "<div style='margin:2px 0;padding:3px 10px;"
        "background:transparent;"
        "border-left:2px solid %1;border-radius:2px;"
        "font-size:%2px;color:%3;'>"
        "%4</div>")
        .arg(Theme::kAccent,
             QString::number(Theme::kFontCaption - 1), Theme::kTextMuted,
             label);
}

// ── 思考面板核心方法 — QFrame 卡片流 ──────────────────────────

void ChatWindow::_clearThinkingCards()
{
    // 删除除 stretch 外的所有卡片
    if (!m_thinkingCardLayout) return;
    while (m_thinkingCardLayout->count() > 1) {
        QLayoutItem *item = m_thinkingCardLayout->takeAt(0);
        if (item->widget())
            item->widget()->deleteLater();
        delete item;
    }
}

void ChatWindow::_addThinkingCard(QWidget *card)
{
    if (!m_thinkingCardLayout) return;
    // stretch 永远在最底部，新卡片插入到 stretch 之前
    int stretchIdx = m_thinkingCardLayout->count() - 1;
    m_thinkingCardLayout->insertWidget(stretchIdx, card);
    // 延迟滚动，等 layout 完成
    QTimer::singleShot(10, [this]() {
        QScrollBar *sb = m_thinkingScroll.verticalScrollBar();
        if (sb) sb->setValue(sb->maximum());
    });
}

void ChatWindow::_ensureThinkingVisible()
{
    if (!m_thinkingVisible) {
        _clearThinkingCards();
        m_thinkingPanel.show();
        m_thinkingVisible = true;
    }
}

void ChatWindow::appendThinking(const QString &icon, const QString &text,
                                 const QString &color)
{
    _ensureThinkingVisible();
    // 简单文本行卡片
    auto *card = new QFrame;
    card->setStyleSheet(QStringLiteral(
        "QFrame{background:transparent;border:none;"
        "padding:2px 8px;}"));
    auto *row = new QHBoxLayout(card);
    row->setContentsMargins(0, 0, 0, 0);
    row->setSpacing(4);
    auto *ic = new QLabel(icon);
    ic->setStyleSheet(QStringLiteral("background:transparent;font-size:12px;"));
    row->addWidget(ic);
    auto *tx = new QLabel(text);
    tx->setStyleSheet(QStringLiteral(
        "font-size:%1px;color:%2;background:transparent;")
        .arg(QString::number(Theme::kFontCaption - 1), color));
    row->addWidget(tx);
    row->addStretch();
    _addThinkingCard(card);
}

void ChatWindow::appendToolCard(const QString &name, const QString &status,
                                 const QString &preview, const QString &latency)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeToolCard(name, status, preview, latency));
}

void ChatWindow::appendModelCard(int inputTokens, int outputTokens,
                                  const QString &latency, int toolCount)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeModelCard(inputTokens, outputTokens, latency, toolCount));
}

void ChatWindow::appendEmotionCard(const QString &emotion)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeEmotionChip(emotion));
}

void ChatWindow::appendDefenseCard(int level, int step)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeDefenseCard(level, step));
}

void ChatWindow::appendStateUpdate(const QString &node, const QString & /*updatesPreview*/)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeStateUpdateRow(node));
}

void ChatWindow::appendInterruptCard(const QString &approvalId, const QString &tool,
                                      const QString &params)
{
    _ensureThinkingVisible();
    _addThinkingCard(makeInterruptCard(tool, params, approvalId));
}

void ChatWindow::finishThinking()
{
    if (m_thinkingVisible) {
        auto *card = new QFrame;
        card->setStyleSheet(QStringLiteral(
            "QFrame{background:transparent;border:none;padding:3px 10px;}"));
        auto *l = new QLabel(QStringLiteral("✨ 思考完毕"));
        l->setStyleSheet(QStringLiteral(
            "font-size:%1px;color:%2;background:transparent;font-weight:bold;")
            .arg(QString::number(Theme::kFontCaption), Theme::kAccent));
        auto *row = new QHBoxLayout(card);
        row->setContentsMargins(0, 0, 0, 0);
        row->addWidget(l);
        row->addStretch();
        _addThinkingCard(card);
    }
}

// ── 审批 ——————————————————————————————————————————————————————
void ChatWindow::showApproval(const QString &id, const QString &tool,
                               const QString &params)
{
    m_pendingApprovalId = id;
    m_approvalLabel.setText(
        QStringLiteral("⚠ 需要批准: %1  %2").arg(tool, params.left(80)));
    m_approvalBar.show();
    appendThinking(QStringLiteral("⏳"),
                   QStringLiteral("等待批准: %1").arg(tool),
                   Theme::kWarning);
}

void ChatWindow::clearApproval()
{
    m_pendingApprovalId.clear();
    m_approvalBar.hide();
}

// ── 消息发送 ——————————————————————————————————————————————————
void ChatWindow::sendInput()
{
    QString m = m_input.text().trimmed();
    if (m.isEmpty()) return;
    // 新一轮对话：清空上一轮的思考面板
    _clearThinkingCards();
    m_thinkingPanel.hide();
    m_thinkingVisible = false;
    appendMessage(QStringLiteral("你"), m);
    appendThinking(QStringLiteral("💭"), QStringLiteral("正在思考..."), Theme::kAccent);

    DataCenter *dc = DataCenter::instance();

    // ★ findFriend 模式：先 disconnect 旧连接，再 connect，再 call
    disconnect(dc, &DataCenter::chatTokenReceived, this, nullptr);
    connect(dc, &DataCenter::chatTokenReceived, this,
            [this](const QString &t) { appendMessage(m_petName, t, true); });
    disconnect(dc, &DataCenter::chatDone, this, nullptr);
    connect(dc, &DataCenter::chatDone, this,
            [this](const QString &) { finishThinking(); finishStreaming(); });
    disconnect(dc, &DataCenter::chatError, this, nullptr);
    connect(dc, &DataCenter::chatError, this,
            [this](const QString &e) { appendMessage(m_petName, e); });
    disconnect(dc, &DataCenter::agentEvent, this, nullptr);
    connect(dc, &DataCenter::agentEvent, this,
            [this](const QString &t, const QJsonObject &d) {
        // ── 状态更新（updates 流模式）────────────────────
        if (t == QStringLiteral("agent_state_update")) {
            QString node = d[QStringLiteral("node")].toString();
            QJsonValue uv = d[QStringLiteral("updates")];
            QString preview;
            if (uv.isObject()) {
                // 截取关键字段做预览（跳过 messages 这种大字段）
                QJsonObject uo = uv.toObject();
                QStringList keys = uo.keys();
                QStringList filtered;
                for (const QString &k : keys) {
                    if (k == QStringLiteral("messages")) continue;
                    QJsonValue v = uo[k];
                    if (v.isString())
                        filtered.append(k + QStringLiteral("=") + v.toString().left(30));
                    else if (v.isBool() || v.isDouble())
                        filtered.append(k + QStringLiteral("=")
                                        + QString::number(v.toDouble()));
                }
                preview = filtered.join(QStringLiteral(", "));
            }
            appendStateUpdate(node, preview);
        }
        // ── 模型推理开始（custom: model_start）──────────
        else if (t == QStringLiteral("agent_think"))
            appendThinking(QStringLiteral("🧠"),
                QStringLiteral("模型推理中..."), Theme::kAccent);
        // ── 模型推理完成（custom: model_end）────────────
        else if (t == QStringLiteral("agent_model_done"))
            appendModelCard(
                d[QStringLiteral("input_tokens")].toInt(),
                d[QStringLiteral("output_tokens")].toInt(),
                d[QStringLiteral("latency_ms")].toVariant().toString(),
                d[QStringLiteral("tool_calls_count")].toInt());
        // ── 工具执行完成（custom: tool）───────────────
        else if (t == QStringLiteral("agent_tool_done"))
            appendToolCard(
                d[QStringLiteral("tool")].toString(),
                d[QStringLiteral("status")].toString(),
                d[QStringLiteral("preview")].toString(),
                d[QStringLiteral("latency_ms")].toVariant().toString());
        // ── 情感解析（custom: emotion）─────────────────
        else if (t == QStringLiteral("agent_emotion"))
            appendEmotionCard(d[QStringLiteral("emotion")].toString());
        // ── 防御介入（custom: defense）─────────────────
        else if (t == QStringLiteral("agent_defense"))
            appendDefenseCard(d[QStringLiteral("level")].toInt(),
                              d[QStringLiteral("step")].toInt());
        // ── 上下文（custom: context）───────────────────
        else if (t == QStringLiteral("agent_context")) {
            int cur = d[QStringLiteral("current_tokens")].toInt();
            int max = d[QStringLiteral("max_tokens")].toInt();
            int turns = d[QStringLiteral("turns")].toInt();
            appendThinking(QStringLiteral("📊"),
                QStringLiteral("上下文: %1/%2 tokens, %3 轮对话")
                    .arg(cur).arg(max).arg(turns),
                Theme::kTextMuted);
        }
        // ── 审批（interrupt）→ 交互卡片（批准/编辑/拒绝）───
        else if (t == QStringLiteral("agent_confirm_required"))
            appendInterruptCard(
                d[QStringLiteral("approval_id")].toString(),
                d[QStringLiteral("tool")].toString(),
                d[QStringLiteral("params")].toString());
        // ── v2 新增：工具进度（custom: tool_progress）─────
        else if (t == QStringLiteral("agent_tool_progress")) {
            QString tool = d[QStringLiteral("tool")].toString();
            QString stage = d[QStringLiteral("stage")].toString();
            QString msg;
            if (tool == QStringLiteral("shell") && stage == QStringLiteral("running"))
                msg = QStringLiteral("🖥 执行命令: %1").arg(d[QStringLiteral("command")].toString().left(60));
            else if (tool == QStringLiteral("rag_search") && stage == QStringLiteral("retrieving"))
                msg = QStringLiteral("🔍 检索知识库: %1").arg(d[QStringLiteral("query")].toString().left(50));
            else if (tool == QStringLiteral("rag_search") && stage == QStringLiteral("reranking"))
                msg = QStringLiteral("📊 重排序 %1 个候选...").arg(d[QStringLiteral("candidates")].toInt());
            else if (tool == QStringLiteral("rag_search") && stage == QStringLiteral("compressing"))
                msg = QStringLiteral("📝 压缩上下文...");
            else if (tool == QStringLiteral("rag_search") && stage == QStringLiteral("done"))
                msg = QStringLiteral("✅ 检索完成: %1 字符").arg(d[QStringLiteral("result_len")].toInt());
            else if (tool == QStringLiteral("web_search") && stage == QStringLiteral("searching"))
                msg = QStringLiteral("🌐 搜索网页: %1").arg(d[QStringLiteral("query")].toString().left(50));
            else if (tool == QStringLiteral("web_search") && stage == QStringLiteral("done"))
                msg = QStringLiteral("✅ 找到 %1 条结果").arg(d[QStringLiteral("results")].toInt());
            else if (tool == QStringLiteral("web_fetch") && stage == QStringLiteral("fetching"))
                msg = QStringLiteral("🌐 获取网页...");
            else if (tool == QStringLiteral("web_fetch") && stage == QStringLiteral("done"))
                msg = QStringLiteral("✅ 网页获取完成: %1 字符").arg(d[QStringLiteral("text_len")].toInt());
            else if (tool == QStringLiteral("search_files") && stage == QStringLiteral("glob"))
                msg = QStringLiteral("📁 扫描文件: 找到 %1 个").arg(d[QStringLiteral("found")].toInt());
            else if (tool == QStringLiteral("search_files") && stage == QStringLiteral("scanning"))
                msg = QStringLiteral("📁 搜索内容: %1/%2").arg(d[QStringLiteral("scanned")].toInt()).arg(d[QStringLiteral("total")].toInt());
            else if (tool == QStringLiteral("search_files") && stage == QStringLiteral("done"))
                msg = QStringLiteral("✅ 匹配 %1 个文件").arg(d[QStringLiteral("matches")].toInt());
            else if (tool == QStringLiteral("keyboard") && stage == QStringLiteral("typing"))
                msg = QStringLiteral("⌨ 输入中: %1/%2").arg(d[QStringLiteral("typed")].toInt()).arg(d[QStringLiteral("total")].toInt());
            else
                msg = QStringLiteral("🛠 %1: %2").arg(tool, stage);
            appendThinking(QStringLiteral("🛠"), msg, Theme::kAccent);
        }
        // ── v2 新增：Shell 输出流 ────────────────────────
        else if (t == QStringLiteral("agent_shell_output")) {
            QString stream = d[QStringLiteral("stream")].toString();
            QString line = d[QStringLiteral("line")].toString();
            QString color = (stream == QStringLiteral("stderr"))
                ? QStringLiteral("#EF5350") : Theme::kTextPrimary;
            appendThinking(QStringLiteral("💻"), line.left(120), color);
        }
        // ── v2 新增：Mode 阶段 ───────────────────────────
        else if (t == QStringLiteral("agent_mode_stage")) {
            QString mode = d[QStringLiteral("mode")].toString();
            QString stage = d[QStringLiteral("stage")].toString();
            QString msg;
            if (mode == QStringLiteral("orchestrator") && stage == QStringLiteral("planning"))
                msg = QStringLiteral("📋 规划子任务...");
            else if (mode == QStringLiteral("orchestrator") && stage == QStringLiteral("plan_done"))
                msg = QStringLiteral("📋 规划完成: %1 个子任务").arg(d[QStringLiteral("subtasks")].toInt());
            else if (mode == QStringLiteral("orchestrator") && stage == QStringLiteral("synthesizing"))
                msg = QStringLiteral("📋 综合结果中...");
            else if (mode == QStringLiteral("orchestrator") && stage == QStringLiteral("done"))
                msg = QStringLiteral("✅ 综合完成");
            else if (mode == QStringLiteral("supervisor") && stage == QStringLiteral("analyzing"))
                msg = QStringLiteral("👁 分析任务...");
            else if (mode == QStringLiteral("supervisor") && stage == QStringLiteral("assigning"))
                msg = QStringLiteral("👁 分配专家...");
            else if (mode == QStringLiteral("reflect") && stage == QStringLiteral("reviewing"))
                msg = QStringLiteral("🔍 自我审查 (第%1轮)").arg(d[QStringLiteral("iteration")].toInt());
            else if (mode == QStringLiteral("reflect") && stage == QStringLiteral("refining"))
                msg = QStringLiteral("🔧 修订中...");
            else if (mode == QStringLiteral("chain") && stage == QStringLiteral("executing"))
                msg = QStringLiteral("⛓ 执行: %1 (%2)").arg(d[QStringLiteral("tool")].toString(), d[QStringLiteral("step")].toString());
            else
                msg = QStringLiteral("[%1] %2").arg(mode, stage);
            appendThinking(QStringLiteral("📋"), msg, Theme::kAccent);
        }
        // ── v2 新增：摄入进度 ────────────────────────────
        else if (t == QStringLiteral("agent_ingest_progress")) {
            QString stage = d[QStringLiteral("stage")].toString();
            int pct = d[QStringLiteral("progress_pct")].toInt();
            QString msg;
            if (d.contains(QStringLiteral("current")))
                msg = QStringLiteral("📦 向量嵌入: %1/%2 (%3%)")
                    .arg(d[QStringLiteral("current")].toInt())
                    .arg(d[QStringLiteral("total")].toInt())
                    .arg(pct);
            else
                msg = QStringLiteral("📦 %1 (%2%)").arg(stage).arg(pct);
            appendThinking(QStringLiteral("📦"), msg, Theme::kAccent);
        }
        // ── v2 新增：摄入错误 ────────────────────────────
        else if (t == QStringLiteral("agent_ingest_error")) {
            appendThinking(QStringLiteral("❌"),
                QStringLiteral("摄入失败: %1").arg(d[QStringLiteral("message")].toString().left(80)),
                Theme::kDanger);
        }
        // ── v2 新增：检索缓存 ────────────────────────────
        else if (t == QStringLiteral("agent_retrieval")) {
            QString cache = d[QStringLiteral("cache")].toString();
            if (cache == QStringLiteral("hit"))
                appendThinking(QStringLiteral("⚡"),
                    QStringLiteral("工具缓存命中: %1 个工具").arg(d[QStringLiteral("tool_count")].toInt()),
                    Theme::kSuccess);
            // miss is not shown to avoid noise
        }
        // ── v2 新增：校验 ────────────────────────────────
        else if (t == QStringLiteral("agent_validation")) {
            QString result = d[QStringLiteral("result")].toString();
            if (result == QStringLiteral("fail")) {
                QJsonArray errors = d[QStringLiteral("errors")].toArray();
                QStringList errList;
                for (const auto &e : errors) errList.append(e.toString());
                appendThinking(QStringLiteral("⚠"),
                    QStringLiteral("参数校验失败: %1").arg(errList.join(QStringLiteral(", "))),
                    Theme::kWarning);
            }
        }
        // ── v2 新增：恢复/重试 ────────────────────────────
        else if (t == QStringLiteral("agent_recovery")) {
            QString action = d[QStringLiteral("action")].toString();
            if (action == QStringLiteral("retry"))
                appendThinking(QStringLiteral("🔄"),
                    QStringLiteral("重试 %1 (第%2次)")
                        .arg(d[QStringLiteral("tool")].toString(),
                             QString::number(d[QStringLiteral("attempt")].toInt())),
                    Theme::kWarning);
            else if (action == QStringLiteral("reflection"))
                appendThinking(QStringLiteral("🔍"),
                    QStringLiteral("反思中: %1").arg(d[QStringLiteral("reason")].toString()),
                    Theme::kAccent);
        }
        // ── v2 新增：沙箱拦截 ────────────────────────────
        else if (t == QStringLiteral("agent_sandbox")) {
            QString action = d[QStringLiteral("action")].toString();
            if (action == QStringLiteral("blocked"))
                appendThinking(QStringLiteral("🛡"),
                    QStringLiteral("已拦截 %1: %2")
                        .arg(d[QStringLiteral("tool")].toString(),
                             d[QStringLiteral("reason")].toString().left(60)),
                    Theme::kDanger);
        }
        // ── 旧版兼容（transitional）─────────────────────
        else if (t == QStringLiteral("agent_executing"))
            appendThinking(QStringLiteral("🔧"),
                QStringLiteral("调用工具: %1").arg(d[QStringLiteral("tool")].toString()),
                Theme::kWarning);
        else if (t == QStringLiteral("agent_executed"))
            appendThinking(QStringLiteral("✅"),
                QStringLiteral("工具完成: %1")
                    .arg(d[QStringLiteral("result")].toString().left(80)),
                QStringLiteral("#66BB6A"));
        else if (t == QStringLiteral("agent_done"))
            appendThinking(QStringLiteral("✨"),
                QStringLiteral("任务完成"), Theme::kAccent);
        else if (t == QStringLiteral("agent_error"))
            appendThinking(QStringLiteral("❌"),
                d[QStringLiteral("error")].toString(), Theme::kDanger);
        else if (t == QStringLiteral("agent_blocked"))
            appendThinking(QStringLiteral("🚫"),
                QStringLiteral("阻止: %1").arg(d[QStringLiteral("tool")].toString()),
                Theme::kDanger);
    });

    dc->sendChatMessageAsync(m);
    m_input.clear();
}

void ChatWindow::appendMessage(const QString &s, const QString &t, bool stream)
{
    bool ai = (s == m_petName || s == QStringLiteral("小咪"));
    if (ai && stream) {
        // 流式 token：每次是完整累积文本，直接替换
        m_currentStream = t;
        // 思考面板保留不隐藏，等下一轮对话时清空

        QTextCursor c(m_chatLog.document());
        c.beginEditBlock();
        if (m_streamingActive && m_streamAnchor >= 0) {
            c.setPosition(m_streamAnchor);
            c.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
            c.removeSelectedText();
        } else {
            c.movePosition(QTextCursor::End);
            m_streamAnchor = c.position();
        }
        m_streamingActive = true;
        insertBubble(s, MarkdownParser::toHtml(m_currentStream));
        c.endEditBlock();
        QScrollBar *sb = m_chatLog.verticalScrollBar();
        if (sb) sb->setValue(sb->maximum());
        return;
    }
    if (!m_lastSender.isEmpty() && m_lastSender != s) {
        QTextCursor c(m_chatLog.document());
        c.movePosition(QTextCursor::End);
        c.insertHtml(QStringLiteral(
            "<div style='text-align:center;margin:4px 0 2px;'>"
            "<span style='display:inline-block;width:50%%;height:1px;"
            "background:%1;'></span></div>")
            .arg(Theme::kBorder));
    }
    m_lastSender = s;
    insertBubble(s, ai ? MarkdownParser::toHtml(t)
                       : t.toHtmlEscaped().replace("\n", "<br>"));
    QScrollBar *sb = m_chatLog.verticalScrollBar();
    if (sb) sb->setValue(sb->maximum());
}

void ChatWindow::insertBubble(const QString &s, const QString &html)
{
    bool ai = (s == m_petName || s == QStringLiteral("小咪"));
    QString tm = QTime::currentTime().toString("HH:mm");
    QString lb = ai ? (m_petName.isEmpty() ? QStringLiteral("小咪") : m_petName)
                    : QStringLiteral("你");
    QTextCursor c(m_chatLog.document());
    c.movePosition(QTextCursor::End);
    if (ai) {
        c.insertHtml(QStringLiteral(
            "<div style='margin:2px 36px 2px 0;'>"
            "<span style='display:inline-block;width:7px;height:7px;"
            "background:%1;border-radius:4px;vertical-align:middle;'></span>"
            "<span style='color:%2;font-size:%3px;font-weight:bold;"
            "vertical-align:middle;'>&nbsp;%4</span>"
            "<span style='color:%5;font-size:%6px;margin-left:4px;'>%7</span>"
            "<div style='background:%8;border-radius:%9px;padding:6px 10px;"
            "margin-top:2px;color:%10;font-size:%11px;line-height:1.5;'>%12</div>"
            "</div>")
            .arg(Theme::kAccent,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption - 2), tm,
                 Theme::kAccentSoft, QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary, QString::number(Theme::kFontBody), html));
    } else {
        c.insertHtml(QStringLiteral(
            "<div style='margin:2px 0 2px 36px;'>"
            "<span style='display:inline-block;width:7px;height:7px;"
            "background:%1;border-radius:4px;vertical-align:middle;'></span>"
            "<span style='color:%2;font-size:%3px;font-weight:bold;"
            "vertical-align:middle;'>&nbsp;%4</span>"
            "<span style='color:%5;font-size:%6px;margin-left:4px;'>%7</span>"
            "<div style='background:%8;border-radius:%9px;padding:6px 10px;"
            "margin-top:2px;color:%10;font-size:%11px;line-height:1.5;'>%12</div>"
            "</div>")
            .arg(Theme::kTextSecondary,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption),
                 lb,
                 Theme::kTextMuted, QString::number(Theme::kFontCaption - 2), tm,
                 Theme::kBgHover, QString::number(Theme::kRadiusMd),
                 Theme::kTextPrimary, QString::number(Theme::kFontBody), html));
    }
}

void ChatWindow::finishStreaming()
{
    if (!m_streamingActive) return;
    QTextCursor c(m_chatLog.document());
    c.beginEditBlock();
    if (m_streamAnchor >= 0) {
        c.setPosition(m_streamAnchor);
        c.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
        c.removeSelectedText();
    }
    insertBubble(m_petName.isEmpty() ? QStringLiteral("小咪") : m_petName,
                 MarkdownParser::toHtml(m_currentStream));
    c.endEditBlock();
    m_currentStream.clear();
    m_streamingActive = false;
    m_streamAnchor = -1;
    m_lastSender.clear();
}

void ChatWindow::setPetName(const QString &n) { m_petName = n; }

void ChatWindow::clearChat()
{
    m_chatLog.clear();
    _clearThinkingCards();
    m_thinkingPanel.hide();
    m_thinkingVisible = false;
    m_currentStream.clear();
    m_streamingActive = false;
    m_streamAnchor = -1;
    m_lastSender.clear();
}

void ChatWindow::setConversationList(const QStringList &titles, int currentIndex)
{
    m_convCombo.blockSignals(true);
    m_convCombo.clear();
    m_convCombo.addItems(titles);
    if (currentIndex >= 0 && currentIndex < titles.size())
        m_convCombo.setCurrentIndex(currentIndex);
    m_convCombo.blockSignals(false);
}

void ChatWindow::setConversationTitle(const QString &title)
{
    m_convTitle.setText(title);
}
void ChatWindow::closeEvent(QCloseEvent *e) { e->ignore(); hide(); }
void ChatWindow::keyPressEvent(QKeyEvent *e)
{
    if (e->key() == Qt::Key_Escape) {
        if (parentWidget() && parentWidget()->parentWidget())
            parentWidget()->parentWidget()->hide();
        return;
    }
    QWidget::keyPressEvent(e);
}
void ChatWindow::mousePressEvent(QMouseEvent *e) { QWidget::mousePressEvent(e); }
void ChatWindow::mouseMoveEvent(QMouseEvent *e)  { QWidget::mouseMoveEvent(e); }
