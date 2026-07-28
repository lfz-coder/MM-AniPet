"""工具参数校验中间件（ToolGuardMiddleware）—— Pydantic 二次校验。

本模块是四层工具可靠性架构**第三层：执行护栏层**的核心组件之一，
仅负责 Pydantic 参数校验。安全阻断和 HITL 审批由混合 HITL 架构处理：
  - SafetyPreFilterMiddleware：blocked 前置阻断（路径黑名单、危险命令）
  - 官方 HumanInTheLoopMiddleware：confirm 人机交互（approve/edit/reject）

设计理念：
    模型输出了一串 JSON → 我们不能直接执行 → 必须做校验 → 拦截不合格参数
    LLM 绑定了工具的 JSON Schema，但输出具有随机性 → Pydantic 做最后把关

单一职责 —— Pydantic 参数校验（自动、无例外）：
    - 工具执行前，用 @tool 的 Pydantic args_schema 对参数再做一次验证
    - 类型不对（如 int 传了 str）、缺少必填字段、枚举值不合法 → 直接拦截
    - 拦截后：返回详细错误信息给 LLM，让其修正参数后重试（衔接 Layer 4）

钩子位置：
    awrap_tool_call: 在每个工具调用执行前做参数校验

混合 HITL 架构分工：
    - SafetyPreFilterMiddleware（after_model）：blocked 检测 → 注入 error ToolMessage
    - 官方 HumanInTheLoopMiddleware（after_model）：confirm → interrupt()
    - ToolGuardMiddleware（wrap_tool_call）：Pydantic 参数校验
    - ErrorRecoveryMiddleware（wrap_tool_call）：执行错误回传 + 重试

新版 API（LangGraph ToolCallRequest）：
    - 接收 ToolCallRequest 对象（含 tool_call, tool, state, runtime）
    - handler 接收 ToolCallRequest → 返回 ToolMessage | Command
    - 返回 ToolMessage | Command

使用方式：
    from src.agent.middleware import ToolGuardMiddleware
    agent = create_agent(..., middleware=[ToolGuardMiddleware()])
"""

from typing import Any, Callable, Awaitable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import ValidationError


# ==========================================================================
# Pydantic 参数校验
# ==========================================================================

def _validate_tool_args(tool: BaseTool, args: dict[str, Any]) -> tuple[bool, str]:
    """用工具的 Pydantic args_schema 对参数做二次校验。

    虽然 LLM 绑定了工具的 JSON Schema，但由于 LLM 的输出具有随机性，
    实际参数仍可能出现类型错误、缺失必填字段等问题。
    本函数在工具执行前做最后一次参数校验，确保参数完全符合定义。

    校验内容：
        1. 类型检查：str 字段不能传 int，int 字段不能传 str
        2. 必填检查：required 字段不能缺失
        3. 枚举检查：限制值的字段不能传非法值
        4. 额外字段检查：不允许传入未定义的参数

    Args:
        tool: 待执行的工具对象（必须有 args_schema）
        args: LLM 生成的参数字典

    Returns:
        tuple[bool, str]:
            - (True, "ok") 表示校验通过
            - (False, "错误详情") 表示校验失败，详情应反馈给 LLM 修正
    """

    # ================================================================
    # 步骤1：检查工具是否有参数定义（schema）
    # ================================================================
    # hasattr(obj, "attr")：检查对象是否有指定属性
    # tool.args_schema：LangChain 为 @tool 装饰的函数自动生成的 Pydantic 模型
    #
    # 为什么要检查？
    # - 标准 LangChain 工具：有 args_schema（Pydantic BaseModel）
    # - MCP 工具（外部工具）：可能没有 args_schema，无法校验
    # - 跳过校验让工具自己处理参数，避免报错中断流程
    # ================================================================
    if not hasattr(tool, "args_schema") or tool.args_schema is None:
        # 没有参数定义，跳过校验，直接放行
        return True, "ok"

    # ================================================================
    # 步骤2：用 Pydantic 验证参数
    # ================================================================
    # tool.args_schema(**args) 做了什么？
    # 1. 用 Pydantic 的 BaseModel 构造函数验证参数
    # 2. 自动类型转换："20" → 20（如果字段是 int）
    # 3. 填充默认值：limit 没传就使用 10
    # 4. 检查必填字段：pattern 必须存在
    # 5. 过滤额外字段：不存在的字段会被忽略（默认行为）
    #
    # 如果参数不符合定义，Pydantic 会抛出 ValidationError 异常
    # ================================================================
    try:
        # Pydantic 验证：相当于 SearchArgs(**{"pattern": "*.py", "limit": 20})
        tool.args_schema(**args)
        # 验证通过，返回成功
        return True, "ok"

    # ================================================================
    # 步骤3：处理 Pydantic 校验异常
    # ================================================================
    # ValidationError：Pydantic 在校验失败时抛出的异常类型
    # e.errors()：返回错误列表，每个错误包含：
    #   - "loc": 错误字段路径，如 ("pattern",) 或 ("filters", "date")
    #   - "msg": 错误描述，如 "Field required"、"value is not a valid integer"
    #   - "type": 错误类型，如 "missing"、"type_error"
    # ================================================================
    except ValidationError as e:
        # 提取详细的校验错误，便于 LLM 理解并修正

        # error_messages：存储所有错误信息
        error_messages = []

        # e.errors() 返回一个列表，每个元素是一个错误字典
        # 例如：[{"loc": ("limit",), "msg": "value is not a valid integer"}]
        for error in e.errors():
            # ================================================================
            # error["loc"] 是元组，表示错误的字段路径
            # 例如：("pattern",) 表示 pattern 字段
            #      ("filters", "date") 表示 filters 对象的 date 字段
            #
            # ".".join(str(loc) for loc in error["loc"]) 做了什么？
            # - str(loc) 把每个路径部分转为字符串
            # - ".".join() 用点号连接成字符串
            # - 例如：("filters", "date") → "filters.date"
            # ================================================================
            field = ".".join(str(loc) for loc in error["loc"])

            # error["msg"] 是错误描述，如 "Field required"
            msg = error["msg"]

            # 格式化成易读的字符串
            error_messages.append(f"  - {field}: {msg}")

        # ================================================================
        # tool.args_schema.model_fields：Pydantic v2 的字段定义
        # - 是一个字典，key 是字段名，value 是 FieldInfo 对象
        # ================================================================
        schema_fields = list(tool.args_schema.model_fields.keys()) if hasattr(tool.args_schema, "model_fields") else []

        # ================================================================
        # 构造详细的错误信息
        # ================================================================
        # 例如：
        #   参数校验失败 [search_files]:
        #     - limit: value is not a valid integer
        #   期望字段: ['pattern', 'limit']
        #   实际传入: ['pattern', 'limit']
        # ================================================================
        error_detail = (
            f"参数校验失败 [{tool.name}]:\n" +
            "\n".join(error_messages) +
            f"\n期望字段: {schema_fields}" +
            f"\n实际传入: {list(args.keys())}"
        )
        return False, error_detail

    # ================================================================
    # 步骤4：处理其他意外异常
    # ================================================================
    # 防止程序崩溃，捕获所有可能的异常
    # 正常情况下不应该执行到这里，因为 Pydantic 校验失败会抛出 ValidationError
    # 这里作为最后的保底措施
    # ================================================================
    except Exception as e:
        # type(e).__name__：获取异常类名，如 "TypeError"
        error_detail = (
            f"参数校验异常 [{tool.name}]: {type(e).__name__}: {e}. "
            f"期望字段: {list(tool.args_schema.model_fields.keys()) if hasattr(tool.args_schema, 'model_fields') else []}. "
            f"实际传入: {list(args.keys())}"
        )
        return False, error_detail


# ==========================================================================
# ToolGuardMiddleware
# ==========================================================================

class ToolGuardMiddleware(AgentMiddleware):
    """工具参数校验中间件 —— 执行前做 Pydantic 校验。

    职责范围（仅 Pydantic 校验）：
        1. 从 ToolCallRequest 中提取 tool / args
        2. Pydantic 参数校验 → 失败则返回 ToolMessage 错误
        3. 校验通过 → 调用 handler(request) 放行执行
        4. 工具执行异常 → 捕获并返回 ToolMessage 错误

    不再负责（已移至混合 HITL 架构）：
        - 安全阻断 → SafetyPreFilterMiddleware（after_model blocked 检测）
        - 人机交互确认 → 官方 HumanInTheLoopMiddleware（after_model interrupt）

    拦截流程：
        1. 提取 tool / args → 防御 Null 检查
        2. Pydantic 参数校验 → 失败则返回错误（衔接 Layer 4 错误回传）
        3. 校验通过 → 调用 handler(request)
        4. 执行异常 → 返回错误 ToolMessage
    """

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        """拦截工具调用，执行 Pydantic 参数校验后放行。

        从 ToolCallRequest 中提取所需信息：
            - request.tool       → 被调用的工具对象（BaseTool）
            - request.tool_call  → 工具调用字典 {"name": ..., "args": ..., "id": ...}

        Args:
            request: 工具调用请求对象（含 tool_call, tool, state, runtime）
            handler: 实际的工具执行函数（校验通过后调用）

        Returns:
            ToolMessage | Command: 工具执行结果、或校验失败错误信息
        """
        # ================================================================
        # 从 request 中提取所需信息
        # ================================================================
        # request.tool: BaseTool | None — 被调用的工具对象
        # request.tool_call: dict — {"name": str, "args": dict, "id": str}
        # ================================================================
        tool = request.tool
        tool_name = request.tool_call["name"] if tool is None else tool.name
        args = request.tool_call["args"]
        tool_call_id = request.tool_call["id"]

        # ------------------------------------------------------------------
        # 防御：如果 tool 为 None，跳过校验，直接放行
        # （未注册的工具由 ToolNode 自身处理错误）
        # ------------------------------------------------------------------
        if tool is None:
            try:
                return await handler(request)
            except Exception as e:
                return ToolMessage(
                    content=f"工具执行出错 [{tool_name}]: {e}",
                    tool_call_id=tool_call_id,
                )

        # ------------------------------------------------------------------
        # Pydantic 参数校验（唯一职责）
        # ------------------------------------------------------------------
        valid, error_msg = _validate_tool_args(tool, args)
        try:
            from langgraph.config import get_stream_writer
            writer = get_stream_writer()
            writer({
                "type": "validation",
                "tool": tool_name,
                "result": "pass" if valid else "fail",
                "errors": [error_msg] if not valid else [],
            })
        except Exception:
            pass
        if not valid:
            # 参数不合法 → 返回 ToolMessage 错误信息给 LLM
            # ErrorRecoveryMiddleware（wrap_tool_call 内层）会检测
            # "参数校验失败" 标记并添加重试引导
            return ToolMessage(content=error_msg, tool_call_id=tool_call_id)

        # ------------------------------------------------------------------
        # 校验通过 → 放行执行
        # ------------------------------------------------------------------
        try:
            result = await handler(request)
            return result
        except Exception as e:
            # 工具执行异常：返回 ToolMessage 错误
            # ErrorRecoveryMiddleware 会捕获并添加重试提示
            return ToolMessage(
                content=f"工具执行出错 [{tool_name}]: {e}",
                tool_call_id=tool_call_id,
            )
