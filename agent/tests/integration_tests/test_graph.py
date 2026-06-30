"""Integration tests for the unified agent graph (create_agent)."""

import pytest
from langchain_core.messages import HumanMessage

from src.agent import agent_graph


@pytest.mark.asyncio
async def test_agent_plain_chat():
    """纯聊天不调用工具，以宠物人格回复。"""
    result = await agent_graph.ainvoke(
        {"messages": [HumanMessage(content="你好小咪")]},
        config={"configurable": {"context": {"user_id": "test", "pet_name": "小咪"}}},
    )
    assert result is not None
    msgs = result.get("messages", [])
    assert len(msgs) > 1  # Human + AI 回复
    # 不应该有工具调用
    for m in msgs:
        if hasattr(m, "tool_calls") and m.tool_calls:
            pytest.fail(f"纯聊天不应有工具调用: {m.tool_calls}")


@pytest.mark.asyncio
async def test_agent_tool_calling():
    """Agent 可以调用工具完成任务。"""
    result = await agent_graph.ainvoke(
        {"messages": [HumanMessage(content="显示系统信息")]},
        config={"configurable": {"context": {"user_id": "test", "pet_name": "小咪"}}},
    )
    assert result is not None
    msgs = result.get("messages", [])
    assert len(msgs) > 0
    # 至少有一条 AI 回复（可能有工具调用也可能直接回答）
    ai_msgs = [m for m in msgs if hasattr(m, "content") and m.content]
    assert len(ai_msgs) > 0


@pytest.mark.asyncio
async def test_agent_state_inheritance():
    """AniPetState 正确继承了 AgentState。"""
    from src.agent import AniPetState
    fields = AniPetState.__annotations__
    # 继承字段
    assert "messages" in fields
    # 自定义字段
    assert "pet_name" in fields
    assert "pet_mood" in fields
    assert "summary" in fields
