"""工具集合模块 —— 统一收集所有 @tool 装饰的工具对象。

本模块是工具系统的"工具目录"，职责为：
- 汇总所有 @tool 装饰的工具对象到一个列表
- 提供 get_all_tools() 获取可用工具（含 MCP 工具）
- 提供按名称查找工具的能力

使用方式：
    from src.agent.tools.collection import get_all_tools, get_tool_by_name

    tools = get_all_tools()           # 所有工具对象列表
    tool = get_tool_by_name("read_file")  # 按名称查找

设计说明：
- 所有工具对象都是 langchain_core.tools.BaseTool 的实例
- 可直接传给 model.bind_tools()，无需手动转换格式
- MCP 工具通过 adapter 桥接，与原生工具使用统一接口
"""

from typing import Optional

from langchain_core.tools import BaseTool

# 导入所有 @tool 装饰的工具函数
from src.agent.tools.files import (
    read_file,
    write_file,
    create_directory,
    list_directory,
    search_files,
    move_file,
    delete_file,
)
from src.agent.tools.shell import run_shell
from src.agent.tools.desktop import screenshot, keyboard_type, mouse_click
from src.agent.tools.system import (
    get_system_info,
    read_clipboard,
    write_clipboard,
    open_application,
    find_window,
)
from src.agent.tools.web import web_search, web_fetch
from src.agent.tools.rag import search_knowledge_base

# ---------------------------------------------------------------------------
# 原生工具全集 —— 所有 @tool 装饰的工具对象
# ---------------------------------------------------------------------------
ALL_TOOLS: list[BaseTool] = [
    # 知识库检索类 (1)
    search_knowledge_base,
    # 文件操作类 (7)
    read_file,
    write_file,
    create_directory,
    list_directory,
    search_files,
    move_file,
    delete_file,
    # Shell 命令执行类 (1)
    run_shell,
    # 桌面自动化类 (3)
    screenshot,
    keyboard_type,
    mouse_click,
    # 系统操作类 (5)
    get_system_info,
    read_clipboard,
    write_clipboard,
    open_application,
    find_window,
    # 网络操作类 (2)
    web_search,
    web_fetch,
]
# 共计 19 个原子工具 (1+7+1+3+5+2)

# 工具名 → 工具对象的快速查找映射
TOOL_BY_NAME: dict[str, BaseTool] = {t.name: t for t in ALL_TOOLS}


def get_all_tools() -> list[BaseTool]:
    """返回所有可用工具对象（原生工具 + MCP 工具）。

    工具对象可直接传给 model.bind_tools() 用于 LLM function calling。
    MCP 工具通过 adapter 桥接，与原生工具使用统一的 BaseTool 接口。

    Returns:
        list[BaseTool]: 所有可用工具对象列表。
    """
    tools = list(ALL_TOOLS)

    # MCP 动态工具（增强功能，不可用时返回空列表，不影响原生工具）
    try:
        from src.agent.mcp.adapter import get_mcp_tools
        mcp_tools = get_mcp_tools()
        if mcp_tools:
            tools.extend(mcp_tools)
    except Exception:
        pass  # MCP 是可选增强，加载失败时静默跳过

    return tools


def get_tools_by_names(names: list[str]) -> list[BaseTool]:
    """按名称列表批量获取工具对象。

    供 ToolRetrievalMiddleware 使用：
    RAG 检索 → 得到相关工具名称列表 → 调用此函数获取工具对象 → 注入 LLM。

    查找优先级（同 get_tool_by_name）：
      1. 原生工具（TOOL_BY_NAME 映射表）
      2. MCP 工具（mcp__ 前缀，通过 adapter 查找）

    找不到的工具会被静默跳过（不报错），确保 MCP 工具不可用时
    不影响原生工具的注入。

    Args:
        names: 工具名称列表（如 ["read_file", "web_search", "mcp__filesystem__read"]）

    Returns:
        list[BaseTool]: 找到的工具对象列表（可能少于 names，缺失的已跳过）
    """
    tools: list[BaseTool] = []
    for name in names:
        tool = get_tool_by_name(name)
        if tool is not None:
            tools.append(tool)
    return tools


def get_tool_by_name(name: str) -> Optional[BaseTool]:
    """按名称查找工具对象。

    查找优先级：
      1. 原生工具（TOOL_BY_NAME 映射表）
      2. 子图包装工具（subgraph module）
      3. MCP 工具（mcp__ 前缀，通过 adapter 查找）

    Args:
        name: 工具名称，如 "read_file" 或 "mcp__filesystem__read_file"

    Returns:
        BaseTool | None: 工具对象，找不到时返回 None
    """
    # 优先查原生工具
    tool = TOOL_BY_NAME.get(name)
    if tool is not None:
        return tool

    # 子图工具
    try:
        from src.agent.tools.subgraph import get_subgraph_tools
        for sub_tool in get_subgraph_tools():
            if sub_tool.name == name:
                return sub_tool
    except Exception:
        pass

    # MCP 工具
    if name.startswith("mcp__"):
        try:
            from src.agent.mcp.adapter import get_mcp_tool_by_name
            return get_mcp_tool_by_name(name)
        except Exception:
            pass

    return None
