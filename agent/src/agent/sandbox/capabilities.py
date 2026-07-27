"""工具能力声明模型 —— 安全策略的单一事实来源。

设计理念：
  替代分散在 6 个文件中的 auto/confirm/blocked 风险等级和路径检查逻辑。
  每个工具声明它「需要什么能力」而非「属于哪个风险等级」，
  安全中间件根据能力声明统一执行对应的沙箱策略。

  新增工具只需在此文件添加一行声明 —— 无需修改中间件、无需改黑名单、
  无需在各处同步风险等级。

能力枚举：
  FsAccess:   文件系统访问级别（NONE → READ → LIST → WRITE）
  NetAccess:  网络访问级别（NONE → SEARCH → FETCH）
  ShellAccess: Shell 执行模式（NONE → RESTRICTED → FULL）

使用方式：
    from src.agent.sandbox.capabilities import get_capability, ToolCapability

    cap = get_capability("read_file")
    if cap.fs >= FsAccess.READ:
        ...  # 允许文件读取
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Optional


# =============================================================================
# 能力枚举
# =============================================================================


class FsAccess(enum.IntEnum):
    """文件系统访问级别（递增，高级别包含低级别的权限）。

    NONE:  禁止任何文件系统操作
    READ:  允许读取用户目录中的文件（受路径白名单约束）
    LIST:  允许列出目录内容（含递归）
    WRITE: 允许创建/写入/移动/删除文件（仅限用户目录，受路径白名单约束）
    """

    NONE = 0
    READ = 1
    LIST = 2
    WRITE = 3


class NetAccess(enum.IntEnum):
    """网络访问级别（递增）。

    NONE:   禁止任何网络操作
    SEARCH: 允许通过搜索引擎查询（DuckDuckGo 匿名搜索）
    FETCH:  允许抓取指定 URL 内容（受 SSRF 防护约束）
    """

    NONE = 0
    SEARCH = 1
    FETCH = 2


class ShellAccess(enum.IntEnum):
    """Shell 执行模式。

    NONE:       禁止执行 Shell 命令
    RESTRICTED: 允许执行命令，但需经危险模式正则检测
    FULL:       允许执行任意命令（如用户显式授权的系统管理任务）
    """

    NONE = 0
    RESTRICTED = 1
    FULL = 2


# =============================================================================
# ToolCapability —— 工具能力声明
# =============================================================================


@dataclass(frozen=True)
class ToolCapability:
    """单个工具的能力声明。

    安全中间件（SandboxMiddleware）在执行工具前读取此声明，
    自动应用对应的沙箱策略。不再需要分散的风险等级和路径检查。

    Attributes:
        fs: 文件系统访问级别
        net: 网络访问级别
        shell: Shell 执行模式
        desktop: 是否允许桌面控制（截图/键盘/鼠标）
        system: 是否允许系统操作（剪贴板/应用启动/窗口查找）
        max_write_bytes: 单次写入最大字节数（0 = 禁止写入）
        requires_approval: 执行前是否需要用户确认（默认 True）
        auto_approve: 是否需要用户确认（默认 True）
        path_params: 包含文件路径的参数名列表（用于自动提取和校验）
        shell_params: 包含 Shell 命令的参数名列表
        url_params: 包含 URL 的参数名列表
    """

    fs: FsAccess = FsAccess.NONE
    net: NetAccess = NetAccess.NONE
    shell: ShellAccess = ShellAccess.NONE
    desktop: bool = False
    system: bool = False
    max_write_bytes: int = 0
    requires_approval: bool = True

    # 参数级标注 —— 告诉安全中间件哪些参数包含受控资源
    path_params: tuple[str, ...] = ()
    shell_params: tuple[str, ...] = ()
    url_params: tuple[str, ...] = ()


# =============================================================================
# 工具能力映射表 —— 所有工具的唯一能力声明
# =============================================================================

TOOL_CAPABILITIES: dict[str, ToolCapability] = {
    # ------------------------------------------------------------------
    # 知识库检索类（rag）
    # ------------------------------------------------------------------
    "search_knowledge_base": ToolCapability(
        fs=FsAccess.READ,
        requires_approval=False,
    ),

    # ------------------------------------------------------------------
    # 文件操作类（files）—— 7 个工具
    # ------------------------------------------------------------------
    "read_file": ToolCapability(
        fs=FsAccess.READ,
        requires_approval=False,
        path_params=("path",),
    ),
    "write_file": ToolCapability(
        fs=FsAccess.WRITE,
        max_write_bytes=50 * 1024**2,  # 50MB 上限
        path_params=("path",),
    ),
    "create_directory": ToolCapability(
        fs=FsAccess.WRITE,
        path_params=("path",),
    ),
    "list_directory": ToolCapability(
        fs=FsAccess.LIST,
        requires_approval=False,
        path_params=("path",),
    ),
    "search_files": ToolCapability(
        fs=FsAccess.READ,
        requires_approval=False,
        path_params=("directory",),  # ← 修复参数名盲区
    ),
    "move_file": ToolCapability(
        fs=FsAccess.WRITE,
        path_params=("source", "destination"),
    ),
    "delete_file": ToolCapability(
        fs=FsAccess.WRITE,
        path_params=("path",),
    ),

    # ------------------------------------------------------------------
    # Shell 命令执行类（shell）—— 1 个工具
    # ------------------------------------------------------------------
    "run_shell": ToolCapability(
        fs=FsAccess.WRITE,
        shell=ShellAccess.RESTRICTED,
        path_params=("cwd",),          # ← 修复 cwd 参数盲区
        shell_params=("command",),
    ),

    # ------------------------------------------------------------------
    # 桌面自动化类（desktop）—— 3 个工具
    # ------------------------------------------------------------------
    "screenshot": ToolCapability(
        desktop=True,
        requires_approval=False,
    ),
    "keyboard_type": ToolCapability(
        desktop=True,
    ),
    "mouse_click": ToolCapability(
        desktop=True,
    ),

    # ------------------------------------------------------------------
    # 系统操作类（system）—— 5 个工具
    # ------------------------------------------------------------------
    "get_system_info": ToolCapability(
        system=True,
        requires_approval=False,
    ),
    "read_clipboard": ToolCapability(
        system=True,
        requires_approval=False,
    ),
    "write_clipboard": ToolCapability(
        system=True,
    ),
    "open_application": ToolCapability(
        system=True,
        shell=ShellAccess.RESTRICTED,  # ← 修复 shell=True 绕过
        shell_params=("name",),
    ),
    "find_window": ToolCapability(
        system=True,
        requires_approval=False,
    ),

    # ------------------------------------------------------------------
    # 网络操作类（web）—— 2 个工具
    # ------------------------------------------------------------------
    "web_search": ToolCapability(
        net=NetAccess.SEARCH,
    ),
    "web_fetch": ToolCapability(
        net=NetAccess.FETCH,
        url_params=("url",),
    ),

    # ------------------------------------------------------------------
    # 子图包装工具（subgraph）—— 5 个工具
    # ------------------------------------------------------------------
    "query_knowledge_base": ToolCapability(
        fs=FsAccess.READ,
        requires_approval=False,
    ),
    "ingest_documents": ToolCapability(
        fs=FsAccess.READ,             # 读取文档 → 摄入知识库
        path_params=("paths",),       # ← 修复列表参数盲区（多个文件路径）
    ),
    "execute_orchestrated_task": ToolCapability(
        fs=FsAccess.WRITE,
        shell=ShellAccess.RESTRICTED,
    ),
    "execute_supervised_task": ToolCapability(
        fs=FsAccess.WRITE,
        shell=ShellAccess.RESTRICTED,
    ),
    "execute_reflective_task": ToolCapability(
        fs=FsAccess.WRITE,
        shell=ShellAccess.RESTRICTED,
    ),

    # ------------------------------------------------------------------
    # MCP 管理工具
    # ------------------------------------------------------------------
    "reload_mcp_tools": ToolCapability(
        system=True,
    ),

    # ------------------------------------------------------------------
    # Skill 管理工具
    # ------------------------------------------------------------------
    "use_skill": ToolCapability(
        requires_approval=False,
    ),
}

# MCP 工具默认能力 —— 外部工具保守策略，默认需要确认
MCP_DEFAULT_CAPABILITY = ToolCapability(
    fs=FsAccess.READ,
    net=NetAccess.FETCH,
    shell=ShellAccess.RESTRICTED,
    requires_approval=True,
)


# =============================================================================
# 公共 API
# =============================================================================

def get_capability(tool_name: str) -> Optional[ToolCapability]:
    """获取指定工具的能力声明。

    查找优先级：
      1. TOOL_CAPABILITIES 映射表（原生 + 子图工具）
      2. MCP 工具（mcp__ 前缀）→ 返回 MCP_DEFAULT_CAPABILITY
      3. 未知工具 → 返回 None（调用方应拒绝执行）

    Args:
        tool_name: 工具名称（如 "read_file"、"mcp__filesystem__read"）

    Returns:
        ToolCapability | None: 能力声明，未知工具返回 None
    """
    cap = TOOL_CAPABILITIES.get(tool_name)
    if cap is not None:
        return cap
    if tool_name.startswith("mcp__"):
        return MCP_DEFAULT_CAPABILITY
    return None


def get_path_params(tool_name: str) -> tuple[str, ...]:
    """获取指定工具中包含文件路径的参数名列表。

    用于安全中间件自动提取并校验路径参数。

    Args:
        tool_name: 工具名称

    Returns:
        tuple[str, ...]: 路径参数名元组
    """
    cap = TOOL_CAPABILITIES.get(tool_name)
    if cap is None:
        return ()
    return cap.path_params


def get_shell_params(tool_name: str) -> tuple[str, ...]:
    """获取指定工具中包含 Shell 命令的参数名列表。"""
    cap = TOOL_CAPABILITIES.get(tool_name)
    if cap is None:
        return ()
    return cap.shell_params


def get_url_params(tool_name: str) -> tuple[str, ...]:
    """获取指定工具中包含 URL 的参数名列表。"""
    cap = TOOL_CAPABILITIES.get(tool_name)
    if cap is None:
        return ()
    return cap.url_params


def get_all_known_tools() -> list[str]:
    """返回所有已知工具的名称列表（用于审计和调试）。"""
    return list(TOOL_CAPABILITIES.keys())
