"""MCP 工具适配器 —— 将 langchain BaseTool 转换为 AniPet 原生格式。

AniPet 的工具体系现在统一使用 @tool 装饰器（langchain BaseTool），
MCP 工具本身也是 BaseTool 实例，因此适配工作大幅简化。

本模块负责：
  - 初始化 MCP Server 连接并获取工具
  - 为 MCP 工具构建全限定名称（mcp__<server>__<tool>）
  - 提供 get_mcp_tools() 返回 MCP 工具对象列表
  - 提供 get_mcp_schemas() 返回 MCP 工具的 Schema（向后兼容）
  - 提供 get_mcp_executor() 返回 MCP 工具的执行器（向后兼容）

关键设计决策 —— 为什么用 `mcp__<server>__<tool>` 命名：
  1. 避免与 18 个原生工具重名（如 MCP 的 read_file vs 原生的 read_file）
  2. 让用户和 LLM 能区分工具来源
  3. 安全审查时可以按 Server 粒度设置风险策略
"""

import asyncio
import json
from typing import Any, Optional

from langchain_core.tools import BaseTool

from src.agent.mcp.client import get_mcp_manager
from src.agent.mcp.config import get_mcp_risk_overrides, load_config

# ---------------------------------------------------------------------------
# MCP 工具默认风险等级 —— 外部工具默认需要用户确认
# ---------------------------------------------------------------------------
MCP_DEFAULT_RISK = "confirm"

# 工具名 → 风险等级的缓存（启动时填充）
_mcp_risk_cache: dict[str, str] = {}

# MCP Schema + 执行器 + 工具对象缓存（首次加载后不再变化）
_mcp_schemas_cache: list[dict] | None = None
_mcp_executors_cache: dict[str, Any] = {}
_mcp_tools_cache: list[BaseTool] | None = None
_mcp_tool_by_name_cache: dict[str, BaseTool] = {}


def reset_mcp_caches() -> None:
    """清除所有 MCP 适配器缓存，强制下次 ensure_mcp_loaded() 完全重新加载。

    用于热重载场景：修改 mcp_servers.json 后调用此函数使缓存失效。
    """
    global _mcp_schemas_cache, _mcp_executors_cache, _mcp_tools_cache
    global _mcp_tool_by_name_cache, _mcp_risk_cache
    _mcp_schemas_cache = None
    _mcp_executors_cache = {}
    _mcp_tools_cache = None
    _mcp_tool_by_name_cache = {}
    _mcp_risk_cache = {}


async def reinitialize_mcp() -> bool:
    """MCP 完整重载：清缓存 → 重置连接 → 重新加载。

    编排 reset_mcp_caches() + reset_mcp_manager() + ensure_mcp_loaded()。

    Returns:
        True 表示重载后有可用 MCP 工具，False 表示无启用的 MCP Server。
        永不抛异常——MCP 是增强功能，失败不影响原生工具。
    """
    reset_mcp_caches()
    from src.agent.mcp.client import reset_mcp_manager
    await reset_mcp_manager()
    await ensure_mcp_loaded()
    return len(get_mcp_tools()) > 0


async def ensure_mcp_loaded() -> None:
    """确保 MCP 已初始化（惰性加载，首次调用时连接 Server）。

    此函数可在任何 async 上下文中调用，重复调用不会重复初始化。
    首次调用时连接所有 MCP Server 并缓存工具列表，
    后续调用直接返回（读缓存）。

    初始化失败不会抛异常 —— MCP 是增强功能，不影响原生工具。
    """
    global _mcp_schemas_cache, _mcp_executors_cache, _mcp_risk_cache
    global _mcp_tools_cache, _mcp_tool_by_name_cache

    if _mcp_schemas_cache is not None:
        return  # 已初始化

    from src.agent.mcp.client import init_mcp
    manager = await init_mcp()

    if not manager.is_ready:
        _mcp_schemas_cache = []
        _mcp_tools_cache = []
        return

    # 预加载风险覆盖
    overrides = get_mcp_risk_overrides()
    _mcp_risk_cache.update(overrides)

    # 构建 Schema 缓存、工具对象缓存、执行器缓存
    configs = {c.name: c for c in manager.configs}
    schemas: list[dict] = []
    tools: list[BaseTool] = []
    tool_by_name: dict[str, BaseTool] = {}

    for base_tool in manager.tools:
        tool_name = base_tool.name
        server_name = _guess_server_name(tool_name, configs)
        full_name = _build_tool_full_name(server_name, tool_name)

        # 重命名工具以避免与原生工具冲突
        base_tool.name = full_name

        if hasattr(base_tool, "args_schema") and base_tool.args_schema:
            input_schema = _pydantic_to_json_schema(base_tool.args_schema)
        else:
            input_schema = {"type": "object", "properties": {}}

        schemas.append({
            "name": full_name,
            "description": base_tool.description or f"MCP tool: {tool_name}",
            "input_schema": input_schema,
        })

        # 构建执行器缓存
        _mcp_executors_cache[full_name] = _build_adapter_executor(
            server_name, tool_name, base_tool
        )

        # 收集重命名后的工具对象
        tools.append(base_tool)
        tool_by_name[full_name] = base_tool

    _mcp_schemas_cache = schemas
    _mcp_tools_cache = tools
    _mcp_tool_by_name_cache = tool_by_name


def _build_tool_full_name(server_name: str, tool_name: str) -> str:
    """构建 MCP 工具的完整名称：mcp__<server>__<tool>。

    此命名约定确保：
    - 与原生工具不冲突（原生工具无 `mcp__` 前缀）
    - 可追溯工具来源（server_name 表明来自哪个 MCP Server）
    - LLM 能据此判断是否使用外部工具
    """
    return f"mcp__{server_name}__{tool_name}"


def _pydantic_to_json_schema(model_or_dict: Any) -> dict:
    """将 args_schema 转换为 JSON Schema dict。

    兼容两种格式：
    - Pydantic v2 model → 调用 model_json_schema()
    - 已经是 dict → 直接返回（某些 MCP Server 返回 raw dict）

    Returns:
        JSON Schema dict，与原生工具 schemas 格式一致。
    """
    if isinstance(model_or_dict, dict):
        return model_or_dict
    schema = model_or_dict.model_json_schema()
    # Pydantic 的 JSON Schema 包含 $defs、title 等额外字段，
    # 移除它们以获得更简洁的 schema（类似手写的原生 schema）
    result: dict[str, Any] = {
        "type": "object",
        "properties": schema.get("properties", {}),
    }
    if "required" in schema:
        result["required"] = schema["required"]
    return result


def _build_adapter_executor(server_name: str, tool_name: str, base_tool: Any):
    """为 MCP 工具创建适配的执行器函数。

    返回一个 async callable，签名与原生工具一致: (params: dict) -> str。
    内部委托给 BaseTool.ainvoke()，并将结果序列化为字符串。

    Args:
        server_name: MCP Server 名称。
        tool_name: MCP 工具原始名称（不含 mcp__ 前缀）。
        base_tool: langchain BaseTool 实例。

    Returns:
        async callable: (params: dict) -> str
    """

    async def _executor(**params) -> str:
        """MCP 工具执行器 —— 委托给 BaseTool.ainvoke()。"""
        try:
            # BaseTool.ainvoke 接受 dict 作为输入
            result = await base_tool.ainvoke(params)
            # 将结果序列化为字符串（原生工具也是返回 str）
            if isinstance(result, str):
                return result
            return json.dumps(result, ensure_ascii=False, default=str)
        except Exception as e:
            return f"MCP 工具执行失败 [{server_name}/{tool_name}]: {e}"

    # 保留原始名称便于调试
    _executor.__name__ = f"mcp_{server_name}_{tool_name}"
    return _executor


# ---------------------------------------------------------------------------
# 公共 API —— 供 tools/collection.py / tools/registry.py / safety.py 调用
# ---------------------------------------------------------------------------

def get_mcp_tools() -> list[BaseTool]:
    """获取 MCP 工具对象列表（BaseTool 实例）。

    这些工具已重命名为 mcp__<server>__<tool> 格式，
    可直接与原生 @tool 工具混合使用。

    Returns:
        list[BaseTool]: MCP 工具对象列表，无 MCP 工具时返回空列表。
    """
    if _mcp_tools_cache is None:
        return []
    return list(_mcp_tools_cache)


def get_mcp_tool_by_name(name: str) -> Optional[BaseTool]:
    """按完整名称查找 MCP 工具对象。

    Args:
        name: MCP 工具完整名称，如 "mcp__filesystem__read_file"。

    Returns:
        BaseTool | None: 工具对象，找不到时返回 None。
    """
    return _mcp_tool_by_name_cache.get(name)


def get_mcp_schemas() -> list[dict]:
    """获取 MCP 工具的 Schema 列表（从缓存读取，不触发连接）。

    此函数是同步的，从 _mcp_schemas_cache 读取已缓存的 Schema。
    需要在首次调用前通过 ensure_mcp_loaded() 完成初始化。

    若缓存为空（MCP 未初始化或无可用工具），返回空列表。
    原生工具不受影响。

    Returns:
        list[dict]: MCP 工具 Schema 列表。无 MCP 工具时返回空列表。
    """
    if _mcp_schemas_cache is None:
        return []
    return list(_mcp_schemas_cache)


def _guess_server_name(tool_name: str, configs: dict) -> str:
    """根据工具名称和配置推测其所属的 MCP Server。

    langchain-mcp-adapters 的不同版本可能返回不同格式的工具名。
    这里使用启发式方法：检查是否有 Server 配置了该工具的风险覆盖。
    """
    for server_name in configs:
        if tool_name in configs[server_name].tool_risk_overrides:
            return server_name

    # 回退：使用第一个可用的 server 名称
    if configs:
        return next(iter(configs))

    return "unknown"


def get_mcp_executor(tool_full_name: str):
    """获取 MCP 工具的执行器函数（从缓存读取）。

    执行器在 ensure_mcp_loaded() 时预构建并缓存。

    Args:
        tool_full_name: MCP 工具完整名称，如 "mcp__filesystem__read_file"。

    Returns:
        async callable | None: 执行器函数，找不到时返回 None。
    """
    return _mcp_executors_cache.get(tool_full_name)


def get_mcp_risk(tool_full_name: str) -> str:
    """获取 MCP 工具的风险等级。

    查找优先级：
      1. mcp_servers.json 中的 tool_risk_overrides（逐工具覆盖）
      2. 全局默认 MCP_DEFAULT_RISK（"confirm"）

    Args:
        tool_full_name: MCP 工具完整名称。

    Returns:
        风险等级："auto" / "confirm" / "blocked"
    """
    # Lazy init risk cache
    if not _mcp_risk_cache:
        overrides = get_mcp_risk_overrides()
        _mcp_risk_cache.update(overrides)

    return _mcp_risk_cache.get(tool_full_name, MCP_DEFAULT_RISK)


def get_all_mcp_tool_names() -> list[str]:
    """获取所有已发现 MCP 工具的完整名称列表。

    Returns:
        list[str]: MCP 工具名称列表。
    """
    schemas = get_mcp_schemas()
    return [s["name"] for s in schemas]
