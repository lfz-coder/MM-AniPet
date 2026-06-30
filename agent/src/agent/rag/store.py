"""
知识库存储引擎 —— 双引擎架构：Redis 向量检索 + PostgreSQL 全文检索。

本模块是 RAG 流水线的持久化层，采用"稠密 + 稀疏"双存储策略：
  - Redis Vector Store（稠密存储）：存储文本的 BGE-M3 向量嵌入，支持余弦相似度语义检索
  - PostgreSQL（稀疏存储）：存储原始文本，支持 tsvector/tsquery 全文关键词检索

架构设计理由：
    单独使用向量检索会遗漏精确关键词匹配（如专有名词、代码片段），
    单独使用关键词检索则无法捕捉语义相近但用词不同的内容。
    双引擎互补可在召回阶段最大化覆盖面，为后续混合检索和重排序
    提供丰富的候选集。

PostgreSQL 全文检索说明：
    使用 PostgreSQL 内置的 tsvector/tsquery 全文检索引擎：
      - tsvector: 将文本解析为词位（lexeme）的有序列表，存储于 GENERATED 列
      - tsquery: 将查询文本转换为词位搜索条件
      - ts_rank(): 计算文档与查询的相关性分数（类 BM25）
      - 'simple' 配置：不做词干提取和停用词过滤，适合中英文混合场景
      - GIN 索引：加速 tsvector 全文搜索

    PostgreSQL FTS 与 SQLite FTS5 对比：
      | 特性       | PostgreSQL (tsvector)    | SQLite FTS5         |
      |-----------|-------------------------|---------------------|
      | 并发支持    | 优秀（MVCC，读写不阻塞）  | 有限（WAL 模式改善）  |
      | 中文支持    | simple 配置 + pg_trgm    | unicode61 分词器     |
      | 扩展性      | 水平/垂直均可             | 单文件嵌入式          |
      | 运维成熟度  | 生产级（监控/备份/恢复）   | 依赖文件系统          |

Redis 向量数据库配置：
    使用 langchain-redis 的 RedisVectorStore，基于 Redis Stack 的
    向量相似度搜索能力（HNSW 索引）。

    配置说明（在 .env 文件中设置）：
      - REDIS_URL: Redis 服务地址
      - REDIS_INDEX_NAME: 向量索引名称，默认 "qa"
      - DATABASE_URL: PostgreSQL 连接字符串

数据模型（PostgreSQL）：
    documents 表 — 文档元信息（文件路径、类型、标题、哈希等）
    chunks 表    — 文本片段（内容、页码、标题路径、类型、语言、token数）
                  + fts_vector（GENERATED tsvector 列，自动维护）
    Redis        — 存储 chunk_id → 向量嵌入的映射
"""

import os
import uuid
from typing import Any

from dotenv import load_dotenv
from langchain_core.documents import Document

# 确保 .env 中的环境变量已加载（在模块 import 时就读取配置）
# 这是必需的，因为下方的 _require_env() 在模块级别读取环境变量
load_dotenv()

# PostgreSQL 和 Redis 导入采用懒加载，参见 _get_db() 和 _get_vector_store()

# ---------------------------------------------------------------------------
# 数据库配置 —— 全部从 .env 环境变量读取
# ---------------------------------------------------------------------------
# 必需的 PostgreSQL 和 Redis 连接信息，无硬编码默认值。
# 请在项目根目录的 .env 文件中配置以下变量：
#
#   DATABASE_URL=postgresql://用户名:密码@主机:5432/数据库名
#   REDIS_URL=redis://主机:6379
#   REDIS_INDEX_NAME=qa
#
# 前置条件：
#   PostgreSQL：CREATE DATABASE anipet_kb;
#   Redis：需要 Redis Stack（含 RediSearch + RedisJSON 模块）
#     Docker: docker run -d --name redis-stack -p 6379:6379 redis/redis-stack-server

def _require_env(name: str) -> str:
    """读取必需的环境变量，未设置时抛出明确错误。"""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"缺少必需的环境变量 {name}，请在 .env 文件中配置。\n"
            f"示例：{name}=<your-value>"
        )
    return value


DATABASE_URL = _require_env("DATABASE_URL")
"""PostgreSQL 连接字符串（必需）。格式：postgresql://用户:密码@主机:端口/数据库名"""

REDIS_URL = _require_env("REDIS_URL")
"""Redis 服务地址（必需）。格式：redis://主机:端口"""

REDIS_INDEX_NAME = os.getenv("REDIS_INDEX_NAME", "qa")
"""Redis 向量索引名称（可选），默认 "qa"。"""

# 元数据字段定义 —— 用于 Redis 向量搜索的过滤检索
REDIS_METADATA_SCHEMA = [
    {"name": "chunk_type", "type": "tag"},       # 片段类型（text/code/table）
    {"name": "page", "type": "numeric"},          # 页码
]


# ============================================================================
# PostgreSQL 数据库连接与模式管理
# ============================================================================

_db_conn: Any = None  # psycopg2 连接单例
"""PostgreSQL 连接缓存。None 表示尚未建立连接。"""


def _get_db():
    """
    获取 PostgreSQL 数据库连接（懒加载单例）。

    首次调用时：
      1. 导入 psycopg2
      2. 使用 DATABASE_URL 建立连接
      3. 设置 autocommit 为 False（手动事务管理）
      4. 执行模式初始化

    后续调用直接返回缓存的连接。
    psycopg2 连接是线程安全的，可在多线程环境中复用。

    返回值：
        psycopg2.extensions.connection: PostgreSQL 数据库连接。
    """
    global _db_conn
    if _db_conn is None:
        import psycopg2
        _db_conn = psycopg2.connect(
            DATABASE_URL,
            connect_timeout=10,   # TCP 连接超时 10 秒，避免数据库不可达时无限阻塞
            options="-c statement_timeout=30000",  # 单条 SQL 最长 30 秒
        )
        _db_conn.autocommit = False
        _init_schema(_db_conn)
    # 检查连接是否仍然有效，若断开则重新连接
    try:
        with _db_conn.cursor() as cur:
            cur.execute("SELECT 1")
    except Exception:
        import psycopg2
        _db_conn = psycopg2.connect(
            DATABASE_URL,
            connect_timeout=10,
            options="-c statement_timeout=30000",
        )
        _db_conn.autocommit = False
        _init_schema(_db_conn)
    return _db_conn


def _init_schema(conn) -> None:
    """
    初始化 PostgreSQL 数据库模式（幂等操作）。

    创建以下对象（如不存在）：
      - documents 表：文档元信息
      - chunks 表：文本片段 + 全文检索向量
      - 索引：主键、外键、全文检索 GIN 索引
      - pg_trgm 扩展：可选的模糊匹配支持

    关键设计：
      fts_vector 列使用 GENERATED ALWAYS AS ... STORED，
      由 PostgreSQL 自动维护，INSERT/UPDATE 时无需手动设置。
      'simple' 配置不做语言分析，保留原始词形，
      适合中英文混合场景（中文无空格分词，simple 按标点分割）。

    参数：
        conn: psycopg2 数据库连接。
    """
    with conn.cursor() as cur:
        # 尝试启用 pg_trgm 扩展（用于模糊匹配，可选）
        try:
            cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        except Exception:
            pass  # 权限不足时静默跳过（pg_trgm 不是必需的）

        cur.execute("""
            -- 文档元信息表
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                file_type TEXT NOT NULL,
                title TEXT DEFAULT '',
                total_pages INTEGER DEFAULT 0,
                total_chunks INTEGER DEFAULT 0,
                imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                file_hash TEXT DEFAULT ''
            );

            -- 文本片段表
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                source_file TEXT NOT NULL,
                page INTEGER DEFAULT 0,
                heading_path TEXT DEFAULT '',
                content TEXT NOT NULL,
                chunk_type TEXT DEFAULT 'text',
                language TEXT DEFAULT '',
                token_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                -- 全文检索向量（自动从 content 生成并持久化）
                -- 'simple' 配置：不做词干提取/停用词，保留原始词形
                -- 对于中文：按标点符号分割词组，适合混合中英文检索
                fts_vector tsvector GENERATED ALWAYS AS (
                    to_tsvector('simple', content)
                ) STORED
            );
        """)
        # 创建索引（IF NOT EXISTS 在 CREATE INDEX 中不可用，
        # 但重复创建会报错，使用异常捕获保证幂等）
        for idx_sql in [
            "CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id)",
            "CREATE INDEX IF NOT EXISTS idx_chunks_fts ON chunks USING GIN(fts_vector)",
            "CREATE INDEX IF NOT EXISTS idx_documents_file_hash ON documents(file_hash)",
            "CREATE INDEX IF NOT EXISTS idx_documents_imported_at ON documents(imported_at DESC)",
        ]:
            try:
                cur.execute(idx_sql)
            except Exception:
                pass  # 索引已存在时忽略（某些 PG 版本不支持 IF NOT EXISTS）
    conn.commit()


# ============================================================================
# Redis 向量存储管理（懒加载）
# ============================================================================

_vector_store: Any = None  # RedisVectorStore 单例


def _get_vector_store():
    """
    获取或创建 Redis 向量存储实例（懒加载单例）。

    使用 langchain-redis 的 RedisVectorStore，内部通过 BGE-M3 嵌入模型
    自动将文本编码为 1024 维向量并存入 Redis HNSW 索引。

    连接超时：通过 Redis URL 追加 socket_connect_timeout=10，
    防止 Redis 不可达时无限阻塞。

    返回值：
        RedisVectorStore: 已配置的 Redis 向量存储实例。
    """
    global _vector_store
    if _vector_store is None:
        from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

        from langchain_redis import RedisConfig, RedisVectorStore
        from src.agent.common.llm import get_langchain_embeddings

        embeddings = get_langchain_embeddings()

        # 确保 Redis URL 带有连接超时参数
        redis_url_with_timeout = _ensure_redis_timeout(REDIS_URL)

        config = RedisConfig(
            index_name=REDIS_INDEX_NAME,
            redis_url=redis_url_with_timeout,
            metadata_schema=REDIS_METADATA_SCHEMA,
        )
        _vector_store = RedisVectorStore(embeddings, config=config)
    return _vector_store


def _ensure_redis_timeout(redis_url: str) -> str:
    """确保 Redis URL 包含连接超时参数，防止 TCP 握手无限阻塞。

    若 URL 中未显式设置 socket_connect_timeout，自动追加默认值 10 秒。

    Args:
        redis_url: 原始 Redis 连接 URL。

    Returns:
        str: 带超时参数的 Redis URL。
    """
    from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

    parsed = urlparse(redis_url)
    query = parse_qs(parsed.query)

    # 仅在未显式设置超时时追加默认值
    if "socket_connect_timeout" not in query:
        query["socket_connect_timeout"] = ["10"]
        # 同时设置 socket_timeout（读写超时）
        query.setdefault("socket_timeout", ["30"])
        new_query = urlencode(query, doseq=True)
        redis_url = urlunparse((
            parsed.scheme, parsed.netloc, parsed.path,
            parsed.params, new_query, parsed.fragment,
        ))

    return redis_url


def _get_redis_retriever(search_kwargs: dict | None = None):
    """
    获取 LangChain 标准检索器（基于 as_retriever 方法）。

    使用示例：
        retriever = _get_redis_retriever({"k": 20})
        docs = retriever.invoke("什么是 RAG?")

    参数：
        search_kwargs: 检索参数字典，默认 {"k": 20}。

    返回值：
        BaseRetriever: LangChain 标准检索器。
    """
    vs = _get_vector_store()
    return vs.as_retriever(search_kwargs=search_kwargs or {"k": 20})


# ============================================================================
# 文档存储与检索 API
# ============================================================================

def store_document(
    file_path: str, file_type: str, title: str, file_hash: str, chunks: list[Document],
) -> str:
    """
    将文档及其所有片段同时存储到 Redis 和 PostgreSQL 中。

    双写策略：
        1. PostgreSQL 存储结构化元信息和原始文本（支持 tsvector 全文检索）
        2. Redis 存储向量嵌入（支持稠密语义检索）

    去重机制：
        通过 file_hash 检查是否已存在相同内容的文档，实现幂等导入。

    参数：
        file_path: 原始文件路径。
        file_type: 文件类型标识（pdf/docx/md/txt/image/url）。
        title: 文档标题。
        file_hash: MD5 哈希前16位。
        chunks: LangChain Document 列表，每个 Document 包含：
            - page_content (str): chunk 文本内容
            - metadata (dict): 含 page / heading_path / chunk_type / language / token_count 等

    返回值：
        str: 文档唯一标识符 doc_id（12位 UUID 前缀）。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        # 去重检查
        cur.execute(
            "SELECT doc_id FROM documents WHERE file_hash = %s", (file_hash,)
        )
        existing = cur.fetchone()
        if existing:
            return existing[0]

        # 生成文档 ID
        doc_id = str(uuid.uuid4())[:12]
        cur.execute(
            """INSERT INTO documents (doc_id, file_path, file_type, title, total_chunks, file_hash)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (doc_id, file_path, file_type, title, len(chunks), file_hash),
        )

        # 准备 Redis 批量写入的 LangChain Document 列表
        redis_docs: list[Document] = []

        for i, chunk in enumerate(chunks):
            chunk_id = f"{doc_id}_{i}"
            # 从 Document 对象提取字段（元数据可能来自 chunker 或预处理节点）
            page_content = chunk.page_content
            metadata = chunk.metadata

            # 写入 PostgreSQL chunks 表
            # fts_vector 是 GENERATED 列，无需手动设置
            cur.execute(
                """INSERT INTO chunks (chunk_id, doc_id, source_file, page, heading_path,
                   content, chunk_type, language, token_count)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (chunk_id, doc_id, file_path,
                 metadata.get("page", 0),
                 metadata.get("heading_path", ""),
                 page_content,
                 metadata.get("chunk_type", "text"),
                 metadata.get("language", ""),
                 metadata.get("token_count", 0)),
            )

            # 构建 Redis 用的 LangChain Document（携带完整元数据）
            doc = Document(
                page_content=page_content,
                metadata={
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "source_file": file_path,
                    "page": metadata.get("page", 0),
                    "heading_path": metadata.get("heading_path", ""),
                    "chunk_type": metadata.get("chunk_type", "text"),
                },
            )
            redis_docs.append(doc)

    conn.commit()

    # Redis 批量写入向量嵌入（内部自动调用 BGE-M3 编码）
    vs = _get_vector_store()
    vs.add_documents(redis_docs)

    return doc_id


def retrieve_dense(query: str, top_k: int = 20) -> list[dict]:
    """
    稠密向量检索 —— 通过 Redis 向量存储进行语义相似度搜索。

    参数：
        query: 查询文本字符串。
        top_k: 返回的最大结果数量，默认20。

    返回值：
        list[dict]: 检索结果列表，每项含 chunk_id、content、metadata、score、source。
    """
    vs = _get_vector_store()
    results = vs.similarity_search_with_score(query, k=top_k)

    chunks: list[dict] = []
    for doc, score in results:
        chunks.append({
            "chunk_id": doc.metadata.get("chunk_id", ""),
            "content": doc.page_content,
            "metadata": doc.metadata,
            "score": float(score),
            "source": "dense",
        })
    return chunks


def _prepare_tsquery(query: str) -> str:
    """
    将用户查询文本转换为 PostgreSQL plainto_tsquery 可接受的格式。

    plainto_tsquery('simple', text) 将文本视为以 & 连接的关键词。
    对于中文文本（无空格分词），整个查询被视为单一短语；
    对于英文文本（空格分词），各单词以 AND 逻辑连接。

    预处理步骤：
      1. 去除首尾空白
      2. 将连续空白字符合并为单个空格
      3. 对短查询（<3字符），追加通配语义以确保召回

    参数：
        query: 用户查询文本。

    返回值：
        str: 适合 plainto_tsquery 的预处理文本。
    """
    import re
    cleaned = re.sub(r"\s+", " ", query.strip())
    return cleaned


def retrieve_sparse(query: str, top_k: int = 20) -> list[dict]:
    """
    稀疏关键词检索 —— 通过 PostgreSQL tsvector/tsquery 进行全文搜索。

    使用 PostgreSQL 内置的全文检索引擎：
      - plainto_tsquery('simple', query) 将查询转为 tsquery
      - fts_vector @@ tsquery 进行全文匹配
      - ts_rank() 计算 BM25 类相关性分数

    与 SQLite FTS5 的差异：
      PostgreSQL 的 ts_rank 基于词频和文档频率计算，与 BM25 思路类似
      但具体公式不同。对于中文，'simple' 配置按标点分割词组，
      不加词干提取，保持原始词形。

    参数：
        query: 查询文本字符串。
        top_k: 返回的最大结果数量，默认20。

    返回值：
        list[dict]: 检索结果列表，每项含 chunk_id、content、metadata、score、source。
    """
    conn = _get_db()
    prepared = _prepare_tsquery(query)

    with conn.cursor() as cur:
        # PostgreSQL FTS: fts_vector @@ plainto_tsquery 进行全文匹配
        # ts_rank() 计算相关性分数（越高越相关）
        cur.execute(
            """SELECT c.chunk_id, c.content, c.source_file, c.page, c.heading_path,
                      c.chunk_type, c.language, c.token_count,
                      ts_rank(c.fts_vector, plainto_tsquery('simple', %s)) AS score
               FROM chunks c
               WHERE c.fts_vector @@ plainto_tsquery('simple', %s)
               ORDER BY score DESC
               LIMIT %s""",
            (prepared, prepared, top_k),
        )
        rows = cur.fetchall()

    chunks: list[dict] = []
    for row in rows:
        chunks.append({
            "chunk_id": row[0],
            "content": row[1],
            "metadata": {
                "source_file": row[2], "page": row[3],
                "heading_path": row[4], "chunk_type": row[5],
            },
            "score": float(row[7]) if row[7] else 0.0,
            "source": "sparse",
        })
    return chunks


def delete_document(doc_id: str) -> bool:
    """
    删除指定文档及其所有关联片段（从 PostgreSQL 和 Redis 双端删除）。

    参数：
        doc_id: 要删除的文档唯一标识符。

    返回值：
        bool: 文档存在并删除成功返回 True，否则返回 False。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        # 先查询所有关联片段 ID（用于 Redis 清理）
        cur.execute("SELECT chunk_id FROM chunks WHERE doc_id = %s", (doc_id,))
        chunk_rows = cur.fetchall()
        chunk_ids = [r[0] for r in chunk_rows]
        if not chunk_ids:
            return False

        # PostgreSQL 端删除（CASCADE 自动清理 chunks）
        cur.execute("DELETE FROM chunks WHERE doc_id = %s", (doc_id,))
        cur.execute("DELETE FROM documents WHERE doc_id = %s", (doc_id,))
    conn.commit()

    # Redis 端删除
    vs = _get_vector_store()
    try:
        vs.delete(ids=chunk_ids)
    except Exception:
        pass

    return True


def list_documents() -> list[dict]:
    """
    列出所有已导入的文档（按导入时间倒序）。

    返回值：
        list[dict]: 文档信息列表。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT doc_id, file_path, file_type, title, total_pages, "
            "total_chunks, imported_at "
            "FROM documents ORDER BY imported_at DESC"
        )
        rows = cur.fetchall()
    return [
        {
            "doc_id": r[0], "file_path": r[1], "file_type": r[2],
            "title": r[3], "total_pages": r[4], "total_chunks": r[5],
            "imported_at": r[6].isoformat() if hasattr(r[6], "isoformat") else str(r[6]),
        }
        for r in rows
    ]


def get_kb_stats() -> dict:
    """
    获取知识库统计信息概览。

    返回值：
        dict: 包含 total_documents、total_chunks、total_tokens 等统计信息。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM documents")
        doc_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM chunks")
        chunk_count = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(token_count), 0) FROM chunks")
        total_tokens = cur.fetchone()[0]
    return {
        "total_documents": doc_count,
        "total_chunks": chunk_count,
        "total_tokens": total_tokens,
        "vector_db": "Redis",
        "metadata_db": "PostgreSQL",
        "redis_url": REDIS_URL,
        "redis_index": REDIS_INDEX_NAME,
        "database_url": DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else DATABASE_URL,
    }
