"""文件操作工具 —— 文件的读取、写入、搜索、移动、删除和目录创建。

本模块提供 AniPet 智能体的文件系统操作能力，所有路径操作都：
- 自动展开用户目录（~ → /home/user 或 C:/Users/...）
- 解析为绝对路径（防止相对路径遍历攻击）
- 受 SafetyGuard 安全策略约束（路径黑名单、大小限制等）

安全限制：
- 最大读取大小：50MB（MAX_READ_SIZE），防止 OOM
- 路径安全性由调用方（安全节点）保证，本模块不重复检查
"""

import asyncio
import os
import shutil
import glob as globmod
from pathlib import Path

from typing import Optional
from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langgraph.config import get_stream_writer

# 辅助函数：将路径展开并标准化为绝对路径，不使用 Path.resolve()。
# Path.resolve() 内部会调用 os.getcwd()，在 ASGI 事件循环中触发
# LangGraph 的阻塞调用检测。os.path.normpath 是纯字符串操作，
# 同样能处理 ~、..、斜杠规范化，但不触及文件系统。
def _resolve_path(p: str) -> Path:
    return Path(os.path.normpath(os.path.expanduser(p)))

# 最大文件读取大小：50MB，防止大文件导致内存溢出
MAX_READ_SIZE = 50 * 1024**2


# ---------------------------------------------------------------------------
# Pydantic 输入模型 —— 为每个工具定义类型安全的参数结构
# ---------------------------------------------------------------------------


class ReadFileInput(BaseModel):
    """read_file 工具的参数模型。"""
    path: str = Field(description="文件路径，支持 ~ 用户目录简写")


class WriteFileInput(BaseModel):
    """write_file 工具的参数模型。"""
    path: str = Field(description="目标文件路径（支持 ~ 用户目录简写）。文件不存在时会自动新建，父目录不存在也会自动创建。")
    content: str = Field(description="要写入的文本内容")


class CreateDirectoryInput(BaseModel):
    """create_directory 工具的参数模型。"""
    path: str = Field(description="要创建的目录路径，支持 ~ 用户目录简写")


class ListDirectoryInput(BaseModel):
    """list_directory 工具的参数模型。"""
    path: str = Field(description="目录路径，支持 ~ 用户目录简写")
    recursive: bool = Field(default=False, description="是否递归列出所有子目录内容")


class SearchFilesInput(BaseModel):
    """search_files 工具的参数模型。"""
    directory: str = Field(description="搜索根目录的绝对路径")
    pattern: Optional[str] = Field(default=None, description="glob 文件名模式，如 *.txt、**/*.md")
    content: Optional[str] = Field(default=None, description="文件内容关键词，大小写不敏感搜索")


class MoveFileInput(BaseModel):
    """move_file 工具的参数模型。"""
    source: str = Field(description="源文件路径，支持 ~ 用户目录简写")
    destination: str = Field(description="目标文件路径，支持 ~ 用户目录简写")


class DeleteFileInput(BaseModel):
    """delete_file 工具的参数模型。"""
    path: str = Field(description="要删除的文件路径，支持 ~ 用户目录简写")


# ---------------------------------------------------------------------------
# @tool 装饰的工具函数
# ---------------------------------------------------------------------------


@tool(args_schema=ReadFileInput)
async def read_file(path: str) -> str:
    """读取文件内容（UTF-8 编码，非阻塞异步）。

    读取前检查：
    1. 文件是否存在
    2. 文件大小是否超过 MAX_READ_SIZE（50MB）

    使用 asyncio.to_thread 将文件 I/O 卸载到线程池，
    避免阻塞 ASGI 事件循环（不会影响其他并发请求）。

    Args:
        path: 文件路径（支持 ~ 用户目录简写）

    Returns:
        str: 文件的完整文本内容（UTF-8 解码，解码错误用替换字符）

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件超过 50MB 大小限制
    """
    p = _resolve_path(path)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "read_file", "stage": "reading", "path": str(p)})
    except Exception:
        pass
    # 路径检查（阻塞 I/O → 卸载到线程池）
    def _check() -> str:
        if not p.exists():
            raise FileNotFoundError(f"文件不存在: {p}")
        if not p.is_file():
            raise ValueError(f"路径不是文件: {p}")
        if p.stat().st_size > MAX_READ_SIZE:
            raise ValueError(f"文件太大 (>{MAX_READ_SIZE // 1024**2}MB): {p.stat().st_size // 1024**2}MB")
        return p.read_text(encoding="utf-8", errors="replace")
    result = await asyncio.to_thread(_check)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "read_file", "stage": "done", "size": len(result)})
    except Exception:
        pass
    return result


@tool(args_schema=WriteFileInput)
async def write_file(path: str, content: str) -> str:
    """创建新文件或覆盖写入已有文件（UTF-8 编码，非阻塞异步）。

    **核心能力：新建文件 + 覆盖写入**
    - 如果文件不存在 → 自动创建新文件（含父目录）
    - 如果文件已存在 → 内容将被完全替换
    - 自动创建目标路径的所有父目录（mkdir -p 行为）
    - 单次写入限制：50MB（MAX_WRITE_SIZE），防止磁盘填满攻击

    **不要因为文件"还没创建"就去用 run_shell 写文件！**
    本工具本身就是用来创建和写入文件的，不管是新文件还是旧文件都能处理。

    使用 asyncio.to_thread 将写入 I/O 卸载到线程池。

    Args:
        path: 目标文件路径（支持 ~ 用户目录简写）
        content: 要写入的文本内容

    Returns:
        str: 操作确认信息 —— "✅ 已写入: <绝对路径>"（新建时附带提示）

    Raises:
        ValueError: 内容超过 50MB 大小限制
    """
    # 写入大小限制（防止磁盘填满攻击）
    content_bytes = len(content.encode("utf-8"))
    if content_bytes > MAX_READ_SIZE:
        raise ValueError(
            f"写入内容过大 ({content_bytes // 1024**2}MB)，"
            f"超过单次写入限制 ({MAX_READ_SIZE // 1024**2}MB)。"
            f"请拆分为多个小文件或压缩内容后重试。"
        )

    p = _resolve_path(path)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "write_file", "stage": "writing", "path": str(p)})
    except Exception:
        pass
    # 文件写入（阻塞 I/O → 卸载到线程池）
    def _write() -> str:
        if p.exists() and p.is_dir():
            raise ValueError(f"目标路径是目录而非文件，无法写入: {p}")
        is_new = not p.exists()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        if is_new:
            return f"✅ 已创建新文件: {p}"
        return f"✅ 已覆盖写入: {p}"
    result = await asyncio.to_thread(_write)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "write_file", "stage": "done"})
    except Exception:
        pass
    return result


@tool(args_schema=CreateDirectoryInput)
async def create_directory(path: str) -> str:
    """创建目录（含所有必需的父目录，非阻塞异步）。

    行为等价于 `mkdir -p`：如果目录已存在，不报错；
    如果父目录不存在，自动逐级创建。

    适用场景：
    - 新建文件夹整理文件
    - 为后续 write_file 准备目录结构
    - 任何需要创建目录的操作

    Args:
        path: 要创建的目录路径（支持 ~ 用户目录简写）

    Returns:
        str: 操作确认信息
    """
    p = _resolve_path(path)

    def _create() -> str:
        if p.exists():
            if p.is_dir():
                return f"📁 目录已存在: {p}"
            else:
                raise ValueError(f"路径已存在且不是目录: {p}")
        p.mkdir(parents=True, exist_ok=True)
        return f"✅ 已创建目录: {p}"

    return await asyncio.to_thread(_create)


@tool(args_schema=ListDirectoryInput)
async def list_directory(path: str, recursive: bool = False) -> str:
    """列出目录内容。

    Args:
        path: 目录路径（支持 ~ 用户目录简写）
        recursive: 是否递归列出所有子目录内容

    Returns:
        str: 目录内容清单（每行一个条目，含类型标记 📁/📄）
    """
    p = _resolve_path(path)

    def _list() -> str:
        if not p.exists() or not p.is_dir():
            raise NotADirectoryError(f"目录不存在: {p}")
        lines = [f"📁 {p}/"]
        if recursive:
            for x in sorted(p.rglob("*")):
                prefix = "📁" if x.is_dir() else "📄"
                lines.append(f"  {prefix} {x.relative_to(p)}")
        else:
            for x in sorted(p.iterdir()):
                prefix = "📁" if x.is_dir() else "📄"
                lines.append(f"  {prefix} {x.name}")
        lines.append(f"\n共 {len(lines) - 1} 个条目")
        return "\n".join(lines)

    return await asyncio.to_thread(_list)


@tool(args_schema=SearchFilesInput)
async def search_files(directory: str, pattern: Optional[str] = None,
                       content: Optional[str] = None) -> str:
    """搜索文件（按 glob 模式匹配文件名，或按关键词搜索内容）。

    支持两种搜索模式：
    - pattern 搜索：使用 glob 模式匹配文件名（如 "*.py", "**/*.md"）
    - content 搜索：在文件内容中搜索关键词（大小写不敏感）
    - 可同时使用两种模式（交集过滤）
    最多返回 50 条结果。

    Args:
        directory: 搜索根目录
        pattern: glob 文件名模式（可选，如 "*.txt"）
        content: 内容关键词（可选，大小写不敏感搜索）

    Returns:
        str: 匹配文件清单（每行一个路径），或 "未找到匹配文件"
    """
    p = _resolve_path(directory)

    # 阻塞 I/O — glob + 文件遍历 → 卸载到线程池
    def _glob() -> list[str]:
        if pattern:
            full_pattern = str(p / pattern)
            return [str(_resolve_path(x))
                    for x in globmod.glob(full_pattern, recursive=True)]
        return [str(x) for x in p.rglob("*") if x.is_file()]

    files = await asyncio.to_thread(_glob)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "search_files", "stage": "glob", "found": len(files)})
    except Exception:
        pass
    if not files:
        return f"📂 {directory}/ 下未找到匹配文件 (pattern={pattern or '*'}, content={content or '无'})"

    if content:
        content_lower = content.lower()
        semaphore = asyncio.Semaphore(20)

        scanned = 0
        matches = 0

        async def _match_file(file_path: str) -> str | None:
            nonlocal scanned, matches
            async with semaphore:
                try:
                    text = await asyncio.to_thread(
                        Path(file_path).read_text, encoding="utf-8", errors="replace")
                except (OSError, UnicodeDecodeError):
                    scanned += 1
                    if scanned % 5 == 0:
                        try:
                            writer = get_stream_writer()
                            writer({"type": "tool_progress", "tool": "search_files", "stage": "scanning", "scanned": scanned, "total": len(files), "matches": matches})
                        except Exception:
                            pass
                    return None
            scanned += 1
            matched = file_path if content_lower in text.lower() else None
            if matched:
                matches += 1
            if scanned % 5 == 0:
                try:
                    writer = get_stream_writer()
                    writer({"type": "tool_progress", "tool": "search_files", "stage": "scanning", "scanned": scanned, "total": len(files), "matches": matches})
                except Exception:
                    pass
            return matched

        results = await asyncio.gather(
            *(_match_file(f) for f in files), return_exceptions=True)
        files = [r for r in results if r is not None and not isinstance(r, BaseException)]

    if not files:
        return f"📂 {directory}/ 下未找到含 '{content}' 的文件"

    files = sorted(files)
    try:
        writer = get_stream_writer()
        writer({"type": "tool_progress", "tool": "search_files", "stage": "done", "found": len(files)})
    except Exception:
        pass
    # 最多返回 50 条
    truncated = files[:50]
    lines = [f"📂 {directory}/ 搜索结果 ({len(truncated)} 个文件):"]
    for f in truncated:
        lines.append(f"  📄 {f}")
    if len(files) > 50:
        lines.append(f"  … 还有 {len(files) - 50} 个文件未列出")
    return "\n".join(lines)


@tool(args_schema=MoveFileInput)
async def move_file(source: str, destination: str) -> str:
    """移动/重命名文件（需要用户确认）。

    自动创建目标路径的父目录。
    相当于剪切+粘贴操作。同名目录下移动即重命名。

    Args:
        source: 源文件路径（支持 ~ 用户目录简写）
        destination: 目标文件路径（支持 ~ 用户目录简写）

    Returns:
        str: 操作确认信息（"✅ 已移动: <源> -> <目标>"）

    Raises:
        FileNotFoundError: 源文件不存在
    """
    src = _resolve_path(source)
    dst = _resolve_path(destination)

    def _move() -> str:
        if not src.exists():
            raise FileNotFoundError(f"源文件不存在: {src}")
        if src.is_dir():
            raise ValueError(f"源路径是目录而非文件，请用其他方式移动: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return f"✅ 已移动: {src} -> {dst}"

    return await asyncio.to_thread(_move)


@tool(args_schema=DeleteFileInput)
async def delete_file(path: str) -> str:
    """永久删除文件（需要用户确认，不可逆）。

    警告：此操作不可逆，文件将被永久删除（不会进入回收站）。

    Args:
        path: 要删除的文件路径（支持 ~ 用户目录简写）

    Returns:
        str: 操作确认信息（"✅ 已删除: <路径>"）

    Raises:
        FileNotFoundError: 文件不存在
        IsADirectoryError: 路径是目录而非文件（不支持删除目录）
    """
    p = _resolve_path(path)

    def _delete() -> str:
        if not p.exists():
            raise FileNotFoundError(f"文件不存在: {p}")
        if p.is_dir():
            raise IsADirectoryError(
                f"路径是目录而非文件，不支持删除: {p}。"
                f"请使用 list_directory 查看目录内容后，逐个删除其中的文件。"
            )
        os.remove(str(p))
        return f"✅ 已删除: {p}"

    return await asyncio.to_thread(_delete)
