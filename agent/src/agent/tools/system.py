"""系统操作工具 —— 系统信息采集、剪贴板操作、应用启动、窗口查找。

本模块提供以下系统级操作能力：
- get_system_info:  采集 CPU、内存、磁盘、进程等系统运行状态
- read_clipboard:   读取系统剪贴板内容（通过 tkinter）
- write_clipboard:  写入系统剪贴板（通过 tkinter）
- open_application: 启动应用程序（按名称或路径）
- find_window:      按标题查找窗口（基于 PyAutoGUI）

安全说明：
- get_system_info、read_clipboard、find_window 为只读操作，风险等级 "auto"
- write_clipboard、open_application 为写操作，风险等级 "confirm"
"""

import asyncio
import subprocess

import psutil
import pyautogui
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer


# ---------------------------------------------------------------------------
# Pydantic 输入模型
# ---------------------------------------------------------------------------


class GetSystemInfoInput(BaseModel):
    """get_system_info 工具的参数模型。"""
    query: str = Field(
        default="",
        description="查询类型筛选：'cpu'/'memory'/'disk'/'process'，留空返回全部",
    )


class ReadClipboardInput(BaseModel):
    """read_clipboard 工具的参数模型（无参数）。"""
    pass


class WriteClipboardInput(BaseModel):
    """write_clipboard 工具的参数模型。"""
    text: str = Field(description="要写入剪贴板的文本内容")


class OpenApplicationInput(BaseModel):
    """open_application 工具的参数模型。"""
    name: str = Field(description="应用名称或可执行文件路径，如 'notepad' 或 'C:/path/to/app.exe'")
    args: list[str] = Field(default=None, description="命令行参数列表（可选）")


class FindWindowInput(BaseModel):
    """find_window 工具的参数模型。"""
    title: str = Field(description="窗口标题子串，用于模糊匹配")


# ---------------------------------------------------------------------------
# @tool 装饰的工具函数
# ---------------------------------------------------------------------------


@tool(args_schema=GetSystemInfoInput)
async def get_system_info(query: str = "") -> str:
    """获取系统运行状态信息（CPU/内存/磁盘/进程数）。

    支持按类型筛选信息，也可以一次查询全部：
    - cpu:     CPU 使用率百分比
    - memory:  内存使用率、已用/总量
    - disk:    各磁盘分区的使用率、可用空间
    - process: 当前进程总数

    CPU 使用率采样间隔 0.5 秒，通过 asyncio.to_thread 卸载到线程池，
    不阻塞 ASGI 事件循环。

    Args:
        query: 查询类型筛选字符串，支持 "cpu"、"memory"、"disk"、"process"
               留空则返回所有类型的信息

    Returns:
        str: 格式化的系统信息文本，多行输出
    """
    def _collect():
        """在线程池中采集系统信息（同步阻塞操作）。"""
        lines = []
        q = query.lower()
        # CPU 信息（interval=0.5s 是阻塞操作）
        if not q or "cpu" in q:
            lines.append(f"CPU: {psutil.cpu_percent(interval=0.5)}%")
        # 内存信息
        if not q or "memory" in q or "mem" in q:
            mem = psutil.virtual_memory()
            lines.append(
                f"内存: {mem.percent}% ({mem.used // 1024**2}MB / {mem.total // 1024**2}MB)"
            )
        # 磁盘信息（遍历所有分区）
        if not q or "disk" in q:
            for part in psutil.disk_partitions():
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                    lines.append(
                        f"磁盘 {part.device}: {usage.percent}% ({usage.free // 1024**3}GB 可用)"
                    )
                except Exception:
                    pass  # 某些分区可能无权限访问（如 CD-ROM），跳过
        # 进程信息
        if not q or "process" in q:
            lines.append(f"进程数: {len(psutil.pids())}")
        return lines

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "get_system_info", "stage": "sampling"})
    except Exception:
        pass
    lines = await asyncio.to_thread(_collect)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "get_system_info", "stage": "done"})
    except Exception:
        pass
    return "\n".join(lines) if lines else "请指定查询类型 (cpu/memory/disk/process)"


@tool(args_schema=ReadClipboardInput)
def read_clipboard() -> str:
    """读取系统剪贴板中的文本内容。

    使用 tkinter 访问系统剪贴板（跨平台兼容）。
    创建隐藏的 tkinter 根窗口完成剪贴板读取后立即销毁。

    注意：确保无论成功与否都销毁 tkinter 窗口，防止资源泄露。

    Returns:
        str: 剪贴板中的文本内容，剪贴板为空或非文本时返回空字符串
    """
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()  # 隐藏主窗口
    try:
        content = root.clipboard_get()
        return content
    except Exception:
        return ""  # 剪贴板为空或内容不是文本
    finally:
        # 确保无论成功与否都销毁窗口，防止资源泄露
        try:
            root.destroy()
        except Exception:
            pass


@tool(args_schema=WriteClipboardInput)
def write_clipboard(text: str) -> str:
    """将文本写入系统剪贴板（需要用户确认）。

    使用 tkinter 访问系统剪贴板（跨平台兼容）。

    注意：确保无论成功与否都销毁 tkinter 窗口，防止资源泄露。
    会覆盖剪贴板中的原有内容（不可恢复）。

    Args:
        text: 要写入剪贴板的文本

    Returns:
        str: 操作确认信息（"✅ 已复制到剪贴板 (N字符)"）
    """
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()  # 隐藏主窗口
    try:
        root.clipboard_clear()      # 清空当前剪贴板
        root.clipboard_append(text) # 追加文本
        root.update()               # 强制刷新剪贴板内容
        return f"✅ 已复制到剪贴板 ({len(text)}字符)"
    except Exception as e:
        return f"❌ 写入剪贴板失败: {e}"
    finally:
        # 确保无论成功与否都销毁窗口，防止资源泄露
        try:
            root.destroy()
        except Exception:
            pass


@tool(args_schema=OpenApplicationInput)
async def open_application(name: str, args: list = None) -> str:
    """启动应用程序（需要用户确认）。

    通过子进程启动应用，不等待其结束（非阻塞）。
    使用 asyncio.to_thread 避免阻塞事件循环。

    Args:
        name: 应用名称或可执行文件路径（如 "notepad" 或 "C:/path/to/app.exe"）
        args: 命令行参数列表（可选）

    Returns:
        str: 启动成功时返回 "✅ 已启动: <名称>"，失败时返回错误信息
    """
    def _launch():
        cmd = [name] + (args or [])
        # 安全：shell=False 避免命令注入，直接执行可执行文件
        subprocess.Popen(cmd, shell=False)

    try:
        await asyncio.to_thread(_launch)
        return f"✅ 已启动: {name}"
    except Exception as e:
        return f"❌ 启动失败: {e}"


@tool(args_schema=FindWindowInput)
async def find_window(title: str) -> str:
    """按标题查找匹配的窗口。

    使用 PyAutoGUI 的窗口查找功能，通过标题子串匹配，
    返回所有匹配窗口的标题列表（最多 10 个）。

    Args:
        title: 窗口标题子串（大小写敏感取决于操作系统）

    Returns:
        str: 匹配窗口的标题列表，未找到时返回提示信息
    """
    def _search():
        windows = pyautogui.getWindowsWithTitle(title)
        if not windows:
            return None
        return [w.title for w in windows[:10]]

    result = await asyncio.to_thread(_search)
    if result is None:
        return f"🔍 未找到包含 '{title}' 的窗口"
    return "\n".join(f"- {t}" for t in result)
