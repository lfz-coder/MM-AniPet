"""安全沙箱子包 —— 统一的安全策略、沙箱执行和审计。

本包提供三项核心抽象：

1. ToolCapability（capabilities.py）
   —— 每个工具声明它「需要什么能力」（文件系统 / 网络 / Shell / 桌面控制）
   —— 替代分散的 auto/confirm/blocked 风险等级
   —— 新增工具只需添加一行声明

2. FilesystemSandbox + NetworkSandbox（fs_sandbox.py + net_sandbox.py）
   —— 两阶段路径校验：快速预检（middleware）→ 真实路径解析（tool 内 thread pool）
   —— URL SSRF 防护：拒绝私有 IP / 云 metadata 端点
   —— 危险 Shell 命令模式检测

3. AuditLogger（audit.py）
   —— 记录所有安全决策
   —— 支持按会话查询 + 异常模式检测

使用方式：
    from src.agent.sandbox import (
        get_capability, fs_sandbox, net_sandbox, auditor,
    )
"""

from src.agent.sandbox.capabilities import (
    FsAccess,
    NetAccess,
    ShellAccess,
    ToolCapability,
    TOOL_CAPABILITIES,
    MCP_DEFAULT_CAPABILITY,
    get_capability,
    get_path_params,
    get_shell_params,
    get_url_params,
)

from src.agent.sandbox.fs_sandbox import (
    FilesystemSandbox,
    SandboxResult,
    fs_sandbox,
)

from src.agent.sandbox.net_sandbox import (
    NetworkSandbox,
    UrlValidationResult,
    net_sandbox,
)

from src.agent.sandbox.audit import (
    AuditLogger,
    AuditRecord,
    auditor,
)

__all__ = [
    # capabilities
    "FsAccess",
    "NetAccess",
    "ShellAccess",
    "ToolCapability",
    "TOOL_CAPABILITIES",
    "MCP_DEFAULT_CAPABILITY",
    "get_capability",
    "get_path_params",
    "get_shell_params",
    "get_url_params",
    # fs_sandbox
    "FilesystemSandbox",
    "SandboxResult",
    "fs_sandbox",
    # net_sandbox
    "NetworkSandbox",
    "UrlValidationResult",
    "net_sandbox",
    # audit
    "AuditLogger",
    "AuditRecord",
    "auditor",
]
