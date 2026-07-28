/**
 * @file    NetClient.cpp
 * @brief   LangGraph Platform API 客户端 —— MVC Network 层实现
 * @details
 * 对照参考：E:\findFriend\wChat\Client\ChatClient\network\netclient.cpp
 *
 * 职责：纯网络通信（HTTP POST + SSE 解析）
 * - 不持有业务数据
 * - 通过 emit m_dataCenter->signal() 通知 UI（对标 findFriend）
 * - 由 DataCenter 持有和调用
 *
 * @author  AniPet Team
 * @date    2026
 */

#include "NetClient.h"
#include "state/DataCenter.h"

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QNetworkRequest>
#include <QUrl>

// ============================================================================
// 构造
// ============================================================================
NetClient::NetClient(QObject *parent)
    : QObject(parent)
{
    // 生成纯 UUID 作为 thread_id（LangGraph 要求 UUID 格式）
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

// ============================================================================
// URL
// ============================================================================
void NetClient::setBaseUrl(const QString &url)
{
    m_baseUrl = url;
    while (m_baseUrl.endsWith(QLatin1Char('/')))
        m_baseUrl.chop(1);
}

void NetClient::createNewThread()
{
    cancelStream();
    m_threadId = QUuid::createUuid().toString(QUuid::WithoutBraces);
}

void NetClient::ensureThreadCreated()
{
    QJsonObject body;
    body[QStringLiteral("thread_id")] = m_threadId;
    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/threads")));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    QNetworkReply *reply = m_http.post(req,
        QJsonDocument(body).toJson(QJsonDocument::Compact));
    connect(reply, &QNetworkReply::finished, reply, &QNetworkReply::deleteLater);
}

// ============================================================================
// pingHealth —— 健康检查 → emit DataCenter 信号
// ============================================================================
void NetClient::pingHealth()
{
    QNetworkRequest req(QUrl(m_baseUrl + QStringLiteral("/ok")));
    QNetworkReply *reply = m_http.get(req);
    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        bool ok = (reply->error() == QNetworkReply::NoError);
        if (m_dataCenter)
            emit m_dataCenter->connectionChanged(ok);   // ★ emit DataCenter 信号
    });
}

// ============================================================================
// cancelStream —— 取消当前 SSE 流
// ============================================================================
void NetClient::cancelStream()
{
    if (m_currentReply) {
        m_currentReply->abort();
        m_currentReply->deleteLater();
        m_currentReply = nullptr;
    }
    m_sseBuffer.clear();
    m_currentEvent.clear();
    m_currentData.clear();
    m_streaming = false;
}

// ============================================================================
// resumeRun —— 恢复中断的审批流程
// ============================================================================
void NetClient::resumeRun(const QJsonValue &command)
{
    cancelStream();

    QJsonObject body;
    body[QStringLiteral("assistant_id")] = QStringLiteral("agent");

    QJsonObject cmd;
    cmd[QStringLiteral("resume")] = command;
    body[QStringLiteral("command")] = cmd;

    QJsonObject configurable;
    configurable[QStringLiteral("thread_id")] = m_threadId;
    QJsonObject config;
    config[QStringLiteral("configurable")] = configurable;
    body[QStringLiteral("config")] = config;

    QJsonArray streamMode;
    streamMode.append(QStringLiteral("messages"));
    streamMode.append(QStringLiteral("updates"));
    streamMode.append(QStringLiteral("custom"));
    body[QStringLiteral("stream_mode")] = streamMode;

    QString endpoint = QStringLiteral("/threads/%1/runs/stream").arg(m_threadId);
    QNetworkRequest req(QUrl(m_baseUrl + endpoint));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    req.setRawHeader("Accept", "text/event-stream");

    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    m_currentReply = m_http.post(req, data);

    m_accumulatedText.clear();
    m_streaming = true;

    connect(m_currentReply, &QNetworkReply::readyRead,
            this, &NetClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &NetClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this,
            [this](QNetworkReply::NetworkError) {});
}

// ============================================================================
// sendChatMessage —— 发送聊天消息（SSE 流式）
// ============================================================================
void NetClient::sendChatMessage(const QString &message)
{
    cancelStream();

    QJsonArray msgs;
    QJsonObject userMsg;
    userMsg[QStringLiteral("role")] = QStringLiteral("user");
    userMsg[QStringLiteral("content")] = message;
    msgs.append(userMsg);

    QJsonObject input;
    input[QStringLiteral("messages")] = msgs;

    QJsonObject configurable;
    configurable[QStringLiteral("thread_id")] = m_threadId;

    QJsonObject config;
    config[QStringLiteral("configurable")] = configurable;

    QJsonArray streamMode;
    streamMode.append(QStringLiteral("messages"));
    streamMode.append(QStringLiteral("updates"));
    streamMode.append(QStringLiteral("custom"));

    QJsonObject body;
    body[QStringLiteral("assistant_id")] = QStringLiteral("agent");
    body[QStringLiteral("input")] = input;
    body[QStringLiteral("config")] = config;
    body[QStringLiteral("stream_mode")] = streamMode;

    ensureThreadCreated();
    QString endpoint = QStringLiteral("/threads/%1/runs/stream").arg(m_threadId);
    QNetworkRequest req(QUrl(m_baseUrl + endpoint));
    req.setHeader(QNetworkRequest::ContentTypeHeader,
                  QStringLiteral("application/json"));
    req.setRawHeader("Accept", "text/event-stream");

    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);
    m_currentReply = m_http.post(req, data);

    m_accumulatedText.clear();
    m_streaming = true;

    connect(m_currentReply, &QNetworkReply::readyRead,
            this, &NetClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &NetClient::onReplyFinished);
    connect(m_currentReply, &QNetworkReply::errorOccurred, this,
            [this](QNetworkReply::NetworkError e) { Q_UNUSED(e); });
}

// ============================================================================
// onReplyReadyRead —— 增量读取 SSE 数据
// ============================================================================
void NetClient::onReplyReadyRead()
{
    if (!m_currentReply) return;
    QByteArray chunk = m_currentReply->readAll();
    processSseChunk(chunk);
}

// ============================================================================
// onReplyFinished —— SSE 流结束
// ============================================================================
void NetClient::onReplyFinished()
{
    if (!m_currentReply) return;

    if (!m_sseBuffer.isEmpty())
        processSseChunk(QByteArrayLiteral("\n\n"));

    if (!m_accumulatedText.isEmpty()) {
        if (m_dataCenter)
            emit m_dataCenter->chatDone(m_accumulatedText);  // ★ emit DataCenter 信号
    }

    if (m_currentReply->error() != QNetworkReply::NoError &&
        m_currentReply->error() != QNetworkReply::OperationCanceledError) {
        QByteArray errBody = m_currentReply->readAll();
        if (m_dataCenter)
            emit m_dataCenter->chatError(QString::fromUtf8(errBody));
    }

    m_currentReply->deleteLater();
    m_currentReply = nullptr;
    m_streaming = false;
}

// ============================================================================
// processSseChunk —— SSE 增量解析
// ============================================================================
void NetClient::processSseChunk(const QByteArray &chunk)
{
    m_sseBuffer.append(chunk);

    while (true) {
        int idx = m_sseBuffer.indexOf("\r\n\r\n");
        if (idx < 0) break;

        QByteArray eventBlock = m_sseBuffer.left(idx);
        m_sseBuffer.remove(0, idx + 4);

        QString eventType;
        QString dataContent;

        const QList<QByteArray> lines = eventBlock.split('\n');
        for (const QByteArray &rawLine : lines) {
            QByteArray line = rawLine;
            if (line.endsWith('\r')) line.chop(1);

            if (line.startsWith("event:"))
                eventType = QString::fromUtf8(line.mid(6)).trimmed();
            else if (line.startsWith("data:")) {
                QByteArray d = line.mid(5);
                if (d.startsWith(' ')) d.remove(0, 1);
                if (!dataContent.isEmpty())
                    dataContent += QLatin1Char('\n');
                dataContent += QString::fromUtf8(d);
            }
        }

        if (!eventType.isEmpty() || !dataContent.isEmpty())
            processSseEvent(eventType, dataContent);
    }
}

// ============================================================================
// processSseEvent —— 分发 SSE 事件 → emit DataCenter 信号（对标 findFriend）
// ============================================================================
void NetClient::processSseEvent(const QString &eventType, const QString &data)
{
    // ── metadata / messages/metadata: 忽略 ───────────────
    if (eventType == QStringLiteral("metadata")) return;
    if (eventType.startsWith(QStringLiteral("messages/metadata"))) return;

    // ── messages/partial: 流式 token ──────────────────────
    if (eventType == QStringLiteral("messages/partial")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonArray msgs = doc.array();
        if (msgs.isEmpty()) return;

        QJsonObject msg = msgs.first().toObject();
        QString content = msg.value(QStringLiteral("content")).toString();
        if (!content.isEmpty()) {
            m_accumulatedText = content;
            if (m_dataCenter)
                emit m_dataCenter->chatTokenReceived(content);  // ★ emit DataCenter 信号
        }
        return;
    }

    // ── messages/complete: 消息完成 ────────────────────────
    if (eventType == QStringLiteral("messages/complete")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonArray msgs = doc.array();
        if (!msgs.isEmpty()) {
            QJsonObject msg = msgs.first().toObject();
            QString content = msg.value(QStringLiteral("content")).toString();
            if (!content.isEmpty()) {
                m_accumulatedText = content;
                if (m_dataCenter)
                    emit m_dataCenter->chatDone(content);  // ★ emit DataCenter 信号
                return;
            }
        }
        if (!m_accumulatedText.isEmpty()) {
            if (m_dataCenter)
                emit m_dataCenter->chatDone(m_accumulatedText);
        }
        return;
    }

    // ── interrupt: 中断审批 ───────────────────────────────
    if (eventType == QStringLiteral("interrupt")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        QJsonObject obj = err.error == QJsonParseError::NoError
                              ? doc.object() : QJsonObject();
        QJsonObject evtData;
        QString interruptId = obj.value(QStringLiteral("id")).toString();
        if (interruptId.isEmpty())
            interruptId = QStringLiteral("approve-%1").arg(m_threadId);
        QJsonValue interruptValue = obj.value(QStringLiteral("value"));
        QString toolInfo;
        if (!interruptValue.isUndefined())
            toolInfo = QJsonDocument(interruptValue.toObject())
                           .toJson(QJsonDocument::Compact);
        evtData[QStringLiteral("approval_id")] = interruptId;
        evtData[QStringLiteral("tool")] =
            obj.value(QStringLiteral("name"))
                .toString(QStringLiteral("tool_approval"));
        evtData[QStringLiteral("params")] = toolInfo;
        if (m_dataCenter)
            emit m_dataCenter->agentEvent(
                QStringLiteral("agent_confirm_required"), evtData);
        return;
    }

    // ── updates: 状态更新（含 __interrupt__ 检测）─────────
    if (eventType == QStringLiteral("updates")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonObject updates = doc.object();

        // ★ 优先检测 __interrupt__（LangGraph HITL 规范）
        if (updates.contains(QStringLiteral("__interrupt__"))) {
            QJsonArray interrupts = updates[QStringLiteral("__interrupt__")].toArray();
            if (!interrupts.isEmpty()) {
                // 取第一个 interrupt（单中断场景最常见）
                QJsonObject first = interrupts.first().toObject();
                QJsonValue interruptValue = first.value(QStringLiteral("value"));

                QJsonObject evtData;
                // interrupt ID：LangGraph 自动生成或用户指定
                QString interruptId = first.value(QStringLiteral("id")).toString();
                if (interruptId.isEmpty())
                    interruptId = QStringLiteral("approve-%1").arg(m_threadId);

                evtData[QStringLiteral("approval_id")] = interruptId;

                if (interruptValue.isObject()) {
                    QJsonObject iv = interruptValue.toObject();
                    // 提取工具名（兼容多种字段名）
                    QString toolName = iv.value(QStringLiteral("action")).toString();
                    if (toolName.isEmpty())
                        toolName = iv.value(QStringLiteral("tool")).toString();
                    if (toolName.isEmpty())
                        toolName = iv.value(QStringLiteral("name")).toString();
                    if (toolName.isEmpty())
                        toolName = QStringLiteral("tool_approval");
                    evtData[QStringLiteral("tool")] = toolName;

                    // 只传核心字段（action/description/args），不传整坨 JSON
                    QJsonObject core;
                    core[QStringLiteral("action")] = toolName;
                    if (iv.contains(QStringLiteral("description")))
                        core[QStringLiteral("description")] = iv[QStringLiteral("description")];
                    if (iv.contains(QStringLiteral("args")))
                        core[QStringLiteral("args")] = iv[QStringLiteral("args")];
                    // 兼容 actions 数组格式（取第一个）
                    if (iv.contains(QStringLiteral("actions"))) {
                        QJsonArray acts = iv[QStringLiteral("actions")].toArray();
                        if (!acts.isEmpty()) {
                            QJsonObject a0 = acts.first().toObject();
                            if (core[QStringLiteral("action")].toString() == toolName
                                && a0.contains(QStringLiteral("action")))
                                core[QStringLiteral("action")] = a0[QStringLiteral("action")];
                            if (!core.contains(QStringLiteral("description"))
                                && a0.contains(QStringLiteral("description")))
                                core[QStringLiteral("description")] = a0[QStringLiteral("description")];
                            if (!core.contains(QStringLiteral("args"))
                                && a0.contains(QStringLiteral("args")))
                                core[QStringLiteral("args")] = a0[QStringLiteral("args")];
                        }
                    }
                    evtData[QStringLiteral("params")] = QString::fromUtf8(
                        QJsonDocument(core).toJson(QJsonDocument::Compact));
                } else if (interruptValue.isString()) {
                    evtData[QStringLiteral("tool")] = QStringLiteral("interrupt");
                    QJsonObject core;
                    core[QStringLiteral("action")] = QStringLiteral("interrupt");
                    core[QStringLiteral("description")] = interruptValue.toString();
                    evtData[QStringLiteral("params")] = QString::fromUtf8(
                        QJsonDocument(core).toJson(QJsonDocument::Compact));
                } else {
                    evtData[QStringLiteral("tool")] = QStringLiteral("interrupt");
                    evtData[QStringLiteral("params")] = QStringLiteral("{}");
                }
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_confirm_required"), evtData);
            }
            // 继续处理 updates 中的其他 key（如 messages / 节点状态等）
        }

        // 发射常规节点状态更新（跳过 __interrupt__ 和 __metadata__）
        for (auto it = updates.begin(); it != updates.end(); ++it) {
            QString key = it.key();
            if (key == QStringLiteral("__interrupt__")
                || key == QStringLiteral("__metadata__"))
                continue;
            QJsonObject d;
            d[QStringLiteral("node")] = key;
            d[QStringLiteral("updates")] = it.value();
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_state_update"), d);
        }
        return;
    }

    // ── custom: 中间件自定义事件（6 种 phase）─────────────
    if (eventType == QStringLiteral("custom")) {
        QJsonParseError err;
        QJsonDocument doc = QJsonDocument::fromJson(data.toUtf8(), &err);
        if (err.error != QJsonParseError::NoError) return;

        QJsonObject custom = doc.object();
        QString topType = custom.value(QStringLiteral("type")).toString();

        if (topType == QStringLiteral("step")) {
            QString phase = custom.value(QStringLiteral("phase")).toString();
            QJsonObject d;

            if (phase == QStringLiteral("model_start")) {
                // LLM 推理开始
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_think"), QJsonObject());
            } else if (phase == QStringLiteral("model_end")) {
                // LLM 推理完成（含 token 统计）
                QJsonObject tokens = custom.value(QStringLiteral("tokens")).toObject();
                d[QStringLiteral("input_tokens")] = tokens.value(QStringLiteral("input"));
                d[QStringLiteral("output_tokens")] = tokens.value(QStringLiteral("output"));
                d[QStringLiteral("total_tokens")] = tokens.value(QStringLiteral("total"));
                d[QStringLiteral("latency_ms")] = custom.value(QStringLiteral("latency_ms"));
                d[QStringLiteral("tool_calls_count")] = custom.value(QStringLiteral("tool_calls_count"));
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_model_done"), d);
            } else if (phase == QStringLiteral("tool")) {
                // 工具执行完成
                d[QStringLiteral("tool")] = custom.value(QStringLiteral("name"));
                d[QStringLiteral("status")] = custom.value(QStringLiteral("status"));
                d[QStringLiteral("preview")] = custom.value(QStringLiteral("preview"));
                d[QStringLiteral("latency_ms")] = custom.value(QStringLiteral("latency_ms"));
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_tool_done"), d);
            } else if (phase == QStringLiteral("emotion")) {
                // 情感解析结果
                d[QStringLiteral("emotion")] = custom.value(QStringLiteral("emotion"));
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_emotion"), d);
            } else if (phase == QStringLiteral("defense")) {
                // 死循环防御介入
                d[QStringLiteral("level")] = custom.value(QStringLiteral("level"));
                d[QStringLiteral("step")] = custom.value(QStringLiteral("step"));
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_defense"), d);
            } else if (phase == QStringLiteral("context")) {
                // 上下文窗口统计
                d[QStringLiteral("current_tokens")] = custom.value(QStringLiteral("current_tokens"));
                d[QStringLiteral("max_tokens")] = custom.value(QStringLiteral("max_tokens"));
                d[QStringLiteral("turns")] = custom.value(QStringLiteral("turns"));
                if (m_dataCenter)
                    emit m_dataCenter->agentEvent(
                        QStringLiteral("agent_context"), d);
            }
        }
        // ── v2 新增：非 step 格式的自定义事件 ─────────────
        // 这些事件来自 tools / mode nodes / RAG nodes 的 get_stream_writer()
        else if (topType == QStringLiteral("tool_progress")) {
            // 工具执行进度（shell/web_search/rag_search/...）
            QJsonObject td;
            td[QStringLiteral("tool")] = custom.value(QStringLiteral("tool"));
            td[QStringLiteral("stage")] = custom.value(QStringLiteral("stage"));
            // 转发各工具的特定字段
            if (custom.contains(QStringLiteral("command")))
                td[QStringLiteral("command")] = custom.value(QStringLiteral("command"));
            if (custom.contains(QStringLiteral("query")))
                td[QStringLiteral("query")] = custom.value(QStringLiteral("query"));
            if (custom.contains(QStringLiteral("candidates")))
                td[QStringLiteral("candidates")] = custom.value(QStringLiteral("candidates"));
            if (custom.contains(QStringLiteral("chunks")))
                td[QStringLiteral("chunks")] = custom.value(QStringLiteral("chunks"));
            if (custom.contains(QStringLiteral("result_len")))
                td[QStringLiteral("result_len")] = custom.value(QStringLiteral("result_len"));
            if (custom.contains(QStringLiteral("results")))
                td[QStringLiteral("results")] = custom.value(QStringLiteral("results"));
            if (custom.contains(QStringLiteral("scanned")))
                td[QStringLiteral("scanned")] = custom.value(QStringLiteral("scanned"));
            if (custom.contains(QStringLiteral("total")))
                td[QStringLiteral("total")] = custom.value(QStringLiteral("total"));
            if (custom.contains(QStringLiteral("matches")))
                td[QStringLiteral("matches")] = custom.value(QStringLiteral("matches"));
            if (custom.contains(QStringLiteral("typed")))
                td[QStringLiteral("typed")] = custom.value(QStringLiteral("typed"));
            if (custom.contains(QStringLiteral("exit_code")))
                td[QStringLiteral("exit_code")] = custom.value(QStringLiteral("exit_code"));
            if (custom.contains(QStringLiteral("elapsed_ms")))
                td[QStringLiteral("elapsed_ms")] = custom.value(QStringLiteral("elapsed_ms"));
            if (custom.contains(QStringLiteral("error")))
                td[QStringLiteral("error")] = custom.value(QStringLiteral("error"));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_tool_progress"), td);

        } else if (topType == QStringLiteral("shell_output")) {
            // Shell 实时输出流
            QJsonObject so;
            so[QStringLiteral("stream")] = custom.value(QStringLiteral("stream"));
            so[QStringLiteral("line")] = custom.value(QStringLiteral("line"));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_shell_output"), so);

        } else if (topType == QStringLiteral("mode_stage")) {
            // Mode 子图阶段
            QJsonObject md;
            md[QStringLiteral("mode")] = custom.value(QStringLiteral("mode"));
            md[QStringLiteral("stage")] = custom.value(QStringLiteral("stage"));
            if (custom.contains(QStringLiteral("task")))
                md[QStringLiteral("task")] = custom.value(QStringLiteral("task"));
            if (custom.contains(QStringLiteral("subtasks")))
                md[QStringLiteral("subtasks")] = custom.value(QStringLiteral("subtasks"));
            if (custom.contains(QStringLiteral("experts")))
                md[QStringLiteral("experts")] = custom.value(QStringLiteral("experts"));
            if (custom.contains(QStringLiteral("iteration")))
                md[QStringLiteral("iteration")] = custom.value(QStringLiteral("iteration"));
            if (custom.contains(QStringLiteral("tool")))
                md[QStringLiteral("tool")] = custom.value(QStringLiteral("tool"));
            if (custom.contains(QStringLiteral("step")))
                md[QStringLiteral("step")] = custom.value(QStringLiteral("step"));
            if (custom.contains(QStringLiteral("summary_len")))
                md[QStringLiteral("summary_len")] = custom.value(QStringLiteral("summary_len"));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_mode_stage"), md);

        } else if (topType == QStringLiteral("query:stage") || topType == QStringLiteral("query:result")) {
            // RAG 查询阶段 / 结果摘要
            // 复用 agent_state_update 信号让前端展示
            QJsonObject qd;
            qd[QStringLiteral("node")] = topType;
            qd[QStringLiteral("updates")] = custom;
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_state_update"), qd);

        } else if (topType == QStringLiteral("ingest:stage")) {
            // RAG 摄入阶段
            QJsonObject id;
            id[QStringLiteral("node")] = QStringLiteral("rag_ingest");
            id[QStringLiteral("updates")] = custom;
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_ingest_progress"), id);

        } else if (topType == QStringLiteral("ingest:chunk_progress")) {
            // RAG 嵌入进度
            QJsonObject ip;
            ip[QStringLiteral("current")] = custom.value(QStringLiteral("current"));
            ip[QStringLiteral("total")] = custom.value(QStringLiteral("total"));
            ip[QStringLiteral("progress_pct")] = custom.value(QStringLiteral("progress_pct"));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_ingest_progress"), ip);

        } else if (topType == QStringLiteral("ingest:error")) {
            // RAG 摄入错误
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_ingest_error"), custom);

        } else if (topType == QStringLiteral("retrieval")) {
            // 工具检索缓存
            QJsonObject rd;
            rd[QStringLiteral("cache")] = custom.value(QStringLiteral("cache"));
            rd[QStringLiteral("tool_count")] = custom.value(QStringLiteral("tool_count"));
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_retrieval"), rd);

        } else if (topType == QStringLiteral("validation")) {
            // 参数校验
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_validation"), custom);

        } else if (topType == QStringLiteral("recovery")) {
            // 错误恢复（重试/反思）
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_recovery"), custom);

        } else if (topType == QStringLiteral("sandbox")) {
            // 沙箱决策
            if (m_dataCenter)
                emit m_dataCenter->agentEvent(
                    QStringLiteral("agent_sandbox"), custom);
        }
        return;
    }

    // ── error ─────────────────────────────────────────────
    if (eventType == QStringLiteral("error")) {
        if (m_dataCenter)
            emit m_dataCenter->chatError(data);
        return;
    }
}
