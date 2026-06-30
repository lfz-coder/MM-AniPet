"""Unit tests for tool collection and subgraph wrappers."""

import pytest
from langchain_core.tools import BaseTool

from src.agent.tools.collection import get_all_tools, get_tool_by_name
from src.agent.tools.subgraph import get_subgraph_tools


def test_all_atomic_tools_are_base_tools():
    """所有原子工具都是 BaseTool 实例。"""
    tools = get_all_tools()
    assert len(tools) >= 19
    for t in tools:
        assert isinstance(t, BaseTool), f"{t.name} is not a BaseTool"


def test_all_subgraph_tools_are_base_tools():
    """所有子图包装工具都是 BaseTool 实例。"""
    tools = get_subgraph_tools()
    assert len(tools) == 5
    for t in tools:
        assert isinstance(t, BaseTool), f"{t.name} is not a BaseTool"


def test_get_tool_by_name():
    """按名称查找工具。"""
    tool = get_tool_by_name("read_file")
    assert tool is not None
    assert tool.name == "read_file"

    tool = get_tool_by_name("nonexistent_tool")
    assert tool is None


def test_subgraph_tool_names():
    """子图工具命名正确。"""
    tools = get_subgraph_tools()
    names = {t.name for t in tools}
    assert "query_knowledge_base" in names
    assert "execute_orchestrated_task" in names
    assert "execute_supervised_task" in names
    assert "execute_reflective_task" in names


def test_collection_no_mcp_duplication():
    """确保 get_all_tools 不重复包含 MCP 工具。"""
    tools = get_all_tools()
    names = [t.name for t in tools]
    assert len(names) == len(set(names)), f"Duplicate tool names: {names}"
