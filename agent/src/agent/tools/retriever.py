"""工具向量检索器 —— 基于 Embedding 模型语义检索，按用户意图只注入最相关的工具。

本模块是四层工具可靠性架构**第二层：推理策略层**的核心组件。
解决「全部 22+ 个工具一次性塞给 LLM 导致混乱」的问题。

工作原理：
    1. 启动时：将所有工具的综合描述文本（来自 definitions.py）向量化
    2. 运行时：用户意图文本 → 向量化 → 余弦相似度检索 top-K 最相关工具
    3. 输出：相关工具名称列表（去重、排序）

检索策略：
    - 工具描述预先向量化并缓存（避免每次查询重新编码）
    - 默认 top_k=8，可根据上下文长度动态调整
    - 始终包含 3 个兜底工具（read_file、run_shell、web_search），防止检索遗漏
    - 结果按相似度分数从高到低排序

与普通 RAG 的区别：
    - 不是检索文档，而是检索「工具描述文档」
    - 查询不是用户的自然语言问题，而是提炼后的「用户意图摘要」
    - 输出不是文本片段，而是工具名称列表

性能考虑：
    - 向量化模型惰性加载，仅在首次检索时初始化
    - 工具描述向量化结果缓存在内存中（TOOL_EMBEDDINGS_CACHE）
    - N 个工具的向量搜索 < 1ms，对 Agent 延迟影响可忽略
"""

from typing import Optional

import numpy as np

from src.agent.tools.definitions import get_tool_descriptions_for_embedding


# ==========================================================================
# 缓存：工具描述向量化结果（惰性加载 + 内存缓存）
# ==========================================================================

# 工具名称列表（按 definitions.py 的顺序）
_TOOL_NAMES: Optional[list[str]] = None

# 向量矩阵：形状 (N, D)，N = 工具数量，D = 模型维度
_TOOL_EMBEDDINGS = None  # numpy ndarray

# 嵌入模型实例（惰性加载，避免启动时加载模型文件）
_EMBEDDING_MODEL = None


def _lazy_init():
    """惰性初始化工具向量化缓存。

    首次调用工具检索时执行，避免 Agent 启动时加载嵌入模型。
    初始化内容：
        1. 收集所有工具的综合描述文本
        2. 批量向量化为稠密向量
        3. 缓存到模块级变量中
    """
    global _TOOL_NAMES, _TOOL_EMBEDDINGS, _EMBEDDING_MODEL

    if _TOOL_EMBEDDINGS is not None:
        return  # 已初始化

    # 收集工具描述
    tool_descs = get_tool_descriptions_for_embedding()
    _TOOL_NAMES = [d["name"] for d in tool_descs]
    texts = [d["text"] for d in tool_descs]

    if not texts:
        _TOOL_EMBEDDINGS = np.array([])
        return

    # 惰性加载嵌入模型
    if _EMBEDDING_MODEL is None:
        from src.agent.common.llm import get_embedding_model
        _EMBEDDING_MODEL = get_embedding_model()

    # 批量向量化（L2 归一化，便于余弦相似度计算）
    embeddings = _EMBEDDING_MODEL.encode(
        texts,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    _TOOL_EMBEDDINGS = embeddings


# ==========================================================================
# 始终注入的兜底工具（防止检索遗漏导致关键能力缺失）
# ==========================================================================

# 这些工具在任何查询下都会被包含，确保 Agent 始终有基础文件读写和搜索能力
FALLBACK_TOOLS = ["read_file", "run_shell", "web_search"]


# ==========================================================================
# 主检索接口
# ==========================================================================

def retrieve_tools(
    query: str,
    top_k: int = 8,
    include_fallback: bool = True,
    exclude: Optional[list[str]] = None,
) -> list[str]:
    """根据用户意图检索最相关的工具。

    检索流程：
      1. 惰性初始化工具向量缓存
      2. 将用户意图 query 向量化
      3. 计算与所有工具描述向量的余弦相似度（内积，因为已 L2 归一化）
      4. 取 top_k 个最相关工具
      5. 可选的：合并兜底工具（确保基础能力不丢失）
      6. 可选的：排除指定工具

    Args:
        query: 用户意图摘要文本（如「帮我清理桌面上的临时文件」）
        top_k: 返回的最相关工具数量（默认 8）
        include_fallback: 是否始终包含兜底工具（默认 True）
        exclude: 需要排除的工具名称列表（可选）

    Returns:
        list[str]: 相关工具名称列表（按相似度从高到低排序，兜底工具追加在末尾）
    """
    _lazy_init()

    if _TOOL_EMBEDDINGS is None or len(_TOOL_EMBEDDINGS) == 0:
        # 工具向量化失败时：只返回兜底工具，不回全量（违背"少即是多"原则）
        if include_fallback:
            return list(FALLBACK_TOOLS)
        return []

    # 查询向量化
    query_embedding = _EMBEDDING_MODEL.encode(
        [query],
        normalize_embeddings=True,
        show_progress_bar=False,
    )[0]

    # 余弦相似度计算（向量已 L2 归一化，内积 = 余弦相似度）
    similarities = np.dot(_TOOL_EMBEDDINGS, query_embedding)

    # 按相似度从高到低排序，取 top_k
    # argsort 默认升序，取最后 top_k 个索引后反转
    if len(similarities) <= top_k:
        top_indices = list(range(len(similarities)))
    else:
        # 取 top_k 个最大值的索引（升序排列后反转取前 top_k）
        top_indices = np.argsort(similarities)[-top_k:][::-1].tolist()

    # 收集结果名称
    result_names = [_TOOL_NAMES[i] for i in top_indices]

    # 排除指定工具
    if exclude:
        exclude_set = set(exclude)
        result_names = [n for n in result_names if n not in exclude_set]

    # 合并兜底工具（去重，追加在末尾）
    if include_fallback:
        existing = set(result_names)
        for fb in FALLBACK_TOOLS:
            if fb not in existing:
                result_names.append(fb)

    return result_names


def get_all_tool_names() -> list[str]:
    """返回所有已注册工具的名称列表（用于初始化索引）。

    Returns:
        list[str]: 工具名称列表
    """
    _lazy_init()
    return list(_TOOL_NAMES or [])
