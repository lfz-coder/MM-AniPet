"""
混合检索引擎 —— 稠密向量检索 + 稀疏关键词检索的加权融合。

本模块是 RAG 流水线的检索层，利用 store 模块的稠密和稀疏两种检索通道，
通过加权融合策略生成最终的相关片段列表。在标准混合检索之外，还支持
HyDE（Hypothetical Document Embeddings，假设文档嵌入）策略。

检索策略对比：
    1. 稠密检索（Redis Vector Store）：
       - 优势：语义理解能力强，可召回用词不同但含义相近的内容
       - 劣势：对专有名词、精确术语的匹配不如关键词检索
  2. 稀疏检索（BM25/ts_rank，PostgreSQL tsquery）：
       - 优势：精确关键词匹配，专有名词召回率高
       - 劣势：无法理解同义词和语义变体
    3. 混合检索（本模块）：
       - 综合两者优势，通过加权融合取长补短
       - dense_weight=0.6, sparse_weight=0.4 的默认权重
         略偏向语义检索（因 LLM 对语义连贯性更敏感）

HyDE 策略说明：
    HyDE 的核心思想是：让 LLM 先生成一个假设性答案，然后用该答案
    而非原始问题进行稠密检索。因为假设答案的语言风格和用词习惯与
    文档原文更接近，所以它的向量嵌入在空间中更靠近真正的相关文档。

分数融合算法：
    1. 分别进行稠密和稀疏检索，各取 top_k=20 个候选
    2. 对各自分数进行 Min-Max 归一化到 [0, 1]
    3. 按 dense_weight 和 sparse_weight 加权求和
    4. 按融合分数降序排列，截取 top_k 个结果

LangChain 集成：
    除了传统的函数式接口外，本模块还提供了基于 @chain 装饰器的
    LangChain 原生检索器。这些检索器可直接嵌入 LangChain 链式调用中：

    # 方式一：使用 as_retriever()（最简单）
    from src.agent.rag.store import _get_redis_retriever
    retriever = _get_redis_retriever({"k": 20})
    docs = retriever.invoke("什么是 RAG?")

    # 方式二：使用 @chain 自定义检索器（更灵活）
    from src.agent.rag.retriever import dense_retriever, hybrid_retriever_chain
    docs = dense_retriever.invoke("什么是 RAG?")
    docs = hybrid_retriever_chain.invoke("什么是 RAG?")
"""

from langchain_core.documents import Document
from langchain_core.runnables import chain
from langchain_core.retrievers import BaseRetriever

from src.agent.rag.store import retrieve_dense, retrieve_sparse, _get_redis_retriever


# ============================================================================
# RRF（Reciprocal Rank Fusion）常量
# ============================================================================
# RRF 是 Elasticsearch 8.x / Vespa 等生产搜索引擎采用的融合算法。
# 相比 Min-Max 归一化 + 加权求和，RRF 的优势：
#   1. 无需分数校准：不同检索器的分数量纲不同（余弦相似度 vs BM25），
#      RRF 只看排名不看原始分数，天然免疫量纲问题。
#   2. 对异常值鲁棒：某个检索器给某文档极高分数不会主导融合结果。
#   3. 一个超参数 k：控制低排名文档的权重，k 越大低排名越不被忽略。
#      标准值 k=60（Elasticsearch 默认）。

RRF_K = 60


def _rrf_fusion(
    result_sets: list[list[dict]],
    top_k: int = 15,
    k: int = RRF_K,
) -> list[dict]:
    """Reciprocal Rank Fusion —— 基于排名而非分数的多路融合。

    对每路检索结果，文档得分 = 1/(k + rank)，其中 rank 从 1 开始。
    同一文档在多个检索路中出现时，RRF 分数累加。
    最终按 RRF 分数降序排列，返回 top_k 个结果。

    Args:
        result_sets: 多路检索结果列表，每路已是排序后的 chunk 列表。
        top_k: 最终返回数量。
        k: RRF 平滑常数，默认 60。

    Returns:
        list[dict]: RRF 融合并截断后的结果列表，每项含 _rrf_score 字段。
    """
    rrf_scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}

    for results in result_sets:
        for rank, chunk in enumerate(results, start=1):
            cid = chunk.get("chunk_id", "")
            if not cid:
                continue
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (k + rank)
            if cid not in chunk_map:
                chunk_map[cid] = dict(chunk)

    # 按 RRF 分数降序排列
    sorted_ids = sorted(rrf_scores, key=lambda cid: rrf_scores[cid], reverse=True)
    fused = []
    for cid in sorted_ids[:top_k]:
        chunk = chunk_map[cid]
        chunk["score"] = rrf_scores[cid]
        chunk["source"] = "rrf"
        fused.append(chunk)
    return fused


# ============================================================================
# 公共检索接口
# ============================================================================

def hybrid_retrieve(
    query: str, top_k: int = 15, dense_weight: float = 0.6, sparse_weight: float = 0.4,
) -> list[dict]:
    """标准混合检索：稠密向量 + 稀疏关键词，RRF 融合。

    两路各取 20 个候选，通过 RRF 算法融合排名。
    dense_weight / sparse_weight 保留参数以向后兼容，但 RRF 模式下不使用。

    参数：
        query: 用户查询文本。
        top_k: 最终返回的结果数量，默认15。

    返回值：
        list[dict]: RRF 融合后的检索结果列表。
    """
    dense_results = retrieve_dense(query, top_k=20)
    sparse_results = retrieve_sparse(query, top_k=20)
    return _rrf_fusion([dense_results, sparse_results], top_k=top_k)


def hyde_hybrid_retrieve(
    query: str,
    hypothesis: str,
    top_k: int = 15,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
) -> list[dict]:
    """HyDE 增强混合检索：假设答案做稠密检索 + 原始查询做稀疏检索，RRF 融合。

    稠密检索使用假设答案（与文档嵌入空间更接近），
    稀疏检索使用原始查询（精确关键词匹配），
    两路结果通过 RRF 融合。

    参数：
        query: 原始用户查询（用于稀疏检索）。
        hypothesis: LLM 生成的假设性答案（用于稠密检索）。
        top_k: 最终返回的结果数量，默认15。

    返回值：
        list[dict]: RRF 融合后的检索结果列表。
    """
    dense_results = retrieve_dense(hypothesis, top_k=20)
    sparse_results = retrieve_sparse(query, top_k=20)
    return _rrf_fusion([dense_results, sparse_results], top_k=top_k)


def multi_query_retrieve(
    queries: list[str],
    hypothesis: str = "",
    top_k: int = 15,
) -> list[dict]:
    """多查询增强检索：对多个查询变体分别执行稠密+稀疏检索，RRF 融合。

    适用于 complex/multi_hop 类型查询——拆解出的子查询各自召回，
    通过 RRF 自动提升被多路共同命中的文档。

    Args:
        queries: 多个查询变体 / 子查询列表。
        hypothesis: HyDE 假设答案（可选，非空时额外增加一路稠密检索）。
        top_k: 最终返回数量。

    Returns:
        list[dict]: RRF 融合后的检索结果列表。
    """
    result_sets: list[list[dict]] = []

    for q in queries:
        result_sets.append(retrieve_dense(q, top_k=20))
        result_sets.append(retrieve_sparse(q, top_k=20))

    # HyDE 路：用假设答案做稠密检索
    if hypothesis:
        result_sets.append(retrieve_dense(hypothesis, top_k=20))

    return _rrf_fusion(result_sets, top_k=top_k)


# ============================================================================
# @chain 装饰的 LangChain 原生检索器
# ============================================================================
# 除了传统的函数式接口外，以下 @chain 检索器可以直接嵌入
# LangChain 的 LCEL（LangChain Expression Language）管道中：
#
#    chain = dense_retriever | some_other_runnable
#    result = chain.invoke("query")
#
# @chain 装饰器将函数转换为 LangChain Runnable，支持：
#   - .invoke() / .ainvoke()
#   - .batch() / .abatch()
#   - 管道操作符 | (pipe)
#   - 自动追踪和可观测性


def _chunks_to_documents(chunks: list[dict]) -> list[Document]:
    """将内部 chunk 字典列表转换为 LangChain Document 列表。

    这是 @chain 检索器与内部检索函数之间的适配层。
    内部函数返回 dict 格式以保持向后兼容，
    @chain 检索器需要返回 Document 格式以兼容 LangChain 生态。

    参数：
        chunks: 内部格式的检索结果列表。

    返回值：
        list[Document]: LangChain Document 列表。
    """
    docs: list[Document] = []
    for chunk in chunks:
        doc = Document(
            page_content=chunk.get("content", ""),
            metadata={
                **chunk.get("metadata", {}),
                "chunk_id": chunk.get("chunk_id", ""),
                "score": chunk.get("score", 0),
                "source": chunk.get("source", ""),
            },
        )
        docs.append(doc)
    return docs


@chain
def dense_retriever(query: str) -> list[Document]:
    """@chain 稠密语义检索器 —— 纯向量语义搜索。

    基于 Redis 向量存储进行语义相似度搜索，返回 top-20 个最相关的
    LangChain Document。适合作为 LCEL 管道的第一步。

    使用示例：
        # 直接调用
        docs = dense_retriever.invoke("什么是向量数据库?")

        # 管道组合
        chain = dense_retriever | some_processor
        result = chain.invoke("什么是向量数据库?")

    参数：
        query: 查询文本字符串。

    返回值：
        list[Document]: 按相似度降序排列的 Document 列表。
    """
    chunks = retrieve_dense(query, top_k=20)
    return _chunks_to_documents(chunks)


@chain
def sparse_retriever(query: str) -> list[Document]:
    """@chain 稀疏关键词检索器 —— 基于 PostgreSQL tsquery 的精确关键词匹配。

    基于 PostgreSQL tsvector/tsquery 进行全文搜索，使用 ts_rank 评分，
    适合精确匹配专有名词、代码片段等场景。

    使用示例：
        docs = sparse_retriever.invoke("PythonException")

    参数：
        query: 查询文本字符串。

    返回值：
        list[Document]: 按 BM25 分数降序排列的 Document 列表。
    """
    chunks = retrieve_sparse(query, top_k=20)
    return _chunks_to_documents(chunks)


@chain
def hybrid_retriever_chain(query: str) -> list[Document]:
    """@chain 混合检索器 —— 稠密 + 稀疏加权融合。

    综合 Redis 向量语义检索和 PostgreSQL tsquery 关键词检索的优势，
    通过加权融合返回 top-15 个最相关的 Document。

    这是推荐的默认检索器，适用于大多数场景。

    使用示例：
        docs = hybrid_retriever_chain.invoke("什么是 RAG?")

        # 管道组合
        chain = hybrid_retriever_chain | format_docs | llm
        result = chain.invoke("什么是 RAG?")

    参数：
        query: 查询文本字符串。

    返回值：
        list[Document]: 按融合分数降序排列的 Document 列表（最多15个）。
    """
    chunks = hybrid_retrieve(query, top_k=15)
    return _chunks_to_documents(chunks)


@chain
def hyde_retriever_chain(inputs: dict) -> list[Document]:
    """@chain HyDE 增强检索器 —— 使用假设答案增强稠密检索。

    接受包含 query 和 hypothesis 的字典，使用假设答案进行稠密检索，
    原始查询进行稀疏检索，两者融合后返回结果。

    使用示例：
        # 需要先通过 LLM 生成 hypothesis（通常在 hyde_node 中完成）
        docs = hyde_retriever_chain.invoke({
            "query": "如何优化数据库性能?",
            "hypothesis": "数据库性能优化通常包括索引优化、查询优化..."
        })

    参数：
        inputs (dict): 包含以下键的字典：
            - query (str): 原始查询文本（用于稀疏检索）
            - hypothesis (str): 假设答案文本（用于稠密检索）

    返回值：
        list[Document]: 按融合分数降序排列的 Document 列表（最多15个）。
    """
    query = inputs.get("query", "")
    hypothesis = inputs.get("hypothesis", "")
    if hypothesis:
        chunks = hyde_hybrid_retrieve(query, hypothesis, top_k=15)
    else:
        chunks = hybrid_retrieve(query, top_k=15)
    return _chunks_to_documents(chunks)


# ============================================================================
# LangChain BaseRetriever 实现（面向对象风格）
# ============================================================================
# 对于需要更复杂检索逻辑的场景，可以继承 BaseRetriever 实现自定义检索器。
# BaseRetriever 是 @chain 装饰器的面向对象等价物，提供相同的 Runnable 接口。


class HybridRetriever(BaseRetriever):
    """LangChain 标准检索器 —— 混合检索（稠密 + 稀疏融合）。

    继承 BaseRetriever，实现 _get_relevant_documents 方法。
    可以配置检索参数（top_k、权重等），适合需要不同检索策略的场景。

    使用示例：
        # 创建不同配置的检索器
        retriever = HybridRetriever(top_k=10, dense_weight=0.7, sparse_weight=0.3)
        docs = retriever.invoke("查询文本")
    """

    top_k: int = 15
    """最终返回的文档数量。"""

    dense_weight: float = 0.6
    """稠密检索的融合权重。"""

    sparse_weight: float = 0.4
    """稀疏检索的融合权重。"""

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        """执行混合检索并返回 LangChain Document 列表。

        参数：
            query: 查询文本字符串。
            run_manager: LangChain 回调管理器（可选）。

        返回值：
            list[Document]: 按融合分数降序排列的 Document 列表。
        """
        chunks = hybrid_retrieve(
            query,
            top_k=self.top_k,
            dense_weight=self.dense_weight,
            sparse_weight=self.sparse_weight,
        )
        return _chunks_to_documents(chunks)


class HyDERetriever(BaseRetriever):
    """LangChain 标准检索器 —— HyDE 增强混合检索。

    使用假设答案进行稠密检索，原始查询进行稀疏检索。
    适用于短查询和口语化查询的场景。

    使用示例：
        retriever = HyDERetriever(top_k=15)
        docs = retriever.invoke("什么是 RAG?")
    """

    top_k: int = 15
    """最终返回的文档数量。"""

    dense_weight: float = 0.6
    """稠密检索的融合权重。"""

    sparse_weight: float = 0.4
    """稀疏检索的融合权重。"""

    hypothesis: str = ""
    """假设答案文本（由 HyDE 节点生成）。
    若为空字符串，则回退为标准混合检索。"""

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        """执行 HyDE 增强检索并返回 LangChain Document 列表。

        参数：
            query: 查询文本字符串。
            run_manager: LangChain 回调管理器（可选）。

        返回值：
            list[Document]: 按融合分数降序排列的 Document 列表。
        """
        if self.hypothesis:
            chunks = hyde_hybrid_retrieve(
                query, self.hypothesis,
                top_k=self.top_k,
                dense_weight=self.dense_weight,
                sparse_weight=self.sparse_weight,
            )
        else:
            chunks = hybrid_retrieve(
                query,
                top_k=self.top_k,
                dense_weight=self.dense_weight,
                sparse_weight=self.sparse_weight,
            )
        return _chunks_to_documents(chunks)


# ============================================================================
# 内部融合算法（保留用于向后兼容，新代码请使用 _rrf_fusion）
# ============================================================================

def _merge_results(
    dense_results: list[dict],
    sparse_results: list[dict],
    dense_weight: float,
    sparse_weight: float,
    top_k: int,
) -> list[dict]:
    """[已废弃] 加权融合。新代码请使用 _rrf_fusion。"""
    merged: dict[str, dict] = {}
    for r in dense_results:
        cid = r["chunk_id"]
        merged[cid] = r
        merged[cid]["score"] = r.get("score", 0) * dense_weight
    for r in sparse_results:
        cid = r["chunk_id"]
        if cid in merged:
            merged[cid]["score"] += r.get("score", 0) * sparse_weight
            merged[cid]["source"] = "hybrid"
        else:
            merged[cid] = r
            merged[cid]["score"] = r.get("score", 0) * sparse_weight
    sorted_results = sorted(merged.values(), key=lambda x: x.get("score", 0), reverse=True)
    return sorted_results[:top_k]


def _normalize_scores(results: list[dict]) -> list[dict]:
    """[已废弃] Min-Max 归一化。RRF 不需要此步骤。"""
    if not results:
        return results
    scores = [r.get("score", 0) for r in results]
    min_s = min(scores)
    max_s = max(scores)
    if max_s == min_s:
        for r in results:
            r["score"] = 1.0
    else:
        for r in results:
            r["score"] = (r.get("score", 0) - min_s) / (max_s - min_s)
    return results
