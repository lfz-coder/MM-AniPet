"""
上下文压缩器 —— 检索结果的去重、截断与格式化。

本模块是 RAG 流水线的末端处理层，负责将重排序后的检索结果压缩为
适合 LLM 上下文窗口的紧凑格式。核心处理步骤：

    1. 近似去重 —— 基于文本前200字符的哈希值检测和移除高度相似片段
    2. Token 预算截断 —— 在 max_tokens 限制内尽可能多地保留片段
    3. 来源标注 —— 为每个片段添加文件来源、页码和标题路径等信息

设计考量：
    - 去重使用简化哈希（取前200字符）而非完整文本哈希，因为：
      (a) 两个片段若开头相同，后续大概率也高度重合
      (b) 减少了哈希计算开销
      (c) 分块器的重叠窗口可能导致相邻块开头不同但内容相似，
          此处的去重是"尽力而为"的近似去重
    - 截断策略：当剩余 token 预算不足以容纳下一片段时停止添加。
      如果第一个片段就超出预算，则截断该片段（保留可容纳部分），
      确保至少有一点上下文可用。
    - 来源标注使用中文格式 "[来源 N: 文件名 第X页 — 标题]"
      方便 LLM 在回答时引用具体来源。

Token 估算：沿用 chunker 的策略（CHARS_PER_TOKEN = 2），
保持与分块阶段一致的估算标准。
"""

# ---------------------------------------------------------------------------
# 压缩参数常量
# ---------------------------------------------------------------------------

MAX_CONTEXT_TOKENS = 4000  # 默认最大上下文 Token 数（约为 GPT-4 8K 窗口的一半）
CHARS_PER_TOKEN = 2         # 字符到 Token 的近似换算比率


# ============================================================================
# 上下文压缩接口
# ============================================================================

def compress_context(chunks: list[dict], max_tokens: int = MAX_CONTEXT_TOKENS) -> str:
    """
    将检索片段列表压缩为格式化的上下文字符串。

    三阶段处理流水线：

    第一阶段 —— 近似去重：
        遍历片段列表，计算每个片段前200字符的小写哈希值。
        相同哈希值的片段的开头高度相似（分块器重叠窗口导致的相邻块），
        视为近似重复并将其过滤。保留首次出现的版本。

    第二阶段 —— Token 预算截断：
        按顺序累加格式化后的片段字符串长度。当下一片段将超出
        max_tokens 对应的字符预算时，停止添加后续片段。
        若第一个片段本身就超过预算（极端情况），则截断该片段
        并追加省略号 "..."，确保至少有一些上下文可用。

    第三阶段 —— 来源标注格式化：
        为每个保留的片段生成来源标注头，格式为：
        [来源 N: 文件名 第X页 — 标题路径]
        其中页码和标题路径为可选字段，仅当存在时才显示。

    参数：
        chunks: 待压缩的检索结果列表（通常来自 reranker.rerank() 输出）。
                每项需包含 content 和 metadata 字段。
        max_tokens: 上下文窗口的最大 Token 数，默认4000。

    返回值：
        str: 格式化后的上下文字符串，可直接注入 LLM 的 system prompt
             或作为增强的 context 参数。
    """
    if not chunks:
        return ""

    # ====== 阶段1: 近似去重 ======
    deduped: list[dict] = []
    seen_hashes: set[str] = set()
    for chunk in chunks:
        # 基于文本前200字符计算近似哈希（大小写不敏感）
        content_hash = _simple_hash(chunk["content"])
        if content_hash in seen_hashes:
            continue  # 检测到近似重复，跳过
        seen_hashes.add(content_hash)
        deduped.append(chunk)

    # ====== 阶段2 + 3: Token 预算截断 + 来源标注格式化 ======
    budget_chars = max_tokens * CHARS_PER_TOKEN  # Token 预算对应的字符上限
    used_chars = 0                                 # 已使用的字符数
    context_parts: list[str] = []                  # 累积的格式化文本段落

    for i, chunk in enumerate(deduped):
        # --- 构建来源标注头 ---
        meta = chunk.get("metadata", {})
        source_file = meta.get("source_file", "未知来源")
        page = meta.get("page", 0)
        heading = meta.get("heading_path", "")

        header = f"[来源 {i+1}: {source_file}"
        if page:
            header += f" 第{page}页"       # 页码（中文格式）
        if heading:
            header += f" — {heading}"       # 标题路径
        header += "]"

        content = chunk["content"]
        chunk_str = f"{header}\n{content}\n"

        # --- 检查 Token 预算 ---
        if used_chars + len(chunk_str) > budget_chars:
            # 预算不足：如果当前还没有任何内容，则截断第一个片段
            if used_chars == 0:
                # 计算可容纳的字符数（预留标注头和省略号的空间）
                available = budget_chars - len(header) - 10
                context_parts.append(f"{header}\n{content[:available]}...\n")
            break  # 预算耗尽，停止添加后续片段

        context_parts.append(chunk_str)
        used_chars += len(chunk_str)

    return "\n".join(context_parts)


# ============================================================================
# 辅助函数
# ============================================================================

def _simple_hash(text: str, chunk_size: int = 200) -> str:
    """
    计算文本的简化哈希值（用于近似去重）。

    取文本前 chunk_size 个字符（去除首尾空白并转为小写），
    使用 Python 内置 hash() 函数计算哈希值。

    设计理由：
        - 只取前200字符：两个高度相似的片段通常在开头也相似
          （尤其是来自同一文档的相邻段落），计算开销小
        - 转为小写：避免因大小写差异导致的误判为不同
        - hash() 而非 hashlib：速度更快，碰撞率在此场景下可接受
          （近似去重允许少量漏网之鱼，下游 LLM 有容错能力）

    参数：
        text: 待计算哈希的文本。
        chunk_size: 用于哈希计算的字符数（默认200）。

    返回值：
        str: 文本的简化哈希值字符串。
    """
    sample = text.strip()[:chunk_size].lower()
    return str(hash(sample))
