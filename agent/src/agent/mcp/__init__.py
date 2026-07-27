"""MCP 集成模块 —— 动态工具发现与联合注册。

本模块将 Model Context Protocol (MCP) 工具接入 AniPet 的工具体系，
使 Agent 能够自动发现和使用外部 MCP Server 提供的工具。

核心能力：
  - 声明式配置：通过 mcp_servers.json 配置 MCP Server，无需改代码
  - 动态发现：启动时自动连接 MCP Server 并发现可用工具
  - 安全适配：MCP 工具纳入三级安全沙箱，默认 confirm 级别
  - 命名空间隔离：MCP 工具以 `mcp__<server>__<tool>` 格式命名，避免冲突
  - 优雅降级：MCP Server 不可用时只跳过对应工具，不影响原生工具

架构：
  mcp/
  ├── __init__.py    # 导出 init_mcp, get_mcp_schemas, get_mcp_executor
  ├── config.py      # 加载 + 校验 mcp_servers.json
  ├── client.py      # MultiServerMCPClient 生命周期管理（连接/重连/销毁）
  └── adapter.py     # MCP BaseTool → AniPet schema + executor 适配

集成方式（非侵入）：
  原生工具（17个）──┐
                    ├── tools/collection.py::get_all_tools() → 联合列表
  MCP 工具（动态）──┘

  原生执行器 ────────┐
                    ├── tools/registry.py::execute_tool()   → 联合调度
  MCP 执行器 ────────┘

安全策略：
  MCP 工具默认风险等级 = "confirm"（需要用户审批）
  可在 mcp_servers.json 的 tool_risk_overrides 中逐工具覆盖
"""

from src.agent.mcp.client import (
    MCPClientManager,
    get_mcp_manager,
    init_mcp,
    shutdown_mcp,
    reset_mcp_manager,
)
from src.agent.mcp.adapter import (
    ensure_mcp_loaded,
    get_mcp_schemas,
    get_mcp_executor,
    get_mcp_risk,
    get_all_mcp_tool_names,
    get_mcp_tools,
    get_mcp_tool_by_name,
    reset_mcp_caches,
    reinitialize_mcp,
)

__all__ = [
    "MCPClientManager",
    "get_mcp_manager",
    "init_mcp",
    "shutdown_mcp",
    "reset_mcp_manager",
    "ensure_mcp_loaded",
    "get_mcp_schemas",
    "get_mcp_executor",
    "get_mcp_risk",
    "get_all_mcp_tool_names",
    "get_mcp_tools",
    "get_mcp_tool_by_name",
    "reset_mcp_caches",
    "reinitialize_mcp",
]
