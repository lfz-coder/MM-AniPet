"""MCP 服务器配置加载与校验。

支持的标准 MCP Server 配置格式（兼容 Claude Desktop 的 mcpServers 格式）：

  {
    "servers": {
      "filesystem": {
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "~/Documents"],
        "env": {"KEY": "value"},              // 可选：环境变量
        "enabled": true,                       // 可选：是否启用，默认 true
        "tool_risk_overrides": {               // 可选：逐工具风险覆盖
          "read_file": "auto",
          "write_file": "confirm",
          "delete_file": "blocked"
        }
      }
    }
  }

配置优先级：
  mcp_servers.json（项目目录）> MCP_SERVERS_CONFIG 环境变量 > 内置默认
"""

import json
import os
from pathlib import Path
from typing import Any


# 默认配置路径
DEFAULT_CONFIG_FILENAME = "mcp_servers.json"

# 有效的风险等级
VALID_RISK_LEVELS = {"auto", "confirm", "blocked"}


class MCPServerConfig:
    """单个 MCP Server 的配置模型。"""

    def __init__(self, name: str, raw: dict):
        self.name = name
        self.command = raw.get("command", "")
        self.args = raw.get("args", [])
        self.env = raw.get("env", {})
        self.enabled = raw.get("enabled", True)
        self.url = raw.get("url", "")
        self.headers = raw.get("headers", {})

        # 传输类型：显式指定 > 自动推断（有 url → sse，无 url → stdio）
        # 兼容 Claude Desktop 的 "type" 字段
        explicit = raw.get("transport", "") or raw.get("type", "")
        if explicit:
            self.transport = explicit  # stdio | sse | streamable-http
        elif self.url:
            self.transport = "sse"  # 有 url 无 transport → 默认 sse
        else:
            self.transport = "stdio"

        # 工具级风险覆盖
        overrides = raw.get("tool_risk_overrides", {})
        self.tool_risk_overrides: dict[str, str] = {}
        for tool_name, risk in overrides.items():
            if risk in VALID_RISK_LEVELS:
                self.tool_risk_overrides[tool_name] = risk

    def to_client_config(self) -> dict:
        """转换为 langchain-mcp-adapters 的 MultiServerMCPClient 格式。"""
        # 规范化 transport 名称（兼容 Claude Desktop 的 "streamablehttp"）
        transport = self.transport
        if transport == "streamablehttp":
            transport = "streamable-http"

        cfg: dict = {
            "transport": transport,
        }
        if transport == "stdio":
            cfg["command"] = self.command
            cfg["args"] = self.args
        elif transport in ("sse", "streamable-http"):
            cfg["url"] = self.url
            if self.headers:
                cfg["headers"] = self.headers

        if self.env:
            cfg["env"] = self.env
        return cfg

    def is_valid(self) -> bool:
        """校验配置是否完整可用。"""
        if not self.enabled:
            return False
        if self.transport == "stdio":
            return bool(self.command)
        if self.transport in ("sse", "streamable-http", "streamablehttp"):
            return bool(self.url)
        return False


def _resolve_env_vars(value: Any) -> Any:
    """递归解析配置中的环境变量占位符 ${VAR_NAME}。

    支持字符串值中的 ${VAR} 和 $$ 转义（$$ → $）。
    """
    import re

    if isinstance(value, str):
        def replace_var(match):
            var_name = match.group(1)
            return os.environ.get(var_name, match.group(0))
        return re.sub(r"\$\{(\w+)\}", replace_var, value.replace("$$", "\x00")).replace("\x00", "$")
    if isinstance(value, list):
        return [_resolve_env_vars(v) for v in value]
    if isinstance(value, dict):
        return {k: _resolve_env_vars(v) for k, v in value.items()}
    return value


def find_config_path() -> Path | None:
    """按优先级查找 mcp_servers.json 配置文件。

    查找顺序：
      1. 环境变量 MCP_SERVERS_CONFIG 指定的路径
      2. agent/ 项目根目录下的 mcp_servers.json
      3. 当前工作目录下的 mcp_servers.json

    Returns:
        Path 对象，找不到时返回 None。
    """
    # 优先级 1：环境变量
    env_path = os.environ.get("MCP_SERVERS_CONFIG")
    if env_path:
        p = Path(env_path)
        if p.exists():
            return p

    # 优先级 2：agent 项目目录
    # src/agent/mcp/config.py → agent/ 根目录
    project_root = Path(__file__).parent.parent.parent.parent
    candidate = project_root / DEFAULT_CONFIG_FILENAME
    if candidate.exists():
        return candidate

    # 优先级 3：当前工作目录
    cwd_candidate = Path.cwd() / DEFAULT_CONFIG_FILENAME
    if cwd_candidate.exists():
        return cwd_candidate

    return None


def load_config() -> list[MCPServerConfig]:
    """加载 MCP Server 配置列表。

    从 JSON 文件加载，解析环境变量，校验后返回。
    文件不存在时返回空列表（优雅降级，不影响原生工具）。

    Returns:
        MCPServerConfig 列表（仅包含 enabled=true 且校验通过的配置）。
    """
    config_path = find_config_path()
    if config_path is None:
        return []

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []

    # 解析环境变量（在 server 配置的值中）
    raw = _resolve_env_vars(raw)

    # 兼容 Claude Desktop 格式 ("mcpServers") 和 AniPet 格式 ("servers")
    servers_raw = raw.get("mcpServers") or raw.get("servers", {})
    configs: list[MCPServerConfig] = []
    for name, server_cfg in servers_raw.items():
        cfg = MCPServerConfig(name, server_cfg)
        if cfg.is_valid():
            configs.append(cfg)

    return configs


def get_mcp_risk_overrides() -> dict[str, str]:
    """汇总所有 MCP Server 配置中的工具风险覆盖。

    以 `mcp__<server>__<tool>` 为 key，risk level 为 value。
    用于注入 safety.py 的 TOOL_RISK 表。

    Returns:
        dict: 完整的 MCP 工具风险覆盖映射表。
    """
    configs = load_config()
    overrides: dict[str, str] = {}
    for cfg in configs:
        for tool_name, risk in cfg.tool_risk_overrides.items():
            full_name = f"mcp__{cfg.name}__{tool_name}"
            overrides[full_name] = risk
    return overrides
