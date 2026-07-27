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

from pydantic import BaseModel, Field
from langchain_core.tools import tool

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
    pattern: str = Field(default=None, description="glob 文件名模式，如 *.txt、**/*.md")
    content: str = Field(default=None, description="文件内容关键词，大小写不敏感搜索")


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
    # 路径检查（轻量操作，无需 to_thread）
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")
    if not p.is_file():
        raise ValueError(f"路径不是文件: {p}")
    if p.stat().st_size > MAX_READ_SIZE:
        raise ValueError(f"文件太大 (>{MAX_READ_SIZE // 1024**2}MB): {p.stat().st_size // 1024**2}MB")
    # 文件读取是阻塞 I/O → 卸载到线程池
    return await asyncio.to_thread(
        p.read_text, encoding="utf-8", errors="replace",
    )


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
    # 安全检查：如果路径指向已存在的目录，拒绝写入
    if p.exists() and p.is_dir():
        raise ValueError(f"目标路径是目录而非文件，无法写入: {p}")
    # 记录是新建还是覆盖
    is_new = not p.exists()
    # 自动创建父目录
    p.parent.mkdir(parents=True, exist_ok=True)
    # 文件写入是阻塞 I/O → 卸载到线程池
    await asyncio.to_thread(p.write_text, content, encoding="utf-8")
    if is_new:
        return f"✅ 已创建新文件: {p}"
    return f"✅ 已覆盖写入: {p}"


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
    if p.exists():
        if p.is_dir():
            return f"📁 目录已存在: {p}"
        else:
            raise ValueError(f"路径已存在且不是目录: {p}")
    # mkdir 是阻塞 I/O → 卸载到线程池
    await asyncio.to_thread(p.mkdir, parents=True, exist_ok=True)
    return f"✅ 已创建目录: {p}"


@tool(args_schema=ListDirectoryInput)
async def list_directory(path: str, recursive: bool = False) -> list:
    """列出目录内容。

    Args:
        path: 目录路径（支持 ~ 用户目录简写）
        recursive: 是否递归列出所有子目录内容

    Returns:
        list[str]: 目录条目名称列表（非递归时为文件名，递归时为相对路径）
            结果已按字母排序

    Raises:
        NotADirectoryError: 路径不存在或不是目录
    """
    p = _resolve_path(path)
    if not p.exists() or not p.is_dir():
        raise NotADirectoryError(f"目录不存在: {p}")
    # 阻塞 I/O → 卸载到线程池
    if recursive:
        # 递归模式：返回所有条目的相对路径
        return await asyncio.to_thread(
            lambda: [str(x.relative_to(p)) for x in sorted(p.rglob("*"))]
        )
    # 非递归模式：仅返回直接子项的名称
    return await asyncio.to_thread(
        lambda: sorted([x.name for x in p.iterdir()])
    )


@tool(args_schema=SearchFilesInput)
async def search_files(directory: str, pattern: str = None, content: str = None) -> list:
    """搜索文件（按 glob 模式匹配文件名，或按关键词搜索内容，非阻塞异步）。

    支持两种搜索模式：
    - pattern 搜索：使用 glob 模式匹配文件名（如 "*.py", "**/*.md"）
    - content 搜索：在文件内容中搜索关键词（大小写不敏感）
    - 可同时使用两种模式（交集过滤）

    内容搜索使用并发文件读取（最多 20 个并发 + 信号量控制），
    避免顺序读取大量文件时长时间阻塞线程池。

    Args:
        directory: 搜索根目录
        pattern: glob 文件名模式（可选，如 "*.txt"）
        content: 内容关键词（可选，大小写不敏感搜索）

    Returns:
        list[str]: 匹配文件的绝对路径列表（已排序）
    """
    p = _resolve_path(directory)
    if pattern:
        # glob 模式匹配
        full_pattern = str(p / pattern)
        files = [
            str(_resolve_path(x))
            for x in globmod.glob(full_pattern, recursive=True)
        ]
    else:
        # 无 pattern 时递归获取所有文件
        files = [str(x) for x in p.rglob("*") if x.is_file()]
    if content:
        # 并发内容关键词过滤：每个文件读取卸载到线程池，信号量限制并发
        content_lower = content.lower()
        semaphore = asyncio.Semaphore(20)  # 最多 20 个并发文件读取

        async def _match_file(file_path: str) -> str | None:
            """在线程池中读取文件并检查关键词匹配。"""
            async with semaphore:
                try:
                    text = await asyncio.to_thread(
                        Path(file_path).read_text, encoding="utf-8", errors="replace",
                    )
                except (OSError, UnicodeDecodeError):
                    return None  # 文件不可读时静默跳过
            return file_path if content_lower in text.lower() else None

        # 并发执行所有文件的内容匹配
        results = await asyncio.gather(
            *(_match_file(f) for f in files), return_exceptions=True,
        )
        files = [r for r in results if r is not None and not isinstance(r, BaseException)]
    return sorted(files)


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
    if not src.exists():
        raise FileNotFoundError(f"源文件不存在: {src}")
    if src.is_dir():
        raise ValueError(f"源路径是目录而非文件，请用其他方式移动: {src}")
    # 自动创建目标父目录
    await asyncio.to_thread(dst.parent.mkdir, parents=True, exist_ok=True)
    # 移动文件
    await asyncio.to_thread(shutil.move, str(src), str(dst))
    return f"✅ 已移动: {src} -> {dst}"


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
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")
    if p.is_dir():
        raise IsADirectoryError(
            f"路径是目录而非文件，不支持删除: {p}。"
            f"请使用 list_directory 查看目录内容后，逐个删除其中的文件。"
        )
    await asyncio.to_thread(os.remove, str(p))
    return f"✅ 已删除: {p}"
