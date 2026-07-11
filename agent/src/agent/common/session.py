"""会话工具函数 —— 从 runtime 和 LangGraph config 中提取会话标识符。

本模块提供的 make_session_key() 被多个中间件共用，
避免同一逻辑在 tool_retrieval / loop_defense / error_recovery / trace
中重复实现。
"""

from __future__ import annotations

from typing import Any

from langgraph.config import get_config
from langgraph.runtime import Runtime

from src.agent.common.context import ContextSchema


def make_session_key(runtime: Runtime[ContextSchema] | None) -> str:
    """从 runtime 和当前 LangGraph 配置中提取会话标识符。

    组合 user_id + thread_id 实现用户级和对话级的双重隔离：
    - 不同用户之间的状态完全隔离（隐私保护）
    - 同一用户的不同对话线程也隔离（步数、缓存、重试计数等互不干扰）

    Args:
        runtime: LangGraph 运行时上下文，含 context（user_id 等信息）

    Returns:
        str: 格式为 "{user_id}:{thread_id}" 的会话键
    """
    # 从 runtime.context 提取 user_id
    user_id = "default"
    if runtime is not None and runtime.context is not None:
        ctx: Any = runtime.context
        if isinstance(ctx, dict):
            user_id = ctx.get("user_id", "default")
        elif hasattr(ctx, "user_id"):
            user_id = getattr(ctx, "user_id", "default")

    # 从 LangGraph config 提取 thread_id
    thread_id = "default"
    try:
        config = get_config()
        thread_id = config.get("configurable", {}).get("thread_id", "default")
    except Exception:
        pass  # get_config 不可用时（如非 LangGraph 上下文）使用默认值

    return f"{user_id}:{thread_id}"
