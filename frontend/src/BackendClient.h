/**
 * @file    BackendClient.h
 * @brief   后端 HTTP/WebSocket 通信客户端（单例）
 * @details
 * 封装与 Python 后端的全部通信：
 * - REST API 调用（配置获取/更新、状态轮询、聊天发送、Agent 任务）
 * - WebSocket 长连接（接收流式 token、广播、Agent 事件）
 * - 断线自动重连（指数退避策略）
 * @author  AniPet Team
 * @date    2025
 */

#pragma once

#include <QObject>
#include <QWebSocket>
#include <QNetworkAccessManager>
#include <QTimer>
#include <QJsonObject>
#include <QNetworkReply>

/**
 * @class BackendClient
 * @brief 后端通信客户端（单例模式）
 *
 * 提供与后端 Python 服务的 HTTP + WebSocket 双通道通信。
 * WebSocket 用于实时推送（聊天流式输出、广播、Agent 事件），
 * HTTP 用于请求-响应模式的 API 调用。
 */
class BackendClient : public QObject
{
    Q_OBJECT

public:
    /// 获取单例实例
    static BackendClient *instance();

    /// 设置后端基础 URL（如 http://127.0.0.1:51910）
    void setBaseUrl(const QString &url);
    /// 建立 WebSocket 连接
    void connectToServer();
    /// 断开连接（含优雅关闭通知）
    void disconnectFromServer();

    // —— HTTP API ———————————————————————————————————————————
    void fetchConfig();                                 ///< 获取完整配置
    void updateConfig(const QJsonObject &changes);      ///< 更新配置
    void fetchNextStatus();                             ///< 获取下一条广播
    void markStatusDone(const QString &phrase);         ///< 标记广播已展示
    void checkHealth();                                 ///< 健康检查
    void sendChatMessage(const QString &message);       ///< 发送聊天消息

    /// 是否已建立 WebSocket 连接
    bool isConnected() const;
    /// 获取内部 HTTP 访问管理器
    QNetworkAccessManager *nam() { return &m_http; }

signals:
    void connected();                                   ///< WebSocket 已连接
    void disconnected();                                ///< WebSocket 已断开
    void healthOk();                                    ///< 健康检查通过
    void healthFailed();                                ///< 健康检查失败
    void configReceived(const QJsonObject &config);     ///< 收到配置
    void statusReceived(const QString &phrase);         ///< 收到广播短语
    void chatTokenReceived(const QString &token);       ///< 收到流式 token
    void chatDone(const QString &fullText);             ///< 聊天回复完成
    void chatError(const QString &error);               ///< 聊天请求出错
    void greetingReceived(const QString &greeting);     ///< 收到欢迎语
    void broadcastReceived(const QString &phrase);      ///< 收到广播
    void errorOccurred(const QString &message);         ///< 发生错误
    void agentEvent(const QString &type, const QJsonObject &data);  ///< Agent 事件

private slots:
    void onWsConnected();
    void onWsDisconnected();
    void onWsTextMessage(const QString &message);
    void onWsError(QAbstractSocket::SocketError error);
    void attemptReconnect();

private:
    explicit BackendClient(QObject *parent = nullptr);
    static BackendClient *s_instance;   ///< 单例指针

    QWebSocket m_ws;                    ///< WebSocket 连接
    QNetworkAccessManager m_http;       ///< HTTP 客户端
    QString m_baseUrl;                  ///< 后端基础 URL
    QTimer m_reconnectTimer;            ///< 重连定时器
    int m_reconnectDelay = 1;           ///< 当前重连延迟（秒，指数增长）
    bool m_intentionalClose = false;    ///< 是否为主动断开

    /// 发送 HTTP GET 请求
    QNetworkReply *get(const QString &path);
    /// 发送 HTTP POST 请求
    QNetworkReply *post(const QString &path, const QJsonObject &body);
    /// 发送 HTTP PUT 请求
    QNetworkReply *put(const QString &path, const QJsonObject &body);

    /// 根据 HTTP baseUrl 推导 WebSocket URL
    QString wsUrl() const;
};
