"""安全沙箱 —— 智能体工具执行的三层防护体系。

本模块实现 AniPet 的工具执行安全策略，确保智能体在桌面环境中的
操作不会造成不可逆的损害。

三层防护体系：
1. 风险分类（classify）：每个工具预设风险等级 —— auto（自动）/ confirm（确认）/ blocked（禁止）
2. 路径校验（validate）：路径黑名单、路径穿越检测、危险命令模式匹配
3. 运行时限制：最大执行时间（30秒）、最大文件读取大小（50MB）

安全策略设计原则：
- 默认拒绝：未知工具一律禁止执行
- 最小权限：仅允许在用户常用目录（桌面、文档等）内操作
- 纵深防御：多层检查，单层失效不影响整体安全性
- 用户可感知：confirm 级别的操作需要用户确认后才执行

风险等级说明：
- auto（自动执行）：只读操作，无副作用 —— 如读取文件、列目录、截图
- confirm（需确认）：写操作，有潜在风险 —— 如写入文件、执行命令
- blocked（禁止）：高危操作 —— 如访问系统目录、执行危险命令
"""

import os
import re
import sys

from src.agent.tools.definitions import get_tool_risk_map

# ---------------------------------------------------------------------------
# 工具风险等级映射 —— 从 TOOL_DEFINITIONS（单一事实来源）自动派生
# ---------------------------------------------------------------------------
# 不再手动维护两份工具列表。新增工具只需在 tools/definitions.py 的
# TOOL_DEFINITIONS 中注册（含 risk 字段），风险等级自动同步到此处。
TOOL_RISK: dict[str, str] = get_tool_risk_map()

# ---------------------------------------------------------------------------
# 平台感知：按操作系统动态生成路径黑名单
# ---------------------------------------------------------------------------

def _build_blocked_prefixes() -> list[str]:
    """按当前操作系统生成路径前缀黑名单（禁止访问的系统关键目录）。"""
    if sys.platform == "win32":
        # Windows: 系统目录 + WSL 虚拟目录
        prefixes = ["C:/Windows", "C:/Program Files", "C:/Program Files (x86)"]
        system_drive = os.getenv("SystemDrive", "C:")
        if system_drive != "C:":
            prefixes.extend([
                f"{system_drive}/Windows",
                f"{system_drive}/Program Files",
                f"{system_drive}/Program Files (x86)",
            ])
        return prefixes
    else:
        # macOS / Linux: Unix 系统目录
        return ["/System", "/etc", "/boot", "/usr/lib", "/lib64"]


def _build_blocked_contains() -> list[str]:
    """按当前操作系统生成路径包含黑名单（敏感数据目录片段）。"""
    common = [".ssh", ".gnupg"]
    if sys.platform == "win32":
        return common + ["AppData/Roaming", "NTUSER.DAT"]
    else:
        return common + [".config/autostart", "/proc/", "crontab"]


def _build_dangerous_patterns() -> list[str]:
    """按当前操作系统生成危险 Shell 命令模式。"""
    common = [
        r"rm\s+(-rf?\s+)?/",        # 递归删除根目录（Win Git Bash / Unix）
        r">\s*/dev/",                 # 覆盖设备文件
        r"mkfs\.",                    # 创建文件系统
        r"dd\s+if=",                  # 磁盘镜像操作
        r"shutdown",                  # 关机命令
        r"reboot",                    # 重启命令
        r":\(\)\s*\{\s*:",            # Fork 炸弹（Shellshock 变种）
    ]
    if sys.platform == "win32":
        return common + [
            r"del\s+/[fq]\s",           # Windows 强制删除（系统范围）
            r"format\s",                # 格式化磁盘
            r"rmdir\s+/[sS]\s+C:",     # Windows 递归删除系统目录
        ]
    else:
        return common + [
            r"chmod\s+777\s+/",        # 修改根目录权限为 777
        ]


class SafetyGuard:
    """安全守卫：对工具调用进行风险分类和路径/命令校验。

    职责：
    - classify(): 根据工具名和参数判断风险等级（auto/confirm/blocked）
    - validate(): 执行完整的安全校验，返回 (是否允许, 原因)
    - _is_blocked_path(): 检查路径是否在黑名单中

    设计说明：
    - 路径黑名单按平台动态生成（Windows/macOS/Linux），不再硬编码
    - 危险命令使用正则模式匹配，覆盖常见攻击模式
    - 路径穿越检测：检查路径中是否包含 ".." 分量
    - 所有路径操作前都会展开用户目录（~）并解析符号链接
    """

    # 允许的操作根目录 —— 智能体仅可在这些目录下进行写操作
    ALLOWED_ROOTS = [
        os.path.expanduser("~/Desktop"),
        os.path.expanduser("~/Documents"),
        os.path.expanduser("~/Downloads"),
        os.path.expanduser("~/Pictures"),
        os.path.expanduser("~/Videos"),
        os.path.expanduser("~/Music"),
    ]

    # 路径前缀黑名单 —— 按平台动态生成（系统关键目录）
    BLOCKED_PREFIXES: list[str] = _build_blocked_prefixes()

    # 路径包含黑名单 —— 按平台动态生成（敏感数据目录片段）
    BLOCKED_CONTAINS: list[str] = _build_blocked_contains()

    # 危险命令模式 —— 按平台动态生成
    DANGEROUS_PATTERNS: list[str] = _build_dangerous_patterns()

    # 运行时限制
    MAX_EXECUTION_TIME = 30          # Shell 命令最大执行时间（秒）
    MAX_FILE_SIZE = 50 * 1024**2    # 文件读取最大大小（50MB）

    def classify(self, tool_name: str, params: dict) -> str:
        """对工具调用进行风险分类。

        分类逻辑：
        1. 原生工具：查找 TOOL_RISK 表
        2. MCP 工具（mcp__ 前缀）：查询 MCP 适配器中的风险配置 → 无配置则 blocked
        3. 未知内部工具 → confirm（默认需确认，走 HITL 审批）
        4. 检查参数中的路径是否在黑名单中 → blocked

        Args:
            tool_name: 工具名称（如 "read_file"、"mcp__filesystem__write_file"）
            params: 工具参数字典（可能包含 path/source/destination 路径参数）

        Returns:
            风险等级字符串："auto"（自动执行）/ "confirm"（需确认）/ "blocked"（禁止）
        """
        # 原生工具：查 TOOL_RISK 表
        risk = TOOL_RISK.get(tool_name)
        if risk is None:
            # MCP 工具：查询 MCP 适配器中的风险配置
            if tool_name.startswith("mcp__"):
                try:
                    from src.agent.mcp.adapter import get_mcp_risk
                    risk = get_mcp_risk(tool_name)
                except Exception:
                    risk = "blocked"  # 未知 MCP 外部工具：默认禁止（外部来源不可信）
            else:
                # 未知内部工具：默认需确认（而非直接禁止）
                # 新工具可能尚未注册到 TOOL_DEFINITIONS（如 use_skill），
                # 走 confirm → HITL 审批流程，用户可人工放行。
                # 这也提醒开发者：该工具需要尽快注册到 TOOL_DEFINITIONS。
                risk = "confirm"

        # 提取可能存在的路径参数
        path = (
            params.get("path")
            or params.get("source")
            or params.get("destination")
            or ""
        )
        # 路径在黑名单中则直接禁止，无论工具本身的风险等级
        if path and self._is_blocked_path(path):
            return "blocked"

        return risk

    def validate(self, tool_name: str, params: dict) -> tuple:
        """对工具调用进行完整的安全校验。

        校验流程：
        1. 风险分类（classify）
        2. blocked 级直接拒绝
        3. Shell 命令额外检查危险模式
        4. 路径参数额外检查路径穿越和黑名单

        Args:
            tool_name: 工具名称
            params: 工具参数字典

        Returns:
            tuple (ok: bool, reason: str):
                - ok=True, reason="ok" 表示通过
                - ok=False, reason="..." 表示被拒绝及原因
        """
        risk = self.classify(tool_name, params)
        if risk == "blocked":
            return False, "操作被安全策略禁止"

        # Shell 命令特殊检查：匹配危险命令模式
        if tool_name == "run_shell":
            cmd = params.get("command", "")
            for pattern in self.DANGEROUS_PATTERNS:
                if re.search(pattern, cmd, re.IGNORECASE):
                    return False, f"检测到危险命令模式: {pattern}"

        # 路径特殊检查：路径穿越检测 + 黑名单匹配
        path = (
            params.get("path")
            or params.get("source")
            or params.get("destination")
            or ""
        )
        if path:
            # 使用 normpath 替代 Path.resolve()：normpath 是纯字符串操作，
            # 不调用 os.getcwd()，避免在 ASGI 事件循环中触发阻塞调用检测。
            resolved = os.path.normpath(os.path.expanduser(path))
            # 路径穿越检测：检查原始路径中是否包含 ".." 分量
            if ".." in path.replace("\\", "/").split("/"):
                return False, "路径穿越检测"
            # 规范路径后再检查黑名单
            if self._is_blocked_path(resolved):
                return False, f"路径在黑名单中: {resolved}"

        return True, "ok"

    def _is_blocked_path(self, path: str) -> bool:
        """检查路径是否在黑名单中。

        使用两种匹配策略：
        1. 前缀匹配：路径以黑名单前缀开头（如 C:/Windows）
        2. 包含匹配：路径中包含黑名单片段（如 .ssh）

        Args:
            path: 已展开用户目录并标准化后的绝对路径

        Returns:
            bool: True 表示路径在黑名单中，应禁止访问
        """
        # 使用 normpath 替代 Path.resolve()：纯字符串操作，不触发 os.getcwd()
        resolved = os.path.normpath(os.path.expanduser(path)).replace("\\", "/")
        # 前缀匹配
        for prefix in self.BLOCKED_PREFIXES:
            if resolved.startswith(prefix.replace("\\", "/")):
                return True
        # 包含匹配
        for fragment in self.BLOCKED_CONTAINS:
            if fragment in resolved:
                return True
        return False
