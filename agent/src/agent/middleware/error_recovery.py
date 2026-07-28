"""错误回传自愈中间件（ErrorRecoveryMiddleware）—— 工具调用失败后的闭环修复。

本模块是四层工具可靠性架构**第四层：自愈修复层**的核心。

设计理念：
    工具执行报错 → 不直接给用户报错 → 把错误信息喂回给 LLM → LLM 看到错误
    后第二次生成大概率就是对的 → 这叫「错误回传闭环」

    工具执行完后 → 不假设结果正确 → 让 LLM 做状态反思 → "刚才拿到的结果
    真的解决用户问题了吗？" → 不符合预期 → 重新规划再跑一次

两个机制：

    机制一：错误回传闭环（wrap_tool_call + after_model）
        - 捕获工具执行中的错误（参数错误、API 错误、超时等）
        - 将错误信息结构化后注入到消息流中（作为 ToolMessage 的 error 标记）
        - LLM 看到后自动尝试修正参数并重新调用
        - 最多重试 2 次，防止无限循环

    机制二：状态反思（after_model）
        - 每次工具执行完成后，在 Agent 状态中追加「反思提示」
        - 提示 LLM 评估当前结果是否真正满足用户需求
        - 如果不满足，引导 LLM 重新规划工具调用策略
        - 与 modes/reflect.py 联动：触发反思模式进行深度审查

重试策略：
    - 最多重试 2 次（MAX_RETRIES）
    - 每次重试之间不做无意义等待（LLM 推理本身已有时延）
    - 只对工具调用错误重试（LLM 自身的输出错误不在此范围）
    - 重试时保持原始用户意图不变
    - 重试计数按会话隔离（{user_id}:{thread_id}），存在实例变量 _retry_counts

与 LangChain 内置重试的区别：
    - LangChain 的 retry 是网络层面的重试（API 超时重发）
    - 本模块是语义层面的修复（参数错了 → LLM 看到错误 → 修正参数）

新版 API（类方式 + state_schema）：
    state_schema = AniPetState 让 after_model 钩子收到类型化的 AniPetState。

会话隔离：
    重试计数按 session_key（{user_id}:{thread_id}）隔离。
    不同用户/对话的重试计数互不干扰。
"""

from typing import Any, Callable, Awaitable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

from src.agent.common.context import ContextSchema
from src.agent.common.session import make_session_key
from src.agent.state import AniPetState


# ==========================================================================
# 配置常量
# ==========================================================================

# 每个工具调用的最大重试次数（防止无限修复循环）
MAX_RETRIES = 2

# 是否启用状态反思（工具执行完成后评估结果质量）
ENABLE_REFLECTION = True


# ==========================================================================
# 错误提示生成器
# ==========================================================================

def _get_error_hints(tool_name: str, error_type: str, error_message: str) -> str:
    """根据错误类型和工具名生成针对性的修正提示。

    Args:
        tool_name: 出错的工具名称
        error_type: 异常类名（如 "FileNotFoundError"）
        error_message: 异常消息文本

    Returns:
        str: 人类可读的修正建议
    """
    hint_map = {
        "FileNotFoundError": "文件不存在，请检查路径拼写和大小写，或先使用 list_directory 查看目录内容。",
        "NotADirectoryError": "指定的路径不是目录，请检查路径是否正确。",
        "ValueError": f"参数值不合法: {error_message}。请检查参数格式和取值范围。",
        "TypeError": "参数类型不匹配，请检查传入的参数类型是否符合要求。",
        "TimeoutError": "操作超时，请尝试缩小操作范围（如限制搜索目录、减少文件数量）。",
        "PermissionError": "权限不足，该路径可能受系统保护。请尝试在用户目录（Desktop/Documents/Downloads）内操作。",
        "OSError": f"系统错误: {error_message}。请检查路径、权限和资源是否可用。",
    }

    generic = "请检查参数格式是否正确，或尝试用其他方式完成同样的任务。"

    return hint_map.get(error_type, generic)


# ==========================================================================
# ErrorRecoveryMiddleware
# ==========================================================================

class ErrorRecoveryMiddleware(AgentMiddleware[AniPetState, ContextSchema]):
    """错误回传自愈中间件 —— 工具执行失败后的闭环修复和反思。

    wrap_tool_call 钩子：
        - 捕获工具执行异常
        - 递增重试计数
        - 返回结构化错误信息引导 LLM 修正

    after_model 钩子：
        - 检查本轮工具执行结果
        - 追加反思提示到消息流
        - 引导 LLM 评估结果质量

    会话隔离：
        重试计数按 session_key（{user_id}:{thread_id}）隔离。
        不同用户/对话的重试计数互不干扰。

    新版 API：state_schema = AniPetState 让 after_model 钩子获得完整类型提示。
    """

    state_schema = AniPetState

    def __init__(self):
        """初始化中间件实例。

        创建会话隔离的重试计数字典：
        - 外层 key: session_key（"{user_id}:{thread_id}"）
        - 内层 key: retry_key（"{tool_name}:{sorted_args_str}"）
        - value: int（当前重试次数）
        """
        super().__init__()
        self._retry_counts: dict[str, dict[str, int]] = {}

    # ------------------------------------------------------------------
    # 会话隔离
    # ------------------------------------------------------------------

    @staticmethod
    def _make_session_key(runtime: Runtime[ContextSchema] | None) -> str:
        """从 runtime 和当前 LangGraph 配置中提取会话标识符（委托给公共工具函数）。"""
        return make_session_key(runtime)

    def _get_session_counts(self, runtime: Runtime[ContextSchema] | None) -> dict[str, int]:
        """获取当前会话的重试计数字典，不存在时自动创建。

        Args:
            runtime: LangGraph 运行时上下文

        Returns:
            dict[str, int]: 当前会话的 {retry_key: count} 映射
        """
        session_key = self._make_session_key(runtime)
        if session_key not in self._retry_counts:
            self._retry_counts[session_key] = {}
        return self._retry_counts[session_key]

    @staticmethod
    def _get_retry_key(tool_name: str, args: dict[str, Any]) -> str:
        """生成工具调用的唯一键（用于追踪重试次数）。

        键的组成：工具名 + 参数值的字符串化（稳定的排序）
        相同的调用会被识别为同一重试序列。

        Args:
            tool_name: 工具名称
            args: 参数 dict

        Returns:
            str: 唯一标识符
        """
        args_str = str(sorted((k, str(v)) for k, v in args.items()))
        return f"{tool_name}:{args_str}"

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command]],
    ) -> ToolMessage | Command:
        """包裹工具调用：捕获错误并返回结构化反馈。

        新版 API（LangGraph ToolCallRequest）：
            - request.tool       → 被调用的工具对象（BaseTool | None）
            - request.tool_call  → {"name": ..., "args": ..., "id": ...}
            - request.state      → 当前 Agent 状态
            - request.runtime    → LangGraph 运行时上下文

        错误类型及处理策略：
        - 参数校验错误（来自 ToolGuardMiddleware）: 已包含修正提示 → 追加重试标记
        - 参数类型错误（如日期格式不匹配）: 返回错误 + 期望格式
        - 运行时错误（如文件不存在）: 返回错误 + 可用选项建议
        - 超时（30 秒）: 返回超时提示 + 建议分解任务

        Args:
            request: 工具调用请求对象
            handler: 实际执行函数（接收 ToolCallRequest，返回 ToolMessage | Command）

        Returns:
            ToolMessage | Command: 工具执行结果 or 结构化错误信息
        """
        # 从 request 中提取所需信息
        tool = request.tool
        tool_name = request.tool_call["name"] if tool is None else tool.name
        args = request.tool_call["args"]
        tool_call_id = request.tool_call["id"]
        runtime = request.runtime

        retry_key = self._get_retry_key(tool_name, args)
        # 会话隔离：获取当前会话的重试计数字典
        counts = self._get_session_counts(runtime)
        retry_count = counts.get(retry_key, 0)

        # 超过最大重试次数 → 返回终极错误（不再引导重试）
        if retry_count >= MAX_RETRIES:
            counts.pop(retry_key, None)
            return ToolMessage(
                content=(
                    f"⛔ 工具 [{tool_name}] 已重试 {MAX_RETRIES} 次仍然失败。"
                    f"请尝试其他方法完成任务，或向用户说明当前遇到的技术困难。"
                    f"最后一次使用的参数: {args}"
                ),
                tool_call_id=tool_call_id,
            )

        try:
            # 调用 handler，传入 request 对象
            result = await handler(request)

            # 检查结果是否为 ToolMessage（来自 ToolGuardMiddleware 的校验失败）
            if isinstance(result, ToolMessage):
                content = result.content if hasattr(result, "content") else ""
                # 检测参数校验错误的标记
                if isinstance(content, str) and content.startswith("参数校验失败"):
                    # 递增重试计数
                    counts[retry_key] = retry_count + 1
                    try:
                        from langgraph.config import get_stream_writer
                        writer = get_stream_writer()
                        writer({
                            "type": "recovery",
                            "action": "retry",
                            "tool": tool_name,
                            "attempt": retry_count + 1,
                            "error": content,
                        })
                    except Exception:
                        pass
                    return ToolMessage(
                        content=(
                            f"❌ {content}\n"
                            f"[重试 {retry_count + 1}/{MAX_RETRIES}] "
                            f"请分析错误原因，修正参数后重新调用。"
                        ),
                        tool_call_id=tool_call_id,
                    )

                # 检测工具执行错误的标记
                if isinstance(content, str) and content.startswith("工具执行出错"):
                    counts[retry_key] = retry_count + 1
                    try:
                        from langgraph.config import get_stream_writer
                        writer = get_stream_writer()
                        writer({
                            "type": "recovery",
                            "action": "retry",
                            "tool": tool_name,
                            "attempt": retry_count + 1,
                            "error": content,
                        })
                    except Exception:
                        pass
                    return ToolMessage(
                        content=(
                            f"❌ {content}\n"
                            f"[重试 {retry_count + 1}/{MAX_RETRIES}] "
                            f"请分析错误原因，尝试修正后重试。如需帮助，考虑换一种方式完成任务。"
                        ),
                        tool_call_id=tool_call_id,
                    )

                # 检测用户拒绝或安全禁止的标记（不重试，直接返回）
                if isinstance(content, str) and (
                    "用户取消了操作" in content or "操作被安全策略禁止" in content
                ):
                    return result

            # 工具执行成功 → 清除重试计数
            counts.pop(retry_key, None)
            return result

        except Exception as e:
            # 未捕获的异常 → 包装为结构化错误
            counts[retry_key] = retry_count + 1
            error_type = type(e).__name__
            error_message = str(e)

            # 根据错误类型给出不同的修正提示
            hints = _get_error_hints(tool_name, error_type, error_message)

            try:
                from langgraph.config import get_stream_writer
                writer = get_stream_writer()
                writer({
                    "type": "recovery",
                    "action": "retry",
                    "tool": tool_name,
                    "attempt": retry_count + 1,
                    "error": f"{error_type}: {error_message}",
                })
            except Exception:
                pass

            return ToolMessage(
                content=(
                    f"❌ 工具执行异常 [{tool_name}]\n"
                    f"错误类型: {error_type}\n"
                    f"错误信息: {error_message}\n"
                    f"修正提示: {hints}\n"
                    f"[重试 {retry_count + 1}/{MAX_RETRIES}] "
                    f"请根据上述错误信息和修正提示，调整参数后重新调用。"
                ),
                tool_call_id=tool_call_id,
            )

    async def aafter_model(
        self,
        state: AniPetState,
        runtime: Runtime[ContextSchema],
    ) -> dict[str, Any] | None:
        """LLM 推理完成后：仅在全部工具调用执行完毕后注入反思提示。

        重要约束（OpenAI API 要求）：
        ToolMessages 必须紧跟在 AIMessage(tool_calls) 之后，中间不能插入
        任何非 ToolMessage（如 HumanMessage）。因此，如果最新的 AIMessage
        仍有 tool_call 尚未获得 ToolMessage 响应（即 ToolNode 尚未执行），
        绝不能注入反思 HumanMessage，否则会被插入在 AIMessage 和 ToolMessage
        之间，导致 OpenAI API 400 错误。

        反思内容：
        - 刚才的工具调用真正解决了用户的问题吗？
        - 如果有工具调用失败，是否尝试了替代方案？
        - 如果结果不完整，还需要什么额外的操作？

        Args:
            state: 当前 Agent 状态（AniPetState）
            runtime: 运行时上下文

        Returns:
            dict | None: 包含反思提示的状态更新，或 None（不注入）
        """
        if not ENABLE_REFLECTION:
            return None

        messages = state["messages"]
        if not messages:
            return None

        # ----------------------------------------------------------------
        # 步骤 1：检查是否存在待执行的 tool_calls（ToolNode 尚未运行）
        # ----------------------------------------------------------------
        # 找到最新的带 tool_calls 的 AIMessage
        last_ai_msg = next(
            (msg for msg in reversed(messages) if isinstance(msg, AIMessage)),
            None,
        )
        has_pending_tool_calls = False
        if last_ai_msg and last_ai_msg.tool_calls:
            # 收集该 AIMessage 之后所有消息的 tool_call_id
            ai_index = messages.index(last_ai_msg)
            subsequent_msg_ids: set[str] = set()
            for msg in messages[ai_index + 1:]:
                tc_id = getattr(msg, "tool_call_id", None)
                if tc_id:
                    subsequent_msg_ids.add(tc_id)

            # 如果存在未获得 ToolMessage 的 tool_call → ToolNode 尚未执行
            for tc in last_ai_msg.tool_calls:
                if tc["id"] not in subsequent_msg_ids:
                    has_pending_tool_calls = True
                    break

        if has_pending_tool_calls:
            return None  # ToolNode 尚未执行 → 不注入反思，避免打破消息连续性

        # ----------------------------------------------------------------
        # 步骤 2：检查是否有工具调用结果（已全部执行完毕）
        # ----------------------------------------------------------------
        has_tool_results = False
        has_errors = False
        for msg in reversed(messages[-6:]):  # 检查最近 6 条消息
            content = msg.content if hasattr(msg, "content") else ""
            if isinstance(content, str):
                if "工具执行" in content or "[重试" in content:
                    has_errors = True
                    has_tool_results = True
                    break
            # ToolMessage 通常携带 tool_call_id
            if hasattr(msg, "tool_call_id") and msg.tool_call_id:
                has_tool_results = True
                break

        if not has_tool_results:
            return None  # 没有工具调用 → 不注入反思

        # ----------------------------------------------------------------
        # 步骤 3：构建反思提示
        # ----------------------------------------------------------------
        if has_errors:
            reflection_prompt = (
                "【自检】上一次工具调用出现了错误。请评估：\n"
                "1. 刚才的错误是否可以修正参数后重试？\n"
                "2. 是否有替代工具可以完成同样的任务？\n"
                "3. 如果都无法解决，请向用户诚实地说明当前遇到的困难。"
            )
        else:
            reflection_prompt = (
                "【自检】上一次工具调用已执行。请快速评估：\n"
                "1. 刚才拿到的结果真的解决了用户的问题吗？\n"
                "2. 是否还有遗漏的步骤需要补充？\n"
                "3. 如果已完全解决，直接总结结果即可。如果不够，请继续调用工具补充。"
            )

        try:
            from langgraph.config import get_stream_writer
            writer = get_stream_writer()
            writer({
                "type": "recovery",
                "action": "reflection",
                "reason": "error_review" if has_errors else "success_check",
            })
        except Exception:
            pass

        # 通过返回 messages 追加反思提示（作为 HumanMessage 注入下一轮 LLM 推理）
        return {
            "messages": [HumanMessage(content=reflection_prompt)],
        }
