"""
Cross-Encoder 重排序器 —— 检索后精排，动态分数阈值选择 + 兜底机制。

本模块是 RAG 流水线的精排层，使用 BGE-Reranker-v2-m3（Cross-Encoder
架构）对初检索结果进行二次评分和重排序。Cross-Encoder 虽然速度慢于
Bi-Encoder（如 BGE-M3 嵌入模型），但在相关性判断上的准确率显著更高。

为什么需要重排序？
    RAG 流水线的核心矛盾是召回率和精度的权衡：
    - 初检索阶段追求高召回率（宽召回 20-40 个候选）
    - 重排序阶段追求高精度

    初检索使用的 Bi-Encoder（BGE-M3）在编码时独立处理查询和文档，
    通过向量相似度匹配 —— 速度快但精度有限。重排序使用的 Cross-Encoder
    将 (查询, 文档) 作为联合输入，通过注意力机制捕捉两者之间的细粒度
    语义交互 —— 速度慢但精度高。

动态分数阈值策略（v2）：
    与传统的固定 top-k 截断不同，本模块采用动态分数阈值选择：

    1. Cross-Encoder 对所有候选打分
    2. 按分数降序排列，取最高分 max_score
    3. 选取所有分数 ≥ max_score × score_threshold 的 chunk
       - 高质量查询（大量高分 chunk）→ 返回更多结果，充分利用上下文窗口
       - 低质量查询（分数普遍偏低）→ 只保留与最佳结果接近的 chunk
    4. 兜底机制：
       - 若通过阈值的 chunk 数 < min_k → 取 top min_k（保底最少返回量）
       - 若通过阈值的 chunk 数 > max_k → 截断至 max_k（防止超出上下文窗口）

    这种策略避免了固定 top-k 的两难困境：
    - k 太小 → 高质量查询浪费了上下文空间
    - k 太大 → 低质量查询引入无关噪音

BGE-Reranker-v2-m3 特性：
    - 多语言支持（中英文效果均出色）
    - 基于 XLM-RoBERTa 架构的 Cross-Encoder
    - 输出单个相关性分数（sigmoid 归一化至 [0, 1]），分数越高表示越相关

容错设计：
    若模型加载失败（如模型文件未下载），自动回退为按原始检索分数排序，
    确保系统在降级模式下仍可正常运行。
"""

# ---------------------------------------------------------------------------
# 懒加载单例
# ---------------------------------------------------------------------------

# BGE-Reranker CrossEncoder 模型单例，首次调用 _get_reranker() 时加载
_reranker_model = None


# ============================================================================
# 模型加载
# ============================================================================

def _get_reranker():
    """
    获取 BGE-Reranker CrossEncoder 单例（懒加载，复用 llm.py 缓存检测）。

    首次调用时加载指定模型（默认为 BAAI/bge-reranker-v2-m3），
    后续调用直接返回缓存的实例。模型名称可通过环境变量
    RERANKER_MODEL 自定义。

    模型已缓存时使用 local_files_only=True 离线加载，
    避免国内 huggingface.co 被墙导致的超时卡死。

    返回值：
        sentence_transformers.CrossEncoder: 已加载的重排序模型实例。
    """
    global _reranker_model
    if _reranker_model is None:
        import os
        from src.agent.common.llm import load_sentence_transformer
        model_name = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
        _reranker_model = load_sentence_transformer(model_name, "CrossEncoder")
    return _reranker_model


# ============================================================================
# 重排序接口
# ============================================================================

def rerank(
    query: str,
    chunks: list[dict],
    top_k: int = 8,
    max_k: int = 12,
    min_k: int = 3,
    score_threshold: float = 0.5,
) -> list[dict]:
    """
    使用 Cross-Encoder 对检索片段进行动态分数阈值重排序。

    动态选择策略（v2）：
        1. 若片段数不超过 min_k，直接按原始分数排序返回（无需重排）
        2. 将 (query, chunk.content) 构造为 Cross-Encoder 输入对
        3. 模型批量预测相关性分数（batch_size=16）
        4. 将 rerank_score 附加到每个片段并降序排列
        5. 计算动态阈值 = max_score × score_threshold
        6. 选取所有分数 ≥ 阈值的 chunk
        7. 若通过数 < min_k → 取 top min_k（兜底，保证最少返回量）
        8. 若通过数 > max_k → 截断至 max_k（防止超出上下文窗口）

    与传统固定 top-k 的区别：
        - 高质量查询：多个 chunk 分数接近最高分 → 返回更多结果（最多 max_k）
        - 低质量查询：仅少数 chunk 分数突出 → 只返回真正相关的（最少 min_k）
        - 避免了两难：k 太小浪费优质查询的窗口，k 太大给劣质查询引入噪音

    异常处理：
        若重排序模型调用失败（模型未下载 / GPU 不可用等），
        自动回退为按原始检索分数排序，返回 top min_k 作为兜底。

    参数：
        query: 用户的搜索查询文本。
        chunks: 待重排序的检索结果列表，每个元素需包含 chunk_id、
                content 和 score 字段。
        top_k: [已弃用] 保留用于向后兼容，新代码请使用 max_k/min_k。
        max_k: 动态选择的上限 —— 高质量查询最多返回的 chunk 数，默认 12。
        min_k: 兜底下限 —— 即使所有 chunk 分数都低于阈值也至少返回的数量，默认 3。
        score_threshold: 分数阈值比率（0-1）。chunk 的 rerank_score 需 ≥
            max_score × score_threshold 才会被保留，默认 0.5。

    返回值：
        list[dict]: 按 Cross-Encoder 相关性分数降序排列的结果列表。
                    每个片段新增 rerank_score 字段。
                    长度在 [min_k, max_k] 范围内。
    """
    if not chunks:
        return chunks

    # 候选数不超过 min_k 时无需重排，直接按原始分数排序返回
    if len(chunks) <= min_k:
        sorted_chunks = sorted(
            chunks, key=lambda x: x.get("score", 0), reverse=True
        )
        return sorted_chunks

    # ── 快速路径：候选数在 [min_k, max_k] 之间 ──
    # 如果候选少，不值得为此调用 Cross-Encoder（保持原有的保守逻辑）
    _needs_rerank = len(chunks) > max_k

    try:
        if _needs_rerank:
            model = _get_reranker()

            # 构造 (查询, 文档) 配对列表作为 Cross-Encoder 输入
            pairs = [(query, chunk["content"]) for chunk in chunks]

            # Cross-Encoder 批量推理：计算每个 (query, document) 对的相关性分数
            # batch_size=16 是内存和速度的折中值
            scores = model.predict(
                pairs,
                batch_size=16,
                show_progress_bar=False,
            )

            # 将 Cross-Encoder 分数附加到每个片段
            for i, chunk in enumerate(chunks):
                chunk["rerank_score"] = float(scores[i])
        else:
            # 候选不多，跳过 Cross-Encoder，用原始检索分数作为 rerank_score
            for chunk in chunks:
                chunk.setdefault("rerank_score", chunk.get("score", 0))

        # 按 rerank_score 降序排列（分数越高越相关）
        reranked = sorted(
            chunks, key=lambda x: x.get("rerank_score", 0), reverse=True
        )

        # ── 动态分数阈值选择 ──
        max_score = reranked[0].get("rerank_score", 0) if reranked else 0

        if max_score > 0:
            # 有效分数 → 按阈值比率筛选
            threshold = max_score * score_threshold
            selected = [
                c for c in reranked
                if c.get("rerank_score", 0) >= threshold
            ]
        else:
            # 所有分数为零/负 → 全选（降级到 min_k/max_k 逻辑）
            selected = reranked

        # 兜底：至少 min_k 个，至多 max_k 个
        if len(selected) < min_k:
            selected = reranked[:min_k]
        elif len(selected) > max_k:
            selected = selected[:max_k]

        return selected

    except Exception:
        # 容错回退：重排序失败时按原始检索分数排序，返回 min_k 兜底
        # 常见失败原因：
        #   - sentence_transformers 未安装
        #   - 模型文件未下载
        #   - GPU 显存不足
        sorted_chunks = sorted(
            chunks, key=lambda x: x.get("score", 0), reverse=True
        )
        return sorted_chunks[:max(min_k, len(sorted_chunks))]
