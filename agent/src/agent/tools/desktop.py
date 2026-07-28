"""桌面自动化工具 —— 截图、键盘输入、鼠标点击。

本模块基于 PyAutoGUI 提供桌面操作自动化能力：
- 截图（全屏或活动窗口），返回 Base64 PNG
- 键盘文字输入（模拟打字）
- 鼠标点击（指定坐标和按钮）

安全说明：
- PyAutoGUI 的 FAILSAFE 已启用：鼠标快速移至屏幕角落（0,0）可紧急中断
- keyboard_type 和 mouse_click 的风险等级为 "confirm"，需用户确认
- screenshot 为只读操作，风险等级 "auto"，自动执行
"""

import asyncio
import io
import base64

import pyautogui
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer

# 启用 PyAutoGUI 故障安全机制：
# 将鼠标快速移动到屏幕左上角 (0,0) 会触发 pyautogui.FailSafeException
# 这是紧急情况下中断自动化的安全措施
pyautogui.FAILSAFE = True


# ---------------------------------------------------------------------------
# Pydantic 输入模型
# ---------------------------------------------------------------------------


class ScreenshotInput(BaseModel):
    """screenshot 工具的参数模型。"""
    region: str = Field(
        default="full",
        description="截图区域：'full'（全屏）或 'active_window'（活动窗口）",
    )


class KeyboardTypeInput(BaseModel):
    """keyboard_type 工具的参数模型。"""
    text: str = Field(description="要输入的文本字符串")


class MouseClickInput(BaseModel):
    """mouse_click 工具的参数模型。"""
    x: int = Field(description="屏幕 X 坐标（像素）")
    y: int = Field(description="屏幕 Y 坐标（像素）")
    button: str = Field(
        default="left",
        description="鼠标按钮：'left'（左键）、'right'（右键）或 'middle'（中键）",
    )


# ---------------------------------------------------------------------------
# @tool 装饰的工具函数
# ---------------------------------------------------------------------------


@tool(args_schema=ScreenshotInput)
async def screenshot(region: str = "full") -> str:
    """截取屏幕截图，返回 Base64 编码的 PNG 字符串。

    支持两种截图模式：
    - full: 截取整个屏幕
    - active_window: 仅截取当前活动窗口区域

    截图 I/O 通过 asyncio.to_thread 卸载到线程池，不阻塞 ASGI 事件循环。

    Args:
        region: 截图区域，"full"（全屏）或 "active_window"（活动窗口）

    Returns:
        str: Base64 编码的 PNG 图片字符串（可直接用于 HTML img 标签或 LLM 多模态输入）
    """
    def _capture():
        """在线程池中执行截图（同步阻塞操作）。"""
        if region == "active_window":
            # 活动窗口模式：获取当前焦点窗口的边界框并截取
            win = pyautogui.getActiveWindow()
            if win:
                return pyautogui.screenshot(region=(win.left, win.top, win.width, win.height))
            # 无法获取活动窗口时回退到全屏截图
        # 全屏模式
        return pyautogui.screenshot()

    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "screenshot", "stage": "capturing", "region": region})
    except Exception:
        pass
    img = await asyncio.to_thread(_capture)
    # 将 PIL Image 编码为 Base64 PNG（在线程池中执行）
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "screenshot", "stage": "encoding"})
    except Exception:
        pass
    def _encode():
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()
    result = await asyncio.to_thread(_encode)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "screenshot", "stage": "done"})
    except Exception:
        pass
    return result


@tool(args_schema=KeyboardTypeInput)
async def keyboard_type(text: str) -> str:
    """模拟键盘输入文字（需要用户确认）。

    使用 PyAutoGUI 的 typewrite 函数逐字符输入，
    字符间有 20ms 间隔以模拟人类打字速度。

    输入操作通过 asyncio.to_thread 卸载到线程池，不阻塞事件循环。
    输入前请确保焦点在目标窗口。

    Args:
        text: 要输入的文本字符串

    Returns:
        str: 操作确认信息（"✅ 已输入文本 (N字符)"）
    """
    await asyncio.to_thread(pyautogui.typewrite, text, interval=0.02)
    total = len(text)
    for i in range(len(text)):
        try:
            writer = get_stream_writer()
            writer({"type": "tool_progress", "tool": "keyboard_type", "stage": "typing", "typed": i + 1, "total": total})
        except Exception:
            pass
    return f"✅ 已输入文本 ({total}字符)"


@tool(args_schema=MouseClickInput)
async def mouse_click(x: int, y: int, button: str = "left") -> str:
    """在指定坐标模拟鼠标点击（需要用户确认）。

    建议配合 screenshot 使用：先截图查看屏幕，确定坐标后再点击。
    盲目点击可能触发意外操作。

    Args:
        x: 屏幕 X 坐标（像素）
        y: 屏幕 Y 坐标（像素）
        button: 鼠标按钮，"left"（左键）、"right"（右键）或 "middle"（中键）

    Returns:
        str: 操作确认信息（"✅ 已点击 (x, y)"）
    """
    await asyncio.to_thread(pyautogui.click, x, y, button=button)
    return f"✅ 已点击 ({x}, {y})"
