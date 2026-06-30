"""Unit tests for AgentTraceMiddleware — token tracking and budget control."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.agent.middleware.trace import (
    AgentTraceMiddleware,
    _extract_token_usage,
    _detect_error_markers,
    MAX_TOKEN_BUDGET,
    BUDGET_WARNING_RATIO,
    RESULT_PREVIEW_MAX_CHARS,
    TRACE_RECORD_MAX_COUNT,
)


# ==========================================================================
# _extract_token_usage 测试
# ==========================================================================


class TestExtractTokenUsage:
    """测试 _extract_token_usage 的多 provider 兼容性。"""

    def test_langchain_usage_metadata_dict(self):
        """LangChain 标准 usage_metadata（dict 格式）。"""
        msg = AIMessage(content="hello")
        msg.usage_metadata = {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
        }
        result = _extract_token_usage(msg)
        assert result["input_tokens"] == 100
        assert result["output_tokens"] == 50
        assert result["total_tokens"] == 150

    def test_langchain_usage_metadata_object(self):
        """LangChain 标准 usage_metadata（Pydantic 对象格式）。"""

        class FakeUsageMetadata:
            input_tokens = 200
            output_tokens = 80
            total_tokens = 280

        msg = AIMessage(content="hello")
        msg.usage_metadata = FakeUsageMetadata()
        result = _extract_token_usage(msg)
        assert result["input_tokens"] == 200
        assert result["output_tokens"] == 80
        assert result["total_tokens"] == 280

    def test_deepseek_format(self):
        """DeepSeek/OpenAI 格式 response_metadata["token_usage"]。"""
        msg = AIMessage(content="hello")
        msg.response_metadata = {
            "token_usage": {
                "prompt_tokens": 300,
                "completion_tokens": 120,
                "total_tokens": 420,
            }
        }
        result = _extract_token_usage(msg)
        assert result["input_tokens"] == 300
        assert result["output_tokens"] == 120
        assert result["total_tokens"] == 420

    def test_openai_format(self):
        """OpenAI 格式（input_tokens / output_tokens 键名）。"""
        msg = AIMessage(content="hello")
        msg.response_metadata = {
            "token_usage": {
                "input_tokens": 400,
                "output_tokens": 150,
                "total_tokens": 550,
            }
        }
        result = _extract_token_usage(msg)
        assert result["input_tokens"] == 400
        assert result["output_tokens"] == 150
        assert result["total_tokens"] == 550

    def test_anthropic_format(self):
        """Anthropic 格式 response_metadata["usage"]。"""
        msg = AIMessage(content="hello")
        msg.response_metadata = {
            "usage": {
                "input_tokens": 500,
                "output_tokens": 200,
            }
        }
        result = _extract_token_usage(msg)
        assert result["input_tokens"] == 500
        assert result["output_tokens"] == 200
        assert result["total_tokens"] is None  # Anthropic 顶层一般没 total

    def test_missing_all(self):
        """没有任何 token 元数据时返回 None 值。"""
        msg = AIMessage(content="hello")
        result = _extract_token_usage(msg)
        assert result["input_tokens"] is None
        assert result["output_tokens"] is None
        assert result["total_tokens"] is None

    def test_usage_metadata_takes_priority(self):
        """usage_metadata 优先级高于 response_metadata。"""
        msg = AIMessage(content="hello")
        msg.usage_metadata = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        msg.response_metadata = {"token_usage": {"prompt_tokens": 999, "completion_tokens": 999}}
        result = _extract_token_usage(msg)
        # usage_metadata 优先
        assert result["input_tokens"] == 10
        assert result["output_tokens"] == 5


# ==========================================================================
# _detect_error_markers 测试
# ==========================================================================


class TestDetectErrorMarkers:
    """测试 _detect_error_markers 的错误检测能力。"""

    def test_detect_blocked(self):
        result = _detect_error_markers("⛔ 操作被安全策略禁止 [delete_file]。")
        assert result == "permission"

    def test_detect_validation_error(self):
        result = _detect_error_markers("参数校验失败 [write_file]: path is required")
        assert result == "invalid_params"

    def test_detect_tool_error(self):
        result = _detect_error_markers("❌ 工具执行出错 [run_shell]: timeout")
        assert result == "timeout"  # timeout 在 permission 之后匹配

    def test_detect_shell_exit_code(self):
        result = _detect_error_markers("Command failed with exit code: 1")
        assert result == "shell_error"

    def test_no_error(self):
        result = _detect_error_markers("File read successfully. Content: Hello World")
        assert result is None

    def test_empty_content(self):
        result = _detect_error_markers("")
        assert result is None


# ==========================================================================
# AgentTraceMiddleware 核心逻辑测试
# ==========================================================================


class TestAgentTraceMiddleware:
    """测试 AgentTraceMiddleware 的三个钩子。"""

    @pytest.fixture
    def middleware(self):
        return AgentTraceMiddleware()

    # ── 辅助：构造模拟 Runtime ──────────────────────────────────

    def _make_runtime(self, user_id="test_user", thread_id="test_thread"):
        """构造模拟 Runtime 对象。"""
        runtime = MagicMock()
        runtime.context = {"user_id": user_id, "pet_name": "小麦"}
        configurable = {"thread_id": thread_id}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": configurable}
            yield runtime

    # ==================================================================
    # _make_session_key
    # ==================================================================

    def test_session_key_format(self, middleware):
        """session_key 格式为 'user_id:thread_id'。"""
        runtime = MagicMock()
        runtime.context = {"user_id": "alice"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "abc123"}}
            key = middleware._make_session_key(runtime)
        assert key == "alice:abc123"

    def test_session_key_defaults(self, middleware):
        """runtime 和 config 不可用时使用默认值。"""
        key = middleware._make_session_key(None)
        assert key == "default:default"

    # ==================================================================
    # abefore_model — 预算检查
    # ==================================================================

    @pytest.mark.asyncio
    async def test_before_model_normal_budget(self, middleware):
        """预算充足时不注入消息。"""
        state = {
            "messages": [],
            "_trace_token_budget_remaining": MAX_TOKEN_BUDGET,  # 100k
            "_trace_turn_number": 0,
        }
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.abefore_model(state, runtime)
        assert result is not None
        assert "_trace_turn_number" in result
        assert result["_trace_turn_number"] == 1
        assert "messages" not in result  # 没有警告消息

    @pytest.mark.asyncio
    async def test_before_model_budget_exceeded(self, middleware):
        """预算耗尽时注入熔断 HumanMessage。"""
        state = {
            "messages": [],
            "_trace_token_budget_remaining": 0,
            "_trace_turn_number": 5,
        }
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.abefore_model(state, runtime)
        assert result is not None
        assert "messages" in result
        msgs = result["messages"]
        assert len(msgs) == 1
        assert isinstance(msgs[0], HumanMessage)
        assert "预算耗尽" in msgs[0].content
        assert result["_defense_intervention"] == "token_budget_exceeded"

    @pytest.mark.asyncio
    async def test_before_model_below_warning(self, middleware):
        """预算低于 20% 时注入警告 HumanMessage。"""
        warning_threshold = int(MAX_TOKEN_BUDGET * (1 - BUDGET_WARNING_RATIO))
        state = {
            "messages": [],
            "_trace_token_budget_remaining": warning_threshold,  # 正好 20%
            "_trace_turn_number": 10,
        }
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.abefore_model(state, runtime)
        assert result is not None
        assert "messages" in result
        msgs = result["messages"]
        assert len(msgs) == 1
        assert "预算预警" in msgs[0].content

    @pytest.mark.asyncio
    async def test_before_model_turn_increments(self, middleware):
        """轮次正确递增。"""
        state = {
            "messages": [],
            "_trace_token_budget_remaining": MAX_TOKEN_BUDGET,
            "_trace_turn_number": 7,
        }
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.abefore_model(state, runtime)
        assert result["_trace_turn_number"] == 8

    @pytest.mark.asyncio
    async def test_before_model_default_budget(self, middleware):
        """state 中无预算字段时初始化为 MAX_TOKEN_BUDGET。"""
        state = {"messages": []}
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.abefore_model(state, runtime)
        assert result["_trace_token_budget_remaining"] == MAX_TOKEN_BUDGET
        assert result["_trace_turn_number"] == 1

    # ==================================================================
    # aafter_model — token 提取 + trace 组装
    # ==================================================================

    @pytest.mark.asyncio
    async def test_after_model_creates_trace_record(self, middleware):
        """after_model 创建格式正确的 trace 记录。"""
        ai_msg = AIMessage(content="我来帮你读取文件")
        ai_msg.usage_metadata = {"input_tokens": 500, "output_tokens": 50, "total_tokens": 550}
        state = {
            "messages": [HumanMessage(content="读文件"), ai_msg],
            "_trace_token_budget_remaining": 10000,
            "_trace_turn_number": 3,
            "_trace_records": [],
        }
        # 模拟 before_model 设置了 turn_start_time
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.5  # 0.5s 前
        middleware._pending_tool_calls[session_key] = []

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        assert result is not None
        records = result["_trace_records"]
        assert len(records) == 1
        r = records[0]
        assert r["turn"] == 3
        assert "timestamp" in r
        assert r["model"]["input_tokens"] == 500
        assert r["model"]["output_tokens"] == 50
        assert r["model"]["total_tokens"] == 550
        assert r["model"]["latency_ms"] is not None
        assert isinstance(r["tool_calls"], list)
        assert r["budget_remaining"] == 9450  # 10000 - 550

    @pytest.mark.asyncio
    async def test_after_model_deducts_budget(self, middleware):
        """after_model 正确扣除 token 预算。"""
        ai_msg = AIMessage(content="ok")
        ai_msg.usage_metadata = {"input_tokens": 300, "output_tokens": 80, "total_tokens": 380}
        state = {
            "messages": [HumanMessage(content="hi"), ai_msg],
            "_trace_token_budget_remaining": 500,
            "_trace_turn_number": 2,
            "_trace_records": [],
        }
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.1
        middleware._pending_tool_calls[session_key] = []

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        assert result["_trace_token_budget_remaining"] == 120  # 500 - 380

    @pytest.mark.asyncio
    async def test_after_model_budget_floor_zero(self, middleware):
        """预算不会扣成负数。"""
        ai_msg = AIMessage(content="ok")
        ai_msg.usage_metadata = {"input_tokens": 800, "output_tokens": 300, "total_tokens": 1100}
        state = {
            "messages": [HumanMessage(content="hi"), ai_msg],
            "_trace_token_budget_remaining": 100,
            "_trace_turn_number": 2,
            "_trace_records": [],
        }
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.1
        middleware._pending_tool_calls[session_key] = []

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        assert result["_trace_token_budget_remaining"] == 0  # 不能低于 0

    @pytest.mark.asyncio
    async def test_after_model_no_aimessage(self, middleware):
        """没有 AIMessage 时返回 None。"""
        state = {
            "messages": [HumanMessage(content="hi")],
            "_trace_turn_number": 1,
        }
        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)
        assert result is None

    @pytest.mark.asyncio
    async def test_after_model_missing_token_data(self, middleware):
        """token 数据缺失时不扣减预算但正常记录。"""
        ai_msg = AIMessage(content="hello")  # 无 usage_metadata / response_metadata
        state = {
            "messages": [HumanMessage(content="hi"), ai_msg],
            "_trace_token_budget_remaining": 5000,
            "_trace_turn_number": 1,
            "_trace_records": [],
        }
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.1
        middleware._pending_tool_calls[session_key] = []

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        r = result["_trace_records"][0]
        assert r["model"]["input_tokens"] is None
        assert r["model"]["output_tokens"] is None
        assert r["model"]["total_tokens"] is None
        # 缺失时不扣减预算
        assert result["_trace_token_budget_remaining"] == 5000

    @pytest.mark.asyncio
    async def test_after_model_trim_old_records(self, middleware):
        """超过 TRACE_RECORD_MAX_COUNT 时裁剪旧记录。"""
        ai_msg = AIMessage(content="ok")
        ai_msg.usage_metadata = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        existing = [{"turn": i, "stale": True} for i in range(TRACE_RECORD_MAX_COUNT + 10)]
        state = {
            "messages": [HumanMessage(content="hi"), ai_msg],
            "_trace_token_budget_remaining": 10000,
            "_trace_turn_number": 99,
            "_trace_records": existing,
        }
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.1
        middleware._pending_tool_calls[session_key] = []

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        records = result["_trace_records"]
        assert len(records) == TRACE_RECORD_MAX_COUNT
        # 原 60 条 + 新增 1 条 = 61，保留最后 50 条 → 跳过前 11 条
        assert records[0]["turn"] == 11

    @pytest.mark.asyncio
    async def test_after_model_includes_tool_calls(self, middleware):
        """after_model 组装时包含 wrap_tool_call 记录的工具调用。"""
        ai_msg = AIMessage(content="done")
        ai_msg.usage_metadata = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
        state = {
            "messages": [HumanMessage(content="do it"), ai_msg],
            "_trace_token_budget_remaining": 5000,
            "_trace_turn_number": 4,
            "_trace_records": [],
        }
        session_key = "u1:t1"
        middleware._turn_start_times[session_key] = time.time() - 0.5
        middleware._pending_tool_calls[session_key] = [
            {
                "name": "read_file",
                "args": {"path": "/tmp/test.txt"},
                "id": "call_001",
                "result_preview": "Hello World",
                "status": "success",
                "latency_ms": 12.3,
                "error_type": None,
            },
            {
                "name": "write_file",
                "args": {"path": "/tmp/out.txt"},
                "id": "call_002",
                "result_preview": "❌ 参数校验失败",
                "status": "error",
                "latency_ms": 5.1,
                "error_type": "invalid_params",
            },
        ]

        runtime = MagicMock()
        runtime.context = {"user_id": "u1"}
        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.aafter_model(state, runtime)

        r = result["_trace_records"][0]
        assert len(r["tool_calls"]) == 2
        assert r["tool_calls"][0]["name"] == "read_file"
        assert r["tool_calls"][0]["status"] == "success"
        assert r["tool_calls"][1]["name"] == "write_file"
        assert r["tool_calls"][1]["status"] == "error"
        assert r["tool_calls"][1]["error_type"] == "invalid_params"

    # ==================================================================
    # awrap_tool_call — 工具调用记录
    # ==================================================================

    @pytest.mark.asyncio
    async def test_wrap_tool_call_success(self, middleware):
        """成功执行的工具被正确记录。"""
        request = MagicMock()
        request.tool_call = {
            "name": "read_file",
            "args": {"path": "/tmp/test.txt"},
            "id": "call_abc",
        }
        request.runtime = MagicMock()
        request.runtime.context = {"user_id": "u1"}

        tool_msg = ToolMessage(content="File contents here", tool_call_id="call_abc")
        handler = AsyncMock(return_value=tool_msg)

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.awrap_tool_call(request, handler)

        assert result is tool_msg  # 原样返回
        pending = middleware._pending_tool_calls.get("u1:t1", [])
        assert len(pending) == 1
        assert pending[0]["name"] == "read_file"
        assert pending[0]["args"]["path"] == "/tmp/test.txt"
        assert pending[0]["id"] == "call_abc"
        assert pending[0]["status"] == "success"
        assert pending[0]["error_type"] is None
        assert pending[0]["latency_ms"] is not None

    @pytest.mark.asyncio
    async def test_wrap_tool_call_error(self, middleware):
        """工具执行出错时记录错误信息。"""
        request = MagicMock()
        request.tool_call = {
            "name": "run_shell",
            "args": {"command": "rm -rf /"},
            "id": "call_err",
        }
        request.runtime = MagicMock()
        request.runtime.context = {"user_id": "u1"}

        tool_msg = ToolMessage(
            content="❌ 工具执行出错 [run_shell]: permission denied",
            tool_call_id="call_err",
        )
        handler = AsyncMock(return_value=tool_msg)

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            result = await middleware.awrap_tool_call(request, handler)

        pending = middleware._pending_tool_calls.get("u1:t1", [])
        assert pending[0]["status"] == "error"
        assert pending[0]["error_type"] == "permission"

    @pytest.mark.asyncio
    async def test_wrap_tool_call_truncates_long_args(self, middleware):
        """过长的参数被截断以避免撑大 state。"""
        long_content = "A" * (RESULT_PREVIEW_MAX_CHARS + 100)
        request = MagicMock()
        request.tool_call = {
            "name": "write_file",
            "args": {"path": "/tmp/test.txt", "content": long_content},
            "id": "call_long",
        }
        request.runtime = MagicMock()
        request.runtime.context = {"user_id": "u1"}

        tool_msg = ToolMessage(content="ok", tool_call_id="call_long")
        handler = AsyncMock(return_value=tool_msg)

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            await middleware.awrap_tool_call(request, handler)

        pending = middleware._pending_tool_calls.get("u1:t1", [])
        recorded_content = pending[0]["args"]["content"]
        assert len(recorded_content) == RESULT_PREVIEW_MAX_CHARS + 3  # 原始长度 + "..."
        assert recorded_content.endswith("...")

    @pytest.mark.asyncio
    async def test_wrap_tool_call_truncates_long_result(self, middleware):
        """过长的工具结果被截断。"""
        long_result = "B" * (RESULT_PREVIEW_MAX_CHARS + 200)
        request = MagicMock()
        request.tool_call = {
            "name": "read_file",
            "args": {"path": "/tmp/large.txt"},
            "id": "call_large",
        }
        request.runtime = MagicMock()
        request.runtime.context = {"user_id": "u1"}

        tool_msg = ToolMessage(content=long_result, tool_call_id="call_large")
        handler = AsyncMock(return_value=tool_msg)

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            await middleware.awrap_tool_call(request, handler)

        pending = middleware._pending_tool_calls.get("u1:t1", [])
        assert len(pending[0]["result_preview"]) <= RESULT_PREVIEW_MAX_CHARS

    @pytest.mark.asyncio
    async def test_wrap_tool_call_exception(self, middleware):
        """工具抛出异常时记录并重新抛出。"""
        request = MagicMock()
        request.tool_call = {
            "name": "crash_tool",
            "args": {},
            "id": "call_crash",
        }
        request.runtime = MagicMock()
        request.runtime.context = {"user_id": "u1"}

        handler = AsyncMock(side_effect=ValueError("something went wrong"))

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t1"}}
            with pytest.raises(ValueError, match="something went wrong"):
                await middleware.awrap_tool_call(request, handler)

        # 即使异常也记录了
        pending = middleware._pending_tool_calls.get("u1:t1", [])
        assert len(pending) == 1
        assert pending[0]["name"] == "crash_tool"
        assert pending[0]["status"] == "error"
        assert "something went wrong" in pending[0]["result_preview"]

    @pytest.mark.asyncio
    async def test_wrap_tool_call_session_isolation(self, middleware):
        """不同 session 的工具调用记录到不同 key。"""
        # Session 1
        request1 = MagicMock()
        request1.tool_call = {"name": "tool_a", "args": {}, "id": "c1"}
        request1.runtime = MagicMock()
        request1.runtime.context = {"user_id": "user_a"}
        handler = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="c1"))

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t_a"}}
            await middleware.awrap_tool_call(request1, handler)

        # Session 2
        request2 = MagicMock()
        request2.tool_call = {"name": "tool_b", "args": {}, "id": "c2"}
        request2.runtime = MagicMock()
        request2.runtime.context = {"user_id": "user_b"}
        handler2 = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="c2"))

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t_b"}}
            await middleware.awrap_tool_call(request2, handler2)

        assert middleware._pending_tool_calls["user_a:t_a"][0]["name"] == "tool_a"
        assert middleware._pending_tool_calls["user_b:t_b"][0]["name"] == "tool_b"


# ==========================================================================
# 集成场景测试
# ==========================================================================


class TestTraceIntegration:
    """测试完整一轮 before_model → LLM → after_model → tool_calls 流程。"""

    @pytest.mark.asyncio
    async def test_full_turn_trace(self):
        """完整一轮的 trace 记录包含所有数据。"""
        mw = AgentTraceMiddleware()
        runtime = MagicMock()
        runtime.context = {"user_id": "alice"}

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t_full"}}
            session_key = "alice:t_full"

            # --- before_model ---
            state = {"messages": []}
            before_result = await mw.abefore_model(state, runtime)
            assert before_result["_trace_turn_number"] == 1
            state.update(before_result)

            # --- wrap_tool_call (两个工具) ---
            def make_request(name, tool_id):
                r = MagicMock()
                r.tool_call = {"name": name, "args": {"path": f"/tmp/{name}"}, "id": tool_id}
                r.runtime = runtime
                return r

            h1 = AsyncMock(return_value=ToolMessage(content="result A", tool_call_id="c1"))
            h2 = AsyncMock(return_value=ToolMessage(content="result B", tool_call_id="c2"))

            await mw.awrap_tool_call(make_request("tool_a", "c1"), h1)
            await mw.awrap_tool_call(make_request("tool_b", "c2"), h2)

            # --- after_model ---
            ai_msg = AIMessage(content="done")
            ai_msg.usage_metadata = {"input_tokens": 300, "output_tokens": 50, "total_tokens": 350}
            state["messages"] = [HumanMessage(content="task"), ai_msg]
            after_result = await mw.aafter_model(state, runtime)

            # --- 验证 ---
            records = after_result["_trace_records"]
            assert len(records) == 1
            r = records[0]
            assert r["turn"] == 1
            assert r["model"]["total_tokens"] == 350
            assert len(r["tool_calls"]) == 2
            assert r["tool_calls"][0]["name"] == "tool_a"
            assert r["tool_calls"][1]["name"] == "tool_b"
            assert r["budget_remaining"] == MAX_TOKEN_BUDGET - 350

    @pytest.mark.asyncio
    async def test_multi_turn_budget_tracking(self):
        """多轮累积预算正确递减。"""
        mw = AgentTraceMiddleware()
        runtime = MagicMock()
        runtime.context = {"user_id": "alice"}

        with patch("src.agent.middleware.trace.get_config") as mock_config:
            mock_config.return_value = {"configurable": {"thread_id": "t_multi"}}
            session_key = "alice:t_multi"

            state = {"messages": []}

            # Turn 1
            b1 = await mw.abefore_model(state, runtime)
            state.update(b1)
            state["messages"] = [
                HumanMessage(content="hi"),
                AIMessage(content="hello", usage_metadata={"input_tokens": 100, "output_tokens": 30, "total_tokens": 130}),
            ]
            mw._turn_start_times[session_key] = time.time() - 0.1
            mw._pending_tool_calls[session_key] = []
            a1 = await mw.aafter_model(state, runtime)
            state.update(a1)
            assert state["_trace_token_budget_remaining"] == MAX_TOKEN_BUDGET - 130

            # Turn 2
            b2 = await mw.abefore_model(state, runtime)
            state.update(b2)
            state["messages"] = [
                HumanMessage(content="hi"),
                AIMessage(content="hello", usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70}),
            ]
            state["messages"] = [
                HumanMessage(content="next"),
                AIMessage(content="ok", usage_metadata={"input_tokens": 200, "output_tokens": 40, "total_tokens": 240}),
            ]
            mw._turn_start_times[session_key] = time.time() - 0.1
            mw._pending_tool_calls[session_key] = []
            a2 = await mw.aafter_model(state, runtime)
            state.update(a2)
            assert state["_trace_token_budget_remaining"] == MAX_TOKEN_BUDGET - 130 - 240

            assert len(state["_trace_records"]) == 2
            assert state["_trace_records"][0]["turn"] == 1
            assert state["_trace_records"][1]["turn"] == 2
