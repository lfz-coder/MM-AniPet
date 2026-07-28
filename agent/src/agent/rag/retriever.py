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

import re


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

# ── 自适应检索权重映射 ──
# 根据 query 类型动态调整稠密/稀疏在 RRF 融合中的权重。
# semantic: 概念理解类问题，偏语义；precise: 精确查找类，偏关键词。
QUERY_TYPE_WEIGHTS = {
    "semantic": {"dense": 0.75, "sparse": 0.25},
    "precise":  {"dense": 0.20, "sparse": 0.80},
    "mixed":    {"dense": 0.50, "sparse": 0.50},
}


def _classify_query(query: str) -> str:
    """零延迟查询分类 —— 纯规则，不调用 LLM。

    根据 query 的语言特征判断其属于概念理解型（semantic）、
    精确查找型（precise）还是混合型（mixed）。

    分类信号：

      semantic 信号（+1 分 / 条）：
        - 以"什么/如何/为什么/怎么/怎样/请解释/介绍一下/说说"开头
        - 以问号（？?）结尾
        - 句子长度 > 20 个汉字/英文单词
        - 含概念性关键词：区别、对比、优缺点、原理、概念、定义、作用、意义、特点、
          分类、流程、方法、步骤、原因、背景、概述、总结

      precise 信号（+1 分 / 条）：
        - 含错误码模式：E10023、0xDEAD、ERR_XXX、500/404 等 HTTP 状态码
        - 含版本号：3.12.1、v2.0.0 等
        - 含数字+单位：100W、500mA、2.5GHz 等
        - 含明显的产品型号：字母+数字组合（X2000、RTX4090、iPhone15）
        - 句子很短（< 8 个字符）且不含疑问词
        - 含价格/配置/参数/规格/尺寸/重量等精确属性词

      Args:
          query: 用户查询文本。

      Returns:
          str: "semantic" | "precise" | "mixed"
    """
    semantic_score = 0
    precise_score = 0

    text = query.strip()
    text_lower = text.lower()
    char_count = len(text)

    # ── semantic 信号 ──
    # 疑问词开头
    semantic_starters = (
        r'^(什么|如何|为什么|怎么|怎样|是否|有没有|哪些|哪[个种些]|'
        r'请解释|解释一下|介绍一下|说说|介绍下|阐述|概述|总结|归纳)'
    )
    if re.search(semantic_starters, text):
        semantic_score += 1

    # 问号结尾
    if re.search(r'[？?]$', text):
        semantic_score += 1

    # 长句子（中文字数或英文单词数 > 20）
    # 粗略估算：中文字符 + 英文单词
    chinese_chars = len(re.findall(r'[一-鿿]', text))
    english_words = len(re.findall(r'[a-zA-Z]+', text))
    if chinese_chars + english_words > 20:
        semantic_score += 1

    # 概念性关键词
    concept_keywords = (
        r'区别|对比|比较|优缺点|优点|缺点|原理|概念|定义|'
        r'作用|意义|特点|特征|分类|流程|方法|步骤|原因|'
        r'背景|概述|总结|归纳|关系|影响|趋势|发展|历史|'
        r'组成部分|组成|结构|架构|设计|思想|本质'
    )
    if re.search(concept_keywords, text):
        semantic_score += 1

    # ── precise 信号 ──
    # 错误码模式: E10023, ERR_TIMEOUT, 0xDEADBEEF, 500/404
    error_patterns = (
        r'\b[A-Z]\d{4,}\b|'              # E10023, P1234（单字母+4位以上数字）
        r'[A-Z]{2,}[_-]?\d{3,}|'         # ERR_500, SYS_10023
        r'0x[0-9A-Fa-f]{3,}|'            # 0xDEAD
        r'\b[45]\d{2}\b'                 # HTTP 500, 404
    )
    if re.search(error_patterns, text):
        precise_score += 1

    # 版本号: 3.12.1, v2.0.0
    if re.search(r'\bv?\d+\.\d+(\.\d+)?\b', text):
        precise_score += 1

    # 数字+单位: 100W, 500mA, 2.5GHz, 32GB, 256mm
    if re.search(r'\d+\.?\d*\s*(W|kW|mA|A|V|GHz|MHz|GB|MB|TB|mm|cm|m|kg|g|元|块)\b', text):
        precise_score += 1

    # 产品型号: 字母+数字组合（X2000, RTX4090, iPhone15）
    if re.search(r'\b[A-Z]{2,}[-\s]?\d{2,}[A-Za-z]*\b', text):
        precise_score += 1

    # 很短且无问号 → 大概率是关键词搜索
    if char_count < 8 and not re.search(r'[？?]', text) and chinese_chars < 4:
        precise_score += 1

    # 精确属性词
    precise_keywords = (
        r'价格|多少钱|售价|配置|参数|规格|尺寸|重量|功率|'
        r'容量|速度|频率|分辨率|型号|版本号|日期|时间|'
        r'地址|端口|路径|文件名|函数名'
    )
    if re.search(precise_keywords, text):
        precise_score += 1

    # ── 后处理：强 precise 信号应抑制弱 semantic 信号 ──
    # 当 query 包含错误码、版本号等精确标识符时，"怎么解决/如何使用"
    # 这类词本质上是操作指引而非概念理解，不应归入 semantic。
    if precise_score >= 2 and semantic_score == 1:
        # 只有一个 semantic 信号（通常是疑问词），且 precise 信号≥2
        # → 主导倾向是精确查找
        semantic_score = 0

    # ── 判定 ──
    if semantic_score > precise_score:
        return "semantic"
    elif precise_score > semantic_score:
        return "precise"
    else:
        return "mixed"


def _weighted_rrf_fusion(
    result_sets: list[list[dict]],
    top_k: int = 15,
    k: int = RRF_K,
    dense_weight: float = 0.5,
    sparse_weight: float = 0.5,
) -> list[dict]:
    """加权 RRF 融合 —— 在排名融合基础上引入稠密/稀疏权重。

    相比纯 RRF（_rrf_fusion），此函数对稠密路和稀疏路的 RRF 分数
    分别乘以对应权重后再累加，从而实现"倾向语义"或"倾向关键词"的动态调整。

    公式:
        score = w_dense × Σ(1/(k+rank_dense_i)) + w_sparse × Σ(1/(k+rank_sparse_j))
        其中 rank_dense_i 是该文档在稠密结果中的排名位置，
        rank_sparse_j 是其在稀疏结果中的排名位置。

    约定:
        result_sets[0] = dense results（稠密向量检索结果）
        result_sets[1] = sparse results（稀疏关键词检索结果）

    Args:
        result_sets: 多路检索结果列表，第 0 路为 dense，第 1 路为 sparse。
        top_k: 最终返回数量。
        k: RRF 平滑常数，默认 60。
        dense_weight: 稠密路权重。
        sparse_weight: 稀疏路权重。

    Returns:
        list[dict]: 加权 RRF 融合并截断后的结果列表。
    """
    if len(result_sets) < 2:
        return _rrf_fusion(result_sets, top_k=top_k, k=k)

    dense_results, sparse_results = result_sets[0], result_sets[1]
    rrf_scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}

    # 稠密路（加权）
    for rank, chunk in enumerate(dense_results, start=1):
        cid = chunk.get("chunk_id", "")
        if not cid:
            continue
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + dense_weight / (k + rank)
        if cid not in chunk_map:
            chunk_map[cid] = dict(chunk)

    # 稀疏路（加权）
    for rank, chunk in enumerate(sparse_results, start=1):
        cid = chunk.get("chunk_id", "")
        if not cid:
            continue
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + sparse_weight / (k + rank)
        if cid not in chunk_map:
            chunk_map[cid] = dict(chunk)

    # 按加权 RRF 分数降序排列
    sorted_ids = sorted(rrf_scores, key=lambda cid: rrf_scores[cid], reverse=True)
    fused = []
    for cid in sorted_ids[:top_k]:
        chunk = chunk_map[cid]
        chunk["score"] = rrf_scores[cid]
        chunk["source"] = "rrf_weighted"
        fused.append(chunk)
    return fused


def _weighted_rrf_fusion_multi(
    weighted_sets: list[tuple[list[dict], float]],
    top_k: int = 15,
    k: int = RRF_K,
) -> list[dict]:
    """多路加权 RRF 融合 —— 支持任意数量的带权结果集。

    每路结果附带一个 weight，在 RRF 排名分数基础上乘以该权重后累加。
    适用于 multi_query_retrieve 等需要多子查询多路融合的场景。

    Args:
        weighted_sets: [(results, weight), ...] 每路结果及其权重。
        top_k: 最终返回数量。
        k: RRF 平滑常数。

    Returns:
        list[dict]: 加权 RRF 融合并截断后的结果列表。
    """
    rrf_scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}

    for results, weight in weighted_sets:
        for rank, chunk in enumerate(results, start=1):
            cid = chunk.get("chunk_id", "")
            if not cid:
                continue
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + weight / (k + rank)
            if cid not in chunk_map:
                chunk_map[cid] = dict(chunk)

    sorted_ids = sorted(rrf_scores, key=lambda cid: rrf_scores[cid], reverse=True)
    fused = []
    for cid in sorted_ids[:top_k]:
        chunk = chunk_map[cid]
        chunk["score"] = rrf_scores[cid]
        chunk["source"] = "rrf_weighted_multi"
        fused.append(chunk)
    return fused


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
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[dict]:
    """自适应混合检索：根据 query 特征动态调整稠密/稀疏权重。

    内部流程：
      1. _classify_query(query) → 判定为 semantic / precise / mixed
      2. 查 QUERY_TYPE_WEIGHTS 获取对应权重
      3. 两路各取 20 个候选
      4. _weighted_rrf_fusion() 按照权重融合排名

    dense_weight / sparse_weight 保留参数以向后兼容，
    但在默认路径中不使用（由自适应分类决定权重）。

    参数：
        query: 用户查询文本。
        top_k: 最终返回的结果数量，默认15。
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 加权 RRF 融合后的检索结果列表。
    """
    return adaptive_hybrid_retrieve(
        query, top_k=top_k,
        filter_active=filter_active, access_levels=access_levels,
    )


def adaptive_hybrid_retrieve(
    query: str, top_k: int = 15,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[dict]:
    """自适应混合检索 —— 根据 query 特征动态选择稠密/稀疏融合权重。

    分类 → 权重映射 → 加权 RRF 融合。

    参数：
        query: 用户查询文本。
        top_k: 最终返回的结果数量，默认15。
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 加权 RRF 融合后的检索结果列表，每项附加 query_type 字段。
    """
    query_type = _classify_query(query)
    weights = QUERY_TYPE_WEIGHTS.get(query_type, QUERY_TYPE_WEIGHTS["mixed"])

    dense_results = retrieve_dense(
        query, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )
    sparse_results = retrieve_sparse(
        query, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )

    results = _weighted_rrf_fusion(
        [dense_results, sparse_results],
        top_k=top_k,
        dense_weight=weights["dense"],
        sparse_weight=weights["sparse"],
    )

    # 附带 query_type，供下游（如 generate_rag_node）参考
    for r in results:
        r.setdefault("metadata", {})
        r["metadata"]["query_type"] = query_type

    return results


def hyde_hybrid_retrieve(
    query: str,
    hypothesis: str,
    top_k: int = 15,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[dict]:
    """HyDE 增强混合检索：假设答案做稠密检索 + 原始查询做稀疏检索，自适应加权 RRF。

    稠密检索使用假设答案（与文档嵌入空间更接近），
    稀疏检索使用原始查询（精确关键词匹配），
    两路结果通过自适应加权 RRF 融合。

    参数：
        query: 原始用户查询（用于稀疏检索 + 自适应分类）。
        hypothesis: LLM 生成的假设性答案（用于稠密检索）。
        top_k: 最终返回的结果数量，默认15。
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 加权 RRF 融合后的检索结果列表。
    """
    query_type = _classify_query(query)
    weights = QUERY_TYPE_WEIGHTS.get(query_type, QUERY_TYPE_WEIGHTS["mixed"])

    dense_results = retrieve_dense(
        hypothesis, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )
    sparse_results = retrieve_sparse(
        query, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )

    results = _weighted_rrf_fusion(
        [dense_results, sparse_results],
        top_k=top_k,
        dense_weight=weights["dense"],
        sparse_weight=weights["sparse"],
    )

    for r in results:
        r.setdefault("metadata", {})
        r["metadata"]["query_type"] = query_type

    return results


def multi_query_retrieve(
    queries: list[str],
    hypothesis: str = "",
    top_k: int = 15,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[dict]:
    """多查询增强检索：自适应权重 + 多子查询多路 RRF 融合。

    适用于 complex/multi_hop 类型查询 —— 每个子查询的稠密/稀疏路
    按自适应权重参与融合，多子查询结果通过加权 RRF 统一排序。

    Args:
        queries: 多个查询变体 / 子查询列表。第一个 query 用于自适应分类。
        hypothesis: HyDE 假设答案（可选，非空时额外增加一路稠密检索）。
        top_k: 最终返回数量。
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    Returns:
        list[dict]: 加权 RRF 融合后的检索结果列表。
    """
    # 用第一个原始 query 做分类（子查询是 LLM 生成的，可能失去原始特征）
    primary_query = queries[0] if queries else ""
    query_type = _classify_query(primary_query)
    weights = QUERY_TYPE_WEIGHTS.get(query_type, QUERY_TYPE_WEIGHTS["mixed"])

    # 多子查询 → 多对 (dense, sparse)，全部参与融合
    # dense 和 sparse 结果分组加权
    all_weighted: list[tuple[list[dict], float]] = []

    for q in queries:
        dense_r = retrieve_dense(
            q, top_k=20,
            filter_active=filter_active, access_levels=access_levels,
        )
        sparse_r = retrieve_sparse(
            q, top_k=20,
            filter_active=filter_active, access_levels=access_levels,
        )
        if dense_r:
            all_weighted.append((dense_r, weights["dense"]))
        if sparse_r:
            all_weighted.append((sparse_r, weights["sparse"]))

    # HyDE 路：假设答案做稠密检索，权重同 dense
    if hypothesis:
        hyde_dense = retrieve_dense(
            hypothesis, top_k=20,
            filter_active=filter_active, access_levels=access_levels,
        )
        if hyde_dense:
            all_weighted.append((hyde_dense, weights["dense"]))

    # 统一加权 RRF
    return _weighted_rrf_fusion_multi(all_weighted, top_k=top_k)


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
def dense_retriever(
    query: str,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[Document]:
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
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[Document]: 按相似度降序排列的 Document 列表。
    """
    chunks = retrieve_dense(
        query, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )
    return _chunks_to_documents(chunks)


@chain
def sparse_retriever(
    query: str,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[Document]:
    """@chain 稀疏关键词检索器 —— 基于 PostgreSQL tsquery 的精确关键词匹配。

    基于 PostgreSQL tsvector/tsquery 进行全文搜索，使用 ts_rank 评分，
    适合精确匹配专有名词、代码片段等场景。

    使用示例：
        docs = sparse_retriever.invoke("PythonException")

    参数：
        query: 查询文本字符串。
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[Document]: 按 BM25 分数降序排列的 Document 列表。
    """
    chunks = retrieve_sparse(
        query, top_k=20,
        filter_active=filter_active, access_levels=access_levels,
    )
    return _chunks_to_documents(chunks)


@chain
def hybrid_retriever_chain(
    query: str,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[Document]:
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
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[Document]: 按融合分数降序排列的 Document 列表（最多15个）。
    """
    chunks = hybrid_retrieve(
        query, top_k=15,
        filter_active=filter_active, access_levels=access_levels,
    )
    return _chunks_to_documents(chunks)


@chain
def hyde_retriever_chain(
    inputs: dict,
    filter_active: bool = True,
    access_levels: list[str] | None = None,
) -> list[Document]:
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
        filter_active: 是否仅检索活跃文档版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[Document]: 按融合分数降序排列的 Document 列表（最多15个）。
    """
    query = inputs.get("query", "")
    hypothesis = inputs.get("hypothesis", "")
    if hypothesis:
        chunks = hyde_hybrid_retrieve(
            query, hypothesis, top_k=15,
            filter_active=filter_active, access_levels=access_levels,
        )
    else:
        chunks = hybrid_retrieve(
            query, top_k=15,
            filter_active=filter_active, access_levels=access_levels,
        )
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

    filter_active: bool = True
    """是否仅检索活跃文档版本（默认 True）。"""

    access_levels: list[str] | None = None
    """可选，权限级别白名单。"""

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        """执行自适应混合检索并返回 LangChain Document 列表。"""
        chunks = hybrid_retrieve(
            query, top_k=self.top_k,
            filter_active=self.filter_active,
            access_levels=self.access_levels,
        )
        return _chunks_to_documents(chunks)


class HyDERetriever(BaseRetriever):
    """LangChain 标准检索器 —— HyDE 增强混合检索（自适应权重）。

    使用假设答案进行稠密检索，原始查询进行稀疏检索。
    检索权重根据 query 特征自适应调整。
    适用于短查询和口语化查询的场景。

    使用示例：
        retriever = HyDERetriever(top_k=15)
        docs = retriever.invoke("什么是 RAG?")
    """

    top_k: int = 15
    """最终返回的文档数量。"""

    hypothesis: str = ""
    """假设答案文本（由 HyDE 节点生成）。
    若为空字符串，则回退为标准自适应混合检索。"""

    filter_active: bool = True
    """是否仅检索活跃文档版本（默认 True）。"""

    access_levels: list[str] | None = None
    """可选，权限级别白名单。"""

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        """执行 HyDE 增强自适应检索并返回 LangChain Document 列表。"""
        if self.hypothesis:
            chunks = hyde_hybrid_retrieve(
                query, self.hypothesis, top_k=self.top_k,
                filter_active=self.filter_active,
                access_levels=self.access_levels,
            )
        else:
            chunks = hybrid_retrieve(
                query, top_k=self.top_k,
                filter_active=self.filter_active,
                access_levels=self.access_levels,
            )
        return _chunks_to_documents(chunks)


# ============================================================================
# anchor_id 去重
# ============================================================================


def _dedup_by_anchor(chunks: list[dict]) -> list[dict]:
    """相同 anchor_id 只保留最新 doc_version 的 chunk。"""
    seen: dict[str, tuple[dict, int]] = {}
    for c in chunks:
        aid = c.get("metadata", {}).get("anchor_id", "")
        ver = c.get("metadata", {}).get("doc_version", 1)
        if not aid:
            seen[id(c)] = (c, ver)  # 无 anchor → 用对象 id 区分
        elif aid not in seen or ver > seen[aid][1]:
            seen[aid] = (c, ver)
    return [v[0] for v in seen.values()]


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
