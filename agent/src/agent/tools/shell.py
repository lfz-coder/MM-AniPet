"""
Shell command execution tool with real-time streaming output.

v2: Uses subprocess.Popen with async line-by-line stdout/stderr reading
    and LangGraph get_stream_writer() for real-time output streaming.
"""

import asyncio
import logging
import time
from typing import Any
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer

logger = logging.getLogger(__name__)

TIMEOUT = 30  # seconds


class RunShellInput(BaseModel):
    command: str = Field(description="Shell command to execute")


async def _read_stream(stream, stream_name: str, writer) -> list[str]:
    """Read lines from a subprocess stream asynchronously, emitting each line."""
    lines: list[str] = []
    while True:
        line = await asyncio.to_thread(stream.readline)
        if not line:
            break
        line = line.rstrip('\n').rstrip('\r')
        lines.append(line)
        try:
            writer({"type": "shell_output", "stream": stream_name, "line": line})
        except Exception:
            pass
    return lines


@tool(args_schema=RunShellInput)
async def run_shell(command: str) -> str:
    """Execute a shell command with real-time output streaming.

    Runs the given command in a subprocess and streams stdout/stderr
    line-by-line to the frontend via LangGraph custom streaming.
    30-second timeout. Returns combined output at completion.
    """
    writer = get_stream_writer()
    start_time = time.time()

    # Emit start event
    try:
        writer({
            "type": "tool_progress",
            "tool": "shell",
            "stage": "running",
            "command": command[:200],
        })
    except Exception:
        pass

    try:
        # Use Popen for line-by-line streaming
        import subprocess
        process = subprocess.Popen(
            command,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
        )

        # Read stdout and stderr concurrently
        stdout_lines, stderr_lines = await asyncio.gather(
            _read_stream(process.stdout, "stdout", writer),
            _read_stream(process.stderr, "stderr", writer),
        )

        # Wait for process to complete with timeout
        try:
            returncode = await asyncio.to_thread(process.wait, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            await asyncio.to_thread(process.wait)
            elapsed = (time.time() - start_time) * 1000
            try:
                writer({
                    "type": "tool_progress",
                    "tool": "shell",
                    "stage": "timeout",
                    "elapsed_ms": int(elapsed),
                })
            except Exception:
                pass
            return f"Command timed out after {TIMEOUT}s\n\nStdout:\n" + "\n".join(stdout_lines)

        elapsed = (time.time() - start_time) * 1000

        # Emit done event
        try:
            writer({
                "type": "tool_progress",
                "tool": "shell",
                "stage": "done",
                "exit_code": returncode,
                "elapsed_ms": int(elapsed),
            })
        except Exception:
            pass

        result_parts = []
        if stdout_lines:
            result_parts.append("Stdout:\n" + "\n".join(stdout_lines))
        if stderr_lines:
            result_parts.append("Stderr:\n" + "\n".join(stderr_lines))
        if not result_parts:
            result_parts.append(f"(exit code: {returncode})")

        return "\n\n".join(result_parts)

    except FileNotFoundError:
        elapsed = (time.time() - start_time) * 1000
        try:
            writer({
                "type": "tool_progress",
                "tool": "shell",
                "stage": "error",
                "error": f"Command not found: {command.split()[0] if command.split() else command}",
            })
        except Exception:
            pass
        return f"Command not found: {command}"
    except Exception as e:
        elapsed = (time.time() - start_time) * 1000
        try:
            writer({
                "type": "tool_progress",
                "tool": "shell",
                "stage": "error",
                "error": str(e)[:200],
            })
        except Exception:
            pass
        return f"Shell error: {e}"
