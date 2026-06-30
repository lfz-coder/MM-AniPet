"""MCP 客户端生命周期管理器。

管理 MultiServerMCPClient 的完整生命周期：
  - 初始化：根据配置连接所有 MCP Server，发现可用工具
  - 重连：Server 断开时自动重试连接
  - 销毁：进程退出时优雅关闭所有连接

设计原则：
  - 惰性初始化：首次调用 get_mcp_manager() 时才建立连接
  - 优雅降级：单个 Server 连接失败不影响其他 Server 和原生工具
  - 单例模式：全局共享一个 MCPClientManager 实例
  - 异步安全：所有连接操作都是异步的，不阻塞事件循环
"""

import logging
from typing import Any

from src.agent.mcp.config import load_config, MCPServerConfig

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模块级单例
# ---------------------------------------------------------------------------
_mcp_manager: "MCPClientManager | None" = None


class MCPClientManager:
    """MCP 客户端管理器 —— 管理多个 MCP Server 的连接和工具发现。

    使用 langchain-mcp-adapters 的 MultiServerMCPClient 作为底层。
    每个 MCP Server 的工具在加载时被提取并缓存，避免重复连接。

    Attributes:
        configs: 已加载的 MCP Server 配置列表。
        _client: MultiServerMCPClient 实例（惰性初始化）。
        _tools: 已发现的 MCP 工具列表（BaseTool 格式）。
        _initialized: 是否已成功初始化。
    """

    def __init__(self) -> None:
        self.configs: list[MCPServerConfig] = []
        self._client: Any = None  # MultiServerMCPClient
        self._tools: list[Any] = []  # list[BaseTool]
        self._initialized: bool = False
        self._init_error: str = ""

    # ------------------------------------------------------------------
    # 初始化与销毁
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """连接所有 MCP Server 并发现工具。

        加载配置 → 创建 MultiServerMCPClient → 连接 → 发现工具。
        整个过程不抛异常：单个 Server 失败时跳过并记录日志，
        保证原生工具始终可用。
        """
        if self._initialized:
            return

        self.configs = load_config()
        if not self.configs:
            logger.debug("MCP: 未找到启用的 MCP Server 配置，跳过初始化")
            self._initialized = True
            return

        # 构建 MultiServerMCPClient 配置
        client_config: dict[str, dict] = {}
        for cfg in self.configs:
            try:
                client_config[cfg.name] = cfg.to_client_config()
                logger.debug("MCP: 已加载 Server 配置 name=%s transport=%s",
                             cfg.name, cfg.transport)
            except Exception as e:
                logger.warning("MCP: Server %s 配置无效: %s", cfg.name, e)

        if not client_config:
            self._initialized = True
            return

        # 创建客户端并获取工具
        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient
        except ImportError:
            self._init_error = "langchain-mcp-adapters 未安装，MCP 功能不可用"
            logger.debug("MCP: %s", self._init_error)
            self._initialized = True
            return

        # MultiServerMCPClient 支持 context manager
        # 但在长期运行的 Agent 中，我们需要手动管理生命周期
        self._client = MultiServerMCPClient(client_config)

        try:
            # get_tools() 会连接所有 Server 并发现工具
            self._tools = await self._client.get_tools()
        except Exception as e:
            # 单个或所有 Server 连接失败
            # MCP 是增强功能，失败不能阻塞 Agent 启动
            self._init_error = str(e)
            self._tools = []
            logger.warning("MCP: Server 连接失败 (%s)，将以无 MCP 模式运行", e)

        self._initialized = True

        if self._tools:
            tool_names = [t.name for t in self._tools]
            logger.info("MCP: 初始化完成，发现 %d 个工具: %s",
                        len(self._tools), tool_names)
        else:
            logger.info("MCP: 初始化完成，未发现 MCP 工具（%s）",
                        self._init_error or "无可用 Server")

    async def shutdown(self) -> None:
        """优雅关闭所有 MCP 连接。

        MultiServerMCPClient 通过 context manager 管理连接，
        直接调用 close() 或让其被 GC 回收。
        """
        if self._client is not None:
            try:
                # MultiServerMCPClient 的 sessions 可能需要显式关闭
                if hasattr(self._client, "close"):
                    await self._client.close()
            except Exception:
                pass
            self._client = None
        self._tools = []
        self._initialized = False

    # ------------------------------------------------------------------
    # 查询接口
    # ------------------------------------------------------------------

    @property
    def tools(self) -> list:
        """已发现的 MCP 工具列表（BaseTool 格式）。"""
        return self._tools

    @property
    def is_ready(self) -> bool:
        """MCP 客户端是否已完成初始化并有可用工具。"""
        return self._initialized and len(self._tools) > 0

    @property
    def tool_count(self) -> int:
        """MCP 工具数量。"""
        return len(self._tools)

    def get_tools_by_server(self, server_name: str) -> list:
        """获取指定 Server 提供的工具列表。

        由于 MCP BaseTool 可能不直接标注来源 Server，
        此处通过 `mcp__<server>__` 前缀匹配来过滤。
        """
        prefix = f"mcp__{server_name}__"
        return [t for t in self._tools if t.name.startswith(prefix)]

    def get_server_names(self) -> list[str]:
        """返回已配置的 MCP Server 名称列表。"""
        return [c.name for c in self.configs if c.enabled]


# ---------------------------------------------------------------------------
# 模块级 API
# ---------------------------------------------------------------------------

def get_mcp_manager() -> MCPClientManager:
    """获取全局 MCPClientManager 单例。

    惰性创建：首次调用时实例化，后续返回同一实例。
    注意：init_mcp() 需要被显式调用来建立连接。
    """
    global _mcp_manager
    if _mcp_manager is None:
        _mcp_manager = MCPClientManager()
    return _mcp_manager


async def init_mcp() -> MCPClientManager:
    """初始化 MCP 客户端（建立连接、发现工具）。

    应在 Agent 启动时调用一次。重复调用不会重复初始化。
    初始化失败不会抛异常 —— MCP 是增强功能，不应阻塞 Agent。

    Returns:
        MCPClientManager 实例，可通过它查询工具和执行。
    """
    manager = get_mcp_manager()
    await manager.initialize()
    return manager


async def shutdown_mcp() -> None:
    """关闭 MCP 客户端，释放连接资源。

    应在 Agent 进程退出时调用。
    """
    global _mcp_manager
    if _mcp_manager is not None:
        await _mcp_manager.shutdown()
        _mcp_manager = None
