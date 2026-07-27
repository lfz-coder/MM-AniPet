"""文件系统沙箱 —— 白名单 + 真实路径解析，杜绝符号链接/NTFS junction 绕过。

设计理念：
  两阶段路径校验：

  Phase 1（middleware 中，同步，快速）：
    - normpath 字符串规范化
    - 前缀/包含黑名单检查
    - 捕获 95% 的违规，提前阻断（避免浪费 LLM 推理 + 用户确认）

  Phase 2（tool 内，thread pool 中，完整）：
    - Path.resolve() 解析符号链接 / NTFS junction 到真实路径
    - 用真实路径再次检查黑名单
    - 写操作额外检查白名单
    - 捕获 symlink bypass 等高级攻击

  白名单原则：
    读操作 → 用户主目录 + 系统路径黑名单排除
    写操作 → 仅限 ~/Desktop ~/Documents ~/Downloads ~/Pictures ~/Videos ~/Music

使用方式：
    from src.agent.sandbox.fs_sandbox import fs_sandbox

    # Phase 1: middleware 中快速预检
    ok, msg = fs_sandbox.quick_check("C:/Windows/System32")
    # → (False, "路径在系统黑名单中")

    # Phase 2: tool 内完整校验
    ok, msg, resolved = await fs_sandbox.validate_write("~/Desktop/note.txt", 1000)
    # → (True, "ok", Path("C:/Users/xxx/Desktop/note.txt"))
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


# =============================================================================
# 平台感知的路径黑/白名单
# =============================================================================

def _build_blocked_prefixes() -> list[str]:
    """按当前操作系统生成路径前缀黑名单（规范化为正斜杠小写格式）。"""
    if sys.platform == "win32":
        system_drive = os.getenv("SystemDrive", "C:")
        prefixes = [
            f"{system_drive}/Windows",
            f"{system_drive}/Program Files",
            f"{system_drive}/Program Files (x86)",
        ]
        # 额外 Windows 系统位置
        prefixes.extend([
            f"{system_drive}/ProgramData",
            f"{system_drive}/$Recycle.Bin",
            f"{system_drive}/System Volume Information",
        ])
        return [p.replace("\\", "/").lower() for p in prefixes]
    else:
        return [
            "/system", "/etc", "/boot", "/usr/lib", "/lib64",
            "/proc", "/sys", "/dev", "/run",
        ]


def _build_blocked_contains() -> list[str]:
    """生成路径包含黑名单（敏感数据目录片段，小写）。"""
    common = [".ssh", ".gnupg", ".aws", ".azure"]
    if sys.platform == "win32":
        return common + [
            "appdata/roaming", "ntuser.dat",
            "windows/system32", "windows/syswow64",
        ]
    else:
        return common + [
            ".config/autostart", "crontab", "/root/",
        ]


def _build_writable_roots() -> list[str]:
    """生成用户可写目录白名单（规范化为小写绝对路径）。"""
    roots = [
        os.path.expanduser("~/Desktop"),
        os.path.expanduser("~/Documents"),
        os.path.expanduser("~/Downloads"),
        os.path.expanduser("~/Pictures"),
        os.path.expanduser("~/Videos"),
        os.path.expanduser("~/Music"),
    ]
    if sys.platform == "win32":
        # Windows 额外常用目录
        home = os.path.expanduser("~")
        roots.append(os.path.join(home, "OneDrive"))
    return [os.path.normpath(r).replace("\\", "/").lower() for r in roots]


def _build_system_paths() -> set[str]:
    """启动时预解析系统关键路径的真实路径（用于 Phase 2 symlink 检测）。"""
    system_paths: set[str] = set()
    if sys.platform == "win32":
        candidates = [
            os.getenv("SystemRoot", "C:/Windows"),
            os.getenv("ProgramFiles", "C:/Program Files"),
            os.getenv("ProgramFiles(x86)", "C:/Program Files (x86)"),
            os.getenv("ProgramData", "C:/ProgramData"),
        ]
    else:
        candidates = ["/System", "/etc", "/boot", "/usr/lib", "/lib64", "/proc", "/sys", "/dev"]
    for c in candidates:
        try:
            real = str(Path(c).resolve()).replace("\\", "/").lower()
            system_paths.add(real)
        except Exception:
            pass
    return system_paths


# =============================================================================
# 危险命令模式（Unix + Windows）
# =============================================================================

def _build_dangerous_patterns() -> list[str]:
    """生成危险 Shell 命令正则模式列表。"""
    import re
    common = [
        r"rm\s+(-[rRf]+\s+)*[/~]",     # 递归删除根/家目录
        r">\s*/dev/",                     # 覆盖设备文件
        r"mkfs\.",                        # 创建文件系统
        r"dd\s+if=",                      # 磁盘镜像
        r"shutdown",                      # 关机
        r"reboot",                        # 重启
        r":\(\)\s*\{\s*:",               # Fork 炸弹
        r"curl.*\|\s*(ba)?sh",           # curl pipe shell
        r"wget.*\|\s*(ba)?sh",           # wget pipe shell
        r"chmod\s+777\s+[/~]",           # 权限提升
    ]
    if sys.platform == "win32":
        common.extend([
            r"del\s+/[fq]\s",              # 强制删除
            r"format\s",                   # 格式化磁盘
            r"rmdir\s+/[sS]\s",           # 递归删除
            r"reg\s+(add|delete|import)",   # 注册表修改
            r"diskpart",                    # 磁盘分区
            r"bcdedit",                     # 启动配置
            r"schtasks",                    # 计划任务
            r"sc\s+(stop|delete|config)",   # 服务控制
            r"Set-ExecutionPolicy",         # PowerShell 策略
            r"Invoke-Expression",           # PowerShell iex
        ])
    return common


# =============================================================================
# FilesystemSandbox
# =============================================================================


@dataclass
class SandboxResult:
    """沙箱校验结果。"""
    ok: bool
    message: str
    resolved_path: Optional[Path] = None


class FilesystemSandbox:
    """文件系统沙箱 —— 两阶段路径校验 + 写操作白名单 + 大小限制。

    所有路径校验统一通过此类执行，消除分散在多处的重复检查逻辑。
    """

    def __init__(self) -> None:
        # 启动时一次性计算（纯 CPU，无 I/O 依赖）
        self._blocked_prefixes: list[str] = _build_blocked_prefixes()
        self._blocked_contains: list[str] = _build_blocked_contains()
        self._writable_roots: list[str] = _build_writable_roots()
        self._system_paths: set[str] = _build_system_paths()
        self._dangerous_patterns: list[str] = _build_dangerous_patterns()

    # -------------------------------------------------------------------------
    # 内部工具方法
    # -------------------------------------------------------------------------

    @staticmethod
    def _normalize(p: str) -> str:
        """将路径规范化为统一格式（正斜杠、小写、展开 ~）。"""
        return os.path.normpath(os.path.expanduser(p)).replace("\\", "/").lower()

    @staticmethod
    def _normalize_case_sensitive(p: str) -> str:
        """同上，但保留大小写（用于 Linux）。"""
        return os.path.normpath(os.path.expanduser(p)).replace("\\", "/")

    def _is_blocked(self, normalized: str) -> tuple[bool, str]:
        """检查规范路径是否在黑名单中。

        Args:
            normalized: 已通过 _normalize() 处理的路径

        Returns:
            (is_blocked, reason)
        """
        for prefix in self._blocked_prefixes:
            if normalized.startswith(prefix):
                return True, f"路径在系统黑名单前缀中: {prefix}"
        for fragment in self._blocked_contains:
            if fragment in normalized:
                return True, f"路径包含敏感目录: {fragment}"
        return False, ""

    def _is_writable_root(self, normalized: str) -> bool:
        """检查路径是否在可写白名单中（或其子目录）。"""
        for root in self._writable_roots:
            if normalized == root or normalized.startswith(root + "/"):
                return True
        return False

    # -------------------------------------------------------------------------
    # Phase 1: 快速预检（同步，无 I/O → middleware 中安全使用）
    # -------------------------------------------------------------------------

    def quick_check(self, raw_path: str) -> SandboxResult:
        """快速路径黑名单检查（Phase 1）。

        纯字符串操作，无文件系统 I/O。可在 ASGI 事件循环中安全调用。
        捕获路径穿越（..）、系统目录访问等明显违规。

        Args:
            raw_path: 原始路径字符串

        Returns:
            SandboxResult: ok=True 表示通过初步检查
        """
        if not raw_path:
            return SandboxResult(True, "ok")  # 空路径放行（无路径操作）

        # 路径穿越检测（在规范化之前检查原始路径）
        raw_normalized = raw_path.replace("\\", "/")
        if ".." in raw_normalized.split("/"):
            return SandboxResult(False, "路径穿越检测：路径中包含 '..' 分量")

        normalized = self._normalize(raw_path)

        # 黑名单检查
        blocked, reason = self._is_blocked(normalized)
        if blocked:
            return SandboxResult(False, reason)

        return SandboxResult(True, "ok", Path(normalized))

    # -------------------------------------------------------------------------
    # Phase 2: 完整校验（async，在线程池中 resolve → 防 symlink 绕过）
    # -------------------------------------------------------------------------

    async def _resolve_real(self, path_str: str) -> str:
        """在线程池中解析路径的真实路径（跟随符号链接）。"""
        def _resolve():
            try:
                return str(Path(path_str).resolve()).replace("\\", "/").lower()
            except Exception:
                return ""
        return await asyncio.to_thread(_resolve)

    async def validate_read(self, raw_path: str) -> SandboxResult:
        """验证读操作路径（Phase 2 完整校验）。

        流程：
        1. Phase 1 快速预检（字符串级）
        2. resolve() 真实路径（跟踪符号链接）
        3. 用真实路径再次检查黑名单

        Args:
            raw_path: 原始路径字符串

        Returns:
            SandboxResult: ok=True + resolved_path 可用
        """
        # Phase 1: 快速预检
        result = self.quick_check(raw_path)
        if not result.ok:
            return result

        # Phase 2: 真实路径解析 + 再检查
        real = await self._resolve_real(raw_path)
        if not real:
            return SandboxResult(True, "ok", Path(self._normalize(raw_path)))

        blocked, reason = self._is_blocked(real)
        if blocked:
            return SandboxResult(False, f"真实路径在黑名单中 ({reason}): {real}")

        # 也检查真实路径是否在预解析的系统路径集合中
        if real in self._system_paths:
            return SandboxResult(False, f"真实路径指向系统目录: {real}")

        # 检查真实路径是否在系统路径的子目录下
        for sys_path in self._system_paths:
            if real.startswith(sys_path + "/"):
                return SandboxResult(False, f"真实路径指向系统子目录: {real}")

        return SandboxResult(True, "ok", Path(real))

    async def validate_write(self, raw_path: str, content_size: int = 0) -> SandboxResult:
        """验证写操作路径（Phase 2 + 白名单 + 大小限制）。

        在读操作检查的基础上，额外要求：
        - 目标路径必须在可写白名单内
        - 写入内容不超过 max_size

        Args:
            raw_path: 原始路径字符串
            content_size: 待写入内容的字节数（0 = 不检查大小）

        Returns:
            SandboxResult
        """
        # 先做完整的读检查
        result = await self.validate_read(raw_path)
        if not result.ok:
            return result

        # 写操作必须落在白名单内
        path_str = str(result.resolved_path) if result.resolved_path else self._normalize(raw_path)
        normalized = path_str.replace("\\", "/").lower()

        if not self._is_writable_root(normalized):
            return SandboxResult(
                False,
                f"写操作路径不在允许范围内: {normalized}。"
                f"仅允许在以下目录进行写操作: {', '.join(self._writable_roots)}",
            )

        # 也检查真实路径（如果与 normpath 不同，说明有 symlink）
        real = await self._resolve_real(raw_path)
        if real and real != normalized:
            real_normalized = real.replace("\\", "/").lower()
            if not self._is_writable_root(real_normalized):
                return SandboxResult(
                    False,
                    f"路径通过符号链接指向非允许目录: {raw_path} → {real}",
                )

        return SandboxResult(True, "ok", Path(normalized))

    # -------------------------------------------------------------------------
    # Shell 命令安全检查
    # -------------------------------------------------------------------------

    def check_command(self, command: str) -> SandboxResult:
        """检查 Shell 命令是否包含危险模式。

        注意：此检查是正则层面的模式匹配，不能替代沙箱隔离。
        仅用于拦截明显的危险命令。

        Args:
            command: 待执行的 Shell 命令字符串

        Returns:
            SandboxResult: ok=True 表示未检测到危险模式
        """
        import re
        if not command:
            return SandboxResult(True, "ok")
        for pattern in self._dangerous_patterns:
            if re.search(pattern, command, re.IGNORECASE):
                return SandboxResult(False, f"检测到危险命令模式: {pattern}")
        return SandboxResult(True, "ok")

    # -------------------------------------------------------------------------
    # 属性访问
    # -------------------------------------------------------------------------

    @property
    def writable_roots(self) -> list[str]:
        """返回可写目录白名单（用于提示和调试）。"""
        return list(self._writable_roots)

    @property
    def blocked_prefixes(self) -> list[str]:
        """返回路径黑名单前缀（用于调试）。"""
        return list(self._blocked_prefixes)


# 全局单例
fs_sandbox = FilesystemSandbox()
"""全局文件系统沙箱单例。启动时预解析系统路径，全模块共享。"""
