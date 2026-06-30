"""工具执行注册中心 —— 统一的工具执行入口。

本模块是工具系统的执行中枢，提供：
- execute_tool(): 统一的工具执行入口，负责查找和调度

设计理念：
- 单一入口：所有工具调用通过 execute_tool() 统一执行，便于添加横切关注点
  （如日志记录、性能监控、安全审计）
- 基于 @tool 对象：通过 collection.py 中的工具对象进行查找和执行
- 兼容 MCP：自动检测 mcp__ 前缀的 MCP 工具并路由到相应执行器

工具分类及来源：
- files（文件操作）:   read_file, write_file, list_directory, search_files, move_file, delete_file
- shell（命令执行）:   run_shell
- desktop（桌面自动化）: screenshot, keyboard_type, mouse_click
- system（系统操作）:   get_system_info, read_clipboard, write_clipboard, open_application, find_window
- web（网络操作）:      web_search, web_fetch
- rag（知识库检索）:    search_knowledge_base
"""

from typing import Any

from src.agent.tools.collection import get_tool_by_name


async def execute_tool(name: str, params: dict[str, Any]) -> str:
    """统一工具执行入口：按名称查找工具并执行。

    所有工具调用都应通过此函数执行，而非直接调用实现函数。
    这样做的好处：
    1. 统一入口便于添加日志、监控、安全审计
    2. 联合调度原生工具和 MCP 工具（动态发现的外部工具）
    3. 未知工具自动返回错误信息（而非抛出异常）
    4. 使用 @tool 的 ainvoke() 方法，支持 Pydantic 参数校验

    工具查找优先级：
      1. 原生 @tool 工具（18 个）
      2. MCP 工具（动态发现的外部工具，名称格式 mcp__<server>__<tool>）

    Args:
        name: 工具名称（如 "read_file"、"mcp__memory__read_graph"）
        params: 工具参数字典（具体参数取决于工具定义）

    Returns:
        str: 工具执行结果的字符串表示（成功返回结果，失败返回错误信息）
    """
    # 优先查原生 @tool 工具
    tool = get_tool_by_name(name)
    if tool is not None:
        try:
            # 使用 @tool 的 ainvoke() 方法，享受 Pydantic 参数校验
            result = await tool.ainvoke(params)
            return str(result)
        except Exception as e:
            return f"工具执行出错 [{name}]: {e}"

    # MCP 工具回退（兼容旧路径，正常情况下 get_tool_by_name 已覆盖）
    if name.startswith("mcp__"):
        try:
            from src.agent.mcp.adapter import get_mcp_executor
            mcp_fn = get_mcp_executor(name)
            if mcp_fn is not None:
                return await mcp_fn(**params)
        except Exception:
            pass

    return f"未知工具: {name}"
