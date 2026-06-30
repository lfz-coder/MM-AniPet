"""
Cross-Encoder 重排序器 —— 检索后精排，提升相关性排序精度。

本模块是 RAG 流水线的精排层，使用 BGE-Reranker-v2-m3（Cross-Encoder
架构）对初检索结果进行二次评分和重排序。Cross-Encoder 虽然速度慢于
Bi-Encoder（如 BGE-M3 嵌入模型），但在相关性判断上的准确率显著更高。

为什么需要重排序？
    RAG 流水线的核心矛盾是召回率和精度的权衡：
    - 初检索阶段追求高召回率（宽召回 20-40 个候选）
    - 重排序阶段追求高精度（精选 Top-8 个最相关的片段）

    初检索使用的 Bi-Encoder（BGE-M3）在编码时独立处理查询和文档，
    通过向量相似度匹配 —— 速度快但精度有限。重排序使用的 Cross-Encoder
    将 (查询, 文档) 作为联合输入，通过注意力机制捕捉两者之间的细粒度
    语义交互 —— 速度慢但精度高。

BGE-Reranker-v2-m3 特性：
    - 多语言支持（中英文效果均出色）
    - 基于 XLM-RoBERTa 架构的 Cross-Encoder
    - 输出单个相关性分数（而非向量），分数越高表示越相关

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
) -> list[dict]:
    """
    使用 Cross-Encoder 对检索片段进行重排序。

    处理流程：
        1. 若片段数不超过 top_k，直接按原始分数排序返回（无需重排）
        2. 将 (query, chunk.content) 构造为 Cross-Encoder 输入对
        3. 模型批量预测相关性分数（batch_size=16）
        4. 将 rerank_score 附加到每个片段并降序排列
        5. 返回前 top_k 个结果

    异常处理：
        若重排序模型调用失败（模型未下载 / GPU 不可用等），
        自动回退为按原始检索分数排序，确保检索流程不中断。

    参数：
        query: 用户的搜索查询文本。
        chunks: 待重排序的检索结果列表，每个元素需包含 chunk_id、
                content 和 score 字段。
        top_k: 重排序后保留的最大结果数量，默认8。

    返回值：
        list[dict]: 按 Cross-Encoder 相关性分数降序排列的结果列表。
                    每个片段新增 rerank_score 字段。
    """
    if not chunks:
        return chunks

    # 候选数不超 top_k 时无需重排，直接按原始分数排序
    if len(chunks) <= top_k:
        sorted_chunks = sorted(
            chunks, key=lambda x: x.get("score", 0), reverse=True
        )
        return sorted_chunks

    try:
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

        # 按 Cross-Encoder 分数降序排列（分数越高越相关）
        reranked = sorted(
            chunks, key=lambda x: x.get("rerank_score", 0), reverse=True
        )

        return reranked[:top_k]

    except Exception:
        # 容错回退：重排序失败时按原始检索分数排序
        # 常见失败原因：
        #   - sentence_transformers 未安装
        #   - 模型文件未下载
        #   - GPU 显存不足
        sorted_chunks = sorted(
            chunks, key=lambda x: x.get("score", 0), reverse=True
        )
        return sorted_chunks[:top_k]
