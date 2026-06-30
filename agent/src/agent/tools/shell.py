"""Shell 命令执行工具 —— 在子进程中执行系统命令。

本模块提供智能体的命令行执行能力，包含以下安全措施：
- 30 秒超时限制：防止命令无限挂起
- 输出捕获：stdout 和 stderr 分别捕获并返回
- 编码容错：UTF-8 解码错误使用替换字符，避免崩溃
- 工作目录隔离：默认在用户目录下执行
- 异步执行：使用 asyncio.to_thread 避免阻塞 ASGI 事件循环

安全说明：
- 此工具的风险等级为 "confirm"，需要用户确认后才执行
- SafetyGuard 会预先检查命令中的危险模式（如 rm -rf /）
- 30 秒超时在 SafetyGuard.MAX_EXECUTION_TIME 中定义
"""

import asyncio
import subprocess
import os

from pydantic import BaseModel, Field
from langchain_core.tools import tool


class RunShellInput(BaseModel):
    """run_shell 工具的参数模型。"""
    command: str = Field(description="要执行的 Shell 命令字符串")
    cwd: str = Field(default=None, description="工作目录，默认为用户主目录 ~")


@tool(args_schema=RunShellInput)
async def run_shell(command: str, cwd: str = None) -> str:
    """执行 Shell 命令（需要用户确认，30 秒超时，非阻塞异步）。

    执行流程：
    1. 展开工作目录中的用户路径（~）
    2. 在子进程中执行命令（shell=True 模式）
    3. 捕获 stdout 和 stderr
    4. 30 秒超时后强制终止

    整个执行过程通过 asyncio.to_thread 卸载到线程池，
    确保不会阻塞 ASGI 事件循环（不影响其他并发请求和桌面动画）。

    注意事项：
    - 简单文件读写优先使用 read_file / write_file（更安全，有路径保护）
    - 创建目录优先使用 create_directory（更安全，自动展开 ~）
    - 仅在确实需要命令行工具时才用本工具

    返回值格式：
    - 正常执行：返回 stdout 内容（如有 stderr 则附带 [stderr] 标记）
    - 无输出：返回退出码 "(exit code: N)"
    - 超时：返回 "命令执行超时(30秒)"

    Args:
        command: 要执行的 Shell 命令字符串
        cwd: 工作目录（可选，默认用户主目录 ~）

    Returns:
        str: 命令执行结果（stdout + stderr 合并输出，或超时/错误信息）
    """
    work_dir = os.path.expanduser(cwd) if cwd else os.path.expanduser("~")

    def _run():
        """在线程池中执行的同步子进程调用。"""
        try:
            result = subprocess.run(
                command,
                shell=True,           # 通过 Shell 解释器执行（支持管道、重定向等）
                cwd=work_dir,         # 设置工作目录
                capture_output=True,  # 捕获 stdout 和 stderr
                text=True,            # 以文本模式返回（而非 bytes）
                timeout=30,           # 30 秒超时
                encoding="utf-8",
                errors="replace",     # 解码错误用替换字符，不抛异常
            )
            return result
        except subprocess.TimeoutExpired:
            return None  # 超时信号

    # 在线程池中执行，避免阻塞 ASGI 事件循环
    result = await asyncio.to_thread(_run)

    if result is None:
        return "⏰ 命令执行超时(30秒)"

    out = result.stdout.strip()
    err = result.stderr.strip()
    parts = []
    if out:
        parts.append(out)
    if err:
        parts.append(f"[stderr]\n{err}")
    return "\n".join(parts) if parts else f"(exit code: {result.returncode})"
