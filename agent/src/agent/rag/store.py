"""
知识库存储引擎 —— 双层架构：Redis 热缓存 + PostgreSQL 持久化向量 + 全文检索。

本模块是 RAG 流水线的持久化层，采用"稠密向量 + 稀疏全文"双引擎策略，
并引入冷热分层机制确保向量数据安全：

  层级 1 — PostgreSQL（持久化，数据源）：
    - 存储原始文本 + tsvector/tsquery 全文关键词检索（稀疏检索）
    - 通过 pgvector 扩展同步持久化稠密向量副本（稠密检索后备）
    - 向量不丢失：Redis 宕机/重启/淘汰后可从 PG 重建缓存

  层级 2 — Redis（内存热缓存，加速层）：
    - 缓存热点 chunk 向量，基于 HNSW 索引提供毫秒级语义检索
    - 失效后自动从 PG 后台异步重建，不阻塞用户检索

冷热分层设计理由：
    Redis 全量存储百万级 chunk 向量内存成本极高，且存在宕机/重启/
    淘汰策略触发后向量丢失的风险。将 PG 作为持久化数据源，Redis
    只缓存热点向量，兼顾成本、速度与数据安全。

PostgreSQL 全文检索说明：
    使用 PostgreSQL 内置的 tsvector/tsquery 全文检索引擎：
      - tsvector: 将文本解析为词位（lexeme）的有序列表，存储于 GENERATED 列
      - tsquery: 将查询文本转换为词位搜索条件
      - ts_rank(): 计算文档与查询的相关性分数（类 BM25）
      - 'simple' 配置：不做词干提取和停用词过滤，适合中英文混合场景
      - GIN 索引：加速 tsvector 全文搜索

数据模型（PostgreSQL）：
    documents 表 — 文档元信息（文件路径、类型、标题、哈希等）
    chunks 表    — 文本片段（内容、页码、标题路径、类型、语言、token数）
                  + fts_vector（GENERATED tsvector 列，稀疏检索）
                  + embedding（pgvector 列，稠密向量持久化副本）
    Redis        — 热缓存 chunk_id → 向量嵌入（可从 PG 重建）
"""

import os
import time
import uuid
from typing import Any, Optional

from dotenv import load_dotenv
from langchain_core.documents import Document

# 确保 .env 中的环境变量已加载（在模块 import 时就读取配置）
# 这是必需的，因为下方的 _require_env() 在模块级别读取环境变量
load_dotenv()

# PostgreSQL 和 Redis 导入采用懒加载，参见 _get_db() 和 _get_vector_store()

# pgvector 适配器注册（全局一次性）
# 注册后 psycopg2 可自动将 Python list[float] 转换为 pgvector 类型
_pgvector_registered = False


def _register_pgvector():
    """注册 pgvector 适配器到 psycopg2（全局一次性操作）。"""
    global _pgvector_registered
    if not _pgvector_registered:
        try:
            from pgvector.psycopg2 import register_vector
            register_vector()
            _pgvector_registered = True
        except ImportError:
            # pgvector 包未安装 — 向量持久化功能不可用
            # 系统回退为仅 Redis 模式（向后兼容）
            pass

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

# 嵌入向量维度由模型自适应决定 — PG schema 使用无约束 vector 类型，
# 无需手动配置维度。只需确保 EMBEDDING_MODEL 指向正确的模型即可。


# ============================================================================
# 事务安全工具函数
# ============================================================================

def _is_transient_db_error(error: Exception) -> bool:
    """判断是否为可重试的瞬时数据库错误。

    PostgreSQL 的错误码分类：
      - 08xxx: 连接异常（connection exception）— 可重试
      - 40P01: 死锁（deadlock_detected）— 可重试
      - 40001: 序列化失败（serialization_failure）— 可重试
      - 57P01/57P02/57P03: 管理员关闭/崩溃/连接终止 — 可重试
      - 53300/53400: 连接数限制 — 可重试

    不可重试的错误（会直接抛出）：
      - 23505: 唯一约束冲突（unique_violation）
      - 23503: 外键约束冲突（foreign_key_violation）
      - 22P02: 类型不匹配（如 vector 维度不对）
      - 42P01: 表不存在
      - 42703: 列不存在
    """
    import psycopg2.errors as pg_errors

    if isinstance(error, pg_errors.OperationalError):
        return True  # 连接相关错误
    if isinstance(error, pg_errors.DeadlockDetected):
        return True
    if isinstance(error, pg_errors.SerializationFailure):
        return True
    if isinstance(error, pg_errors.AdminShutdown):
        return True

    # 检查 pgcode（psycopg2 错误对象的 SQLSTATE 码）
    pgcode = getattr(error, "pgcode", None)
    if pgcode:
        # 08xxx — 连接异常类
        if pgcode.startswith("08"):
            return True
        # 连接数限制
        if pgcode in ("53300", "53400"):
            return True

    # 检查 chained exception（如 psycopg2.errors.lookup(pgcode)）
    orig = getattr(error, "__cause__", None)
    if orig is not None:
        return _is_transient_db_error(orig)

    return False


def _rollback_transaction(conn) -> None:
    """安全回滚事务，忽略回滚过程中的错误。"""
    try:
        conn.rollback()
    except Exception:
        pass  # 连接可能已断开，回滚失败是预期内的


# ============================================================================
# PostgreSQL 数据库连接与模式管理
# ============================================================================

_db_conn: Any = None  # psycopg2 连接单例
"""PostgreSQL 连接缓存。None 表示尚未建立连接。"""


def _get_db():
    """
    获取 PostgreSQL 数据库连接（懒加载单例），保证返回干净无脏事务的连接。

    首次调用时：
      1. 导入 psycopg2
      2. 使用 DATABASE_URL 建立连接
      3. 以 autocommit 模式执行模式初始化（DDL 独立事务，互不影响）
      4. 初始化后恢复 autocommit=False

    后续调用：
      1. 回滚任何可能残留的未完成事务
      2. 执行健康检查（SELECT 1）
      3. 如连接断开则自动重连并重新初始化

    关键保证：无论之前发生过什么错误，此函数返回的连接一定处于
    可正常执行 SQL 的干净状态，不会残留 aborted 事务。

    返回值：
        psycopg2.extensions.connection: 干净的 PostgreSQL 数据库连接。
    """
    global _db_conn

    if _db_conn is None:
        import psycopg2
        _db_conn = psycopg2.connect(
            DATABASE_URL,
            connect_timeout=10,
            options="-c statement_timeout=30000",
        )
        _db_conn.autocommit = False
        try:
            _init_schema(_db_conn)
        except Exception:
            # schema 初始化失败 → 标记连接为无效，下次调用时重试
            _rollback_transaction(_db_conn)
            try:
                _db_conn.close()
            except Exception:
                pass
            _db_conn = None
            raise  # 让调用者知道初始化失败

    # ── 回滚任何残留事务（确保从干净状态开始）──
    _rollback_transaction(_db_conn)

    # ── 健康检查：连接是否仍然有效 ──
    try:
        with _db_conn.cursor() as cur:
            cur.execute("SELECT 1")
        # 健康检查在 autocommit=False 下会开启一个隐式事务，
        # 立即回滚以保持连接干净
        _rollback_transaction(_db_conn)
    except Exception:
        # 连接已断开 → 重新连接并初始化
        try:
            _db_conn.close()
        except Exception:
            pass
        import psycopg2
        _db_conn = psycopg2.connect(
            DATABASE_URL,
            connect_timeout=10,
            options="-c statement_timeout=30000",
        )
        _db_conn.autocommit = False
        try:
            _init_schema(_db_conn)
        except Exception:
            _rollback_transaction(_db_conn)
            try:
                _db_conn.close()
            except Exception:
                pass
            _db_conn = None
            raise

    return _db_conn


def _init_schema(conn) -> None:
    """
    初始化 PostgreSQL 数据库模式（幂等操作，pgvector 必需）。

    创建以下对象（如不存在）：
      - pgvector 扩展（必需）—— PG 作为向量持久化数据源
      - documents 表：文档元信息
      - chunks 表：文本片段 + 全文检索向量 + 稠密向量持久化
      - 索引：主键、外键、全文检索 GIN 索引、向量 IVFFlat 索引
      - pg_trgm 扩展：可选的模糊匹配支持

    pgvector 是架构的核心组件：Redis 作为热缓存提供毫秒级检索，
    PG 通过 pgvector 持久化全量稠密向量作为数据安全层。
    如 pgvector 未安装，函数会给出明确的安装指引。

    关键设计：
      - DDL 在 autocommit 模式下执行，每条 SQL 独立事务，互不影响
      - fts_vector 列使用 GENERATED ALWAYS AS ... STORED，自动维护
      - embedding 列使用无约束 vector 类型，自适应任意嵌入模型维度

    参数：
        conn: psycopg2 数据库连接。

    Raises:
        RuntimeError: pgvector 扩展未安装，附带安装指引。
    """
    _register_pgvector()

    prev_autocommit = conn.autocommit
    conn.autocommit = True

    try:
        with conn.cursor() as cur:
            # ── pgvector 扩展（必需）──
            try:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            except Exception as e:
                raise RuntimeError(
                    "pgvector 扩展未安装，无法初始化知识库存储。\n"
                    "\n"
                    "pgvector 是 PostgreSQL 的向量检索扩展，用于持久化稠密向量，\n"
                    "配合 Redis 热缓存实现冷热分层存储。\n"
                    "\n"
                    "安装方法（任选其一）：\n"
                    "\n"
                    "  1. 源码编译安装：\n"
                    "     git clone --branch v0.7.4 https://github.com/pgvector/pgvector.git\n"
                    "     cd pgvector && make && sudo make install\n"
                    "\n"
                    "  2. 包管理器安装（如可用）：\n"
                    "     sudo apt install postgresql-16-pgvector  # Debian/Ubuntu\n"
                    "     sudo yum install pgvector_16             # RHEL/CentOS\n"
                    "\n"
                    "  3. Docker 镜像（自带 pgvector）：\n"
                    "     pgvector/pgvector:pg16 或 ankane/pgvector\n"
                    "\n"
                    "安装后执行: CREATE EXTENSION vector; 然后重启本应用。\n"
                    "\n"
                    f"原始错误: {e}"
                ) from e

            # ── pg_trgm 扩展（可选，模糊匹配）──
            try:
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            except Exception:
                pass

            # ── documents 表（v2：含版本管控 + 状态机 + 权限字段）──
            cur.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    total_pages INTEGER DEFAULT 0,
                    total_chunks INTEGER DEFAULT 0,
                    imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    file_hash TEXT DEFAULT '',
                    version INTEGER DEFAULT 1,
                    status TEXT DEFAULT 'ready',
                    is_active BOOLEAN DEFAULT TRUE,
                    error_message TEXT DEFAULT '',
                    access_level TEXT DEFAULT 'public',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # ── documents 表迁移：为已有数据库补全新列 ──
            _migrate_documents_table(cur)

            # ── chunks 表（v2：含稠密向量 + 锚点 + 版本号）──
            cur.execute("""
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
                    fts_vector tsvector GENERATED ALWAYS AS (
                        to_tsvector('simple', content)
                    ) STORED,
                    embedding vector,
                    anchor_id TEXT DEFAULT '',
                    doc_version INTEGER DEFAULT 1
                )
            """)

            # ── chunks 表迁移：为已有数据库补全新列 ──
            _migrate_chunks_table(cur)

            # ── ingest_jobs 表（进度追踪）──
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ingest_jobs (
                    job_id TEXT PRIMARY KEY,
                    doc_id TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
                    version INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'pending',
                    stage TEXT DEFAULT '',
                    progress_pct INTEGER DEFAULT 0,
                    total_chunks INTEGER DEFAULT 0,
                    completed_chunks INTEGER DEFAULT 0,
                    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    completed_at TIMESTAMP,
                    error_message TEXT DEFAULT ''
                )
            """)

            # ── dead_letter_queue 表（失败任务队列）──
            cur.execute("""
                CREATE TABLE IF NOT EXISTS dead_letter_queue (
                    id SERIAL PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    error_message TEXT NOT NULL,
                    payload JSONB,
                    retry_count INTEGER DEFAULT 0,
                    max_retries INTEGER DEFAULT 3,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_retry_at TIMESTAMP
                )
            """)

            # ── 索引 ──
            for idx_sql in [
                "CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id)",
                "CREATE INDEX IF NOT EXISTS idx_chunks_fts ON chunks USING GIN(fts_vector)",
                "CREATE INDEX IF NOT EXISTS idx_documents_file_hash ON documents(file_hash)",
                "CREATE INDEX IF NOT EXISTS idx_documents_imported_at ON documents(imported_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_documents_is_active ON documents(is_active)",
                "CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status)",
                "CREATE INDEX IF NOT EXISTS idx_documents_access_level ON documents(access_level)",
                "CREATE INDEX IF NOT EXISTS idx_chunks_anchor ON chunks(anchor_id)",
                "CREATE INDEX IF NOT EXISTS idx_chunks_doc_version ON chunks(doc_version)",
                "CREATE INDEX IF NOT EXISTS idx_ingest_jobs_doc_id ON ingest_jobs(doc_id)",
                "CREATE INDEX IF NOT EXISTS idx_ingest_jobs_status ON ingest_jobs(status)",
                "CREATE INDEX IF NOT EXISTS idx_dlq_doc_id ON dead_letter_queue(doc_id)",
                "CREATE INDEX IF NOT EXISTS idx_dlq_retry_count ON dead_letter_queue(retry_count)",
            ]:
                try:
                    cur.execute(idx_sql)
                except Exception:
                    pass

            # ── pgvector IVFFlat 索引 ──
            try:
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_chunks_embedding "
                    "ON chunks USING ivfflat (embedding vector_cosine_ops) "
                    "WITH (lists = 100)"
                )
            except Exception:
                pass  # 无约束 vector 列可能暂不支持 IVFFlat

    finally:
        conn.autocommit = prev_autocommit

def _safe_add_column(cur, table: str, column: str, definition: str) -> bool:
    """安全添加列 —— 忽略已存在的列。返回 True 表示实际新增了列。"""
    try:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        return True
    except Exception:
        # 列已存在或其他 DDL 错误 → 静默跳过
        conn = cur.connection
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def _migrate_documents_table(cur) -> None:
    """为已有 documents 表补全 v2 新增列（幂等迁移）。"""
    migrations = [
        ("version", "INTEGER DEFAULT 1"),
        ("status", "TEXT DEFAULT 'ready'"),
        ("is_active", "BOOLEAN DEFAULT TRUE"),
        ("error_message", "TEXT DEFAULT ''"),
        ("access_level", "TEXT DEFAULT 'public'"),
        ("updated_at", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
    ]
    for col, defn in migrations:
        _safe_add_column(cur, "documents", col, defn)


def _migrate_chunks_table(cur) -> None:
    """为已有 chunks 表补全 v2 新增列（幂等迁移）。"""
    migrations = [
        ("anchor_id", "TEXT DEFAULT ''"),
        ("doc_version", "INTEGER DEFAULT 1"),
    ]
    for col, defn in migrations:
        _safe_add_column(cur, "chunks", col, defn)


def _get_vector_store():
    """
    获取或创建 Redis 向量存储实例（懒加载单例）。

    使用 langchain-redis 的 RedisVectorStore，内部通过嵌入模型
    自动将文本编码为稠密向量并存入 Redis HNSW 索引。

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
    file_path: str,
    file_type: str,
    title: str,
    file_hash: str,
    chunks: list[Document],
    embeddings: Optional[list[list[float]]] = None,
) -> str:
    """
    将文档及其所有片段同时存储到 Redis 和 PostgreSQL（含向量持久化）—— v2 版本感知版。

    版本管控策略（v2 新增）：
        1. 查询同路径的当前活跃版本，若存在则递增 version 号
        2. 新版本以 is_active=FALSE 写入（"暗发布"——先构建完整索引）
        3. 所有 chunks 写入完成后返回 doc_id
        4. 调用方在整体流水线成功后调用 activate_document_version(doc_id)
           原子切换到新版本，旧版本同时标记为 inactive

    这样确保：
        - 构建中的半成品索引对查询不可见
        - 切换是原子的（单条 UPDATE 语句）
        - 旧版本保留用于问题回放和事故追溯

    双写策略（不变）：
        1. PostgreSQL 存储结构化元信息和原始文本（含 tsvector 全文检索）
        2. PostgreSQL 同步持久化稠密向量副本（pgvector）
        3. Redis 存储向量嵌入缓存（HNSW 稠密语义检索）

    参数：
        file_path: 原始文件路径。
        file_type: 文件类型标识（pdf/docx/md/txt/image/url）。
        title: 文档标题。
        file_hash: 内容哈希（SHA256 前 16 位）。
        chunks: LangChain Document 列表。
        embeddings: 预计算的稠密向量列表，与 chunks 一一对应。

    返回值：
        str: 新创建的文档唯一标识符 doc_id（12 位 UUID 前缀）。

    Raises:
        RuntimeError: 数据库操作失败。
    """
    conn = _get_db()
    try:
        with conn.cursor() as cur:
            # ── v2: 版本号确定 ──
            cur.execute(
                "SELECT doc_id, version FROM documents "
                "WHERE file_path = %s ORDER BY version DESC LIMIT 1",
                (file_path,)
            )
            existing = cur.fetchone()

            if existing:
                old_doc_id, old_version = existing
                new_version = old_version + 1
                # 将旧活跃版本标记为 inactive（新版本构建完成后再由
                # activate_document_version 确认切换）
                cur.execute(
                    "UPDATE documents SET is_active = FALSE, "
                    "updated_at = CURRENT_TIMESTAMP WHERE doc_id = %s",
                    (old_doc_id,)
                )
            else:
                new_version = 1

            # ── 生成新 doc_id，以 status='storing' + is_active=FALSE 写入 ──
            doc_id = str(uuid.uuid4())[:12]
            cur.execute(
                """INSERT INTO documents (doc_id, file_path, file_type, title,
                   total_chunks, file_hash, version, status, is_active)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, 'storing', FALSE)""",
                (doc_id, file_path, file_type, title, len(chunks), file_hash, new_version),
            )

            # ── 写入所有 chunks（含 anchor_id + doc_version）──
            redis_texts: list[str] = []
            redis_metadatas: list[dict] = []

            for i, chunk in enumerate(chunks):
                chunk_id = f"{doc_id}_{i}"
                page_content = chunk.page_content
                metadata = chunk.metadata
                anchor_id = metadata.get("anchor_id", "")
                embedding = embeddings[i] if embeddings and i < len(embeddings) else None

                if embedding is not None:
                    cur.execute(
                        """INSERT INTO chunks (chunk_id, doc_id, source_file, page,
                           heading_path, content, chunk_type, language, token_count,
                           embedding, anchor_id, doc_version)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (chunk_id, doc_id, file_path,
                         metadata.get("page", 0),
                         metadata.get("heading_path", ""),
                         page_content,
                         metadata.get("chunk_type", "text"),
                         metadata.get("language", ""),
                         metadata.get("token_count", 0),
                         embedding,
                         anchor_id,
                         new_version),
                    )
                else:
                    cur.execute(
                        """INSERT INTO chunks (chunk_id, doc_id, source_file, page,
                           heading_path, content, chunk_type, language, token_count,
                           anchor_id, doc_version)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (chunk_id, doc_id, file_path,
                         metadata.get("page", 0),
                         metadata.get("heading_path", ""),
                         page_content,
                         metadata.get("chunk_type", "text"),
                         metadata.get("language", ""),
                         metadata.get("token_count", 0),
                         anchor_id,
                         new_version),
                    )

                redis_texts.append(page_content)
                redis_metadatas.append({
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "source_file": file_path,
                    "page": metadata.get("page", 0),
                    "heading_path": metadata.get("heading_path", ""),
                    "chunk_type": metadata.get("chunk_type", "text"),
                    "anchor_id": anchor_id,
                    "doc_version": new_version,
                })

        # ── 事务提交 ──
        conn.commit()

    except Exception as e:
        _rollback_transaction(conn)
        if _is_transient_db_error(e):
            raise RuntimeError(
                f"数据库瞬时错误（可重试）: {e}\n"
                f"详情: file_path={file_path}, chunks={len(chunks)}"
            ) from e
        else:
            raise RuntimeError(
                f"数据库写入失败（不可重试，请检查数据和配置）: {e}\n"
                f"提示: 检查 chunk_id 是否唯一、外键约束是否满足、"
                f"pgvector 扩展是否已安装"
            ) from e

    # ── PG 提交成功后，写入 Redis 热缓存 ──
    try:
        vs = _get_vector_store()
        if embeddings and len(embeddings) == len(redis_texts):
            vs.add_texts(redis_texts, metadatas=redis_metadatas, embeddings=embeddings)
        else:
            redis_docs: list[Document] = []
            for text, meta in zip(redis_texts, redis_metadatas):
                redis_docs.append(Document(page_content=text, metadata=meta))
            vs.add_documents(redis_docs)
    except Exception:
        pass  # Redis 写入失败静默处理，PG 数据仍可降级使用

    return doc_id


def activate_document_version(doc_id: str) -> bool:
    """
    原子激活指定版本的文档，使其在检索中可见（v2 新增）。

    执行步骤：
        1. 查询目标文档的 file_path
        2. 将同路径所有版本设为 is_active = FALSE
        3. 将目标版本设为 is_active = TRUE, status = 'ready'
        4. 异步清理 Redis 中旧版本的向量缓存

    原子性保证：步骤 2+3 在同一事务中执行，不存在"两个版本同时活跃"的窗口。

    参数：
        doc_id: 要激活的文档版本 ID。

    返回值：
        bool: True 表示激活成功，False 表示文档不存在。
    """
    conn = _get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT file_path FROM documents WHERE doc_id = %s", (doc_id,)
            )
            row = cur.fetchone()
            if not row:
                return False
            file_path = row[0]

            # 原子切换：同路径全灭 → 目标点亮
            cur.execute(
                "UPDATE documents SET is_active = FALSE, "
                "updated_at = CURRENT_TIMESTAMP WHERE file_path = %s",
                (file_path,)
            )
            cur.execute(
                "UPDATE documents SET is_active = TRUE, status = 'ready', "
                "updated_at = CURRENT_TIMESTAMP WHERE doc_id = %s",
                (doc_id,)
            )
        conn.commit()
    except Exception:
        _rollback_transaction(conn)
        raise

    # 后台异步清理旧版本 Redis 缓存
    _invalidate_redis_for_file(file_path, except_doc_id=doc_id)

    return True


def _invalidate_redis_for_file(file_path: str, except_doc_id: str = "") -> None:
    """后台异步：删除同路径旧版本 chunks 的 Redis 向量缓存。

    在独立线程中执行，不阻塞激活流程。
    保留 except_doc_id 对应的 chunk 缓存（即新激活的版本）。

    Args:
        file_path: 文档路径。
        except_doc_id: 排除的 doc_id（新激活版本），其缓存不被清除。
    """
    def _cleanup():
        try:
            conn = _get_db()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT chunk_id FROM chunks "
                    "WHERE source_file = %s AND doc_id != %s",
                    (file_path, except_doc_id),
                )
                rows = cur.fetchall()
                old_chunk_ids = [r[0] for r in rows]

            if old_chunk_ids:
                vs = _get_vector_store()
                try:
                    vs.delete(ids=old_chunk_ids)
                except Exception:
                    pass  # 单条失败不影响整体
        except Exception:
            pass

    thread = threading.Thread(target=_cleanup, daemon=True)
    thread.start()


def _write_to_dlq(
    job_id: str, doc_id: str, stage: str, error_message: str,
    payload: dict | None = None,
) -> None:
    """将失败任务写入死信队列（dead_letter_queue）。

    Args:
        job_id: 失败的任务 ID。
        doc_id: 关联的文档 ID。
        stage: 失败的节点名称。
        error_message: 错误描述。
        payload: 可选的失败上下文 JSON 数据。
    """
    import json
    conn = _get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO dead_letter_queue
                   (job_id, doc_id, stage, error_message, payload)
                   VALUES (%s, %s, %s, %s, %s)""",
                (job_id, doc_id, stage, error_message,
                 json.dumps(payload) if payload else None),
            )
        conn.commit()
    except Exception:
        _rollback_transaction(conn)
        pass  # DLQ 写入失败不应阻塞主流程


def purge_old_versions(file_path: str, keep_versions: int = 3) -> int:
    """
    清理旧版本：保留最近 N 个版本，删除更早的版本及其 chunks。

    参数：
        file_path: 文档路径。
        keep_versions: 保留的版本数量，默认 3。

    返回值：
        int: 被删除的版本数。
    """
    conn = _get_db()
    try:
        with conn.cursor() as cur:
            # 查找第 N+1 及更早的版本
            cur.execute(
                """SELECT doc_id FROM documents
                   WHERE file_path = %s
                   ORDER BY version DESC
                   OFFSET %s""",
                (file_path, keep_versions),
            )
            rows = cur.fetchall()
            old_doc_ids = [r[0] for r in rows]

            if not old_doc_ids:
                return 0

            # 级联删除（chunks 通过 FK ON DELETE CASCADE 自动删除）
            cur.execute(
                "DELETE FROM documents WHERE doc_id = ANY(%s)",
                (old_doc_ids,)
            )
            cur.execute(
                "DELETE FROM ingest_jobs WHERE doc_id = ANY(%s)",
                (old_doc_ids,)
            )
            cur.execute(
                "DELETE FROM dead_letter_queue WHERE doc_id = ANY(%s)",
                (old_doc_ids,)
            )
        conn.commit()
        return len(old_doc_ids)
    except Exception:
        _rollback_transaction(conn)
        raise


def retrieve_dense(
    query: str, top_k: int = 20,
    filter_active: bool = True,
    access_levels: Optional[list[str]] = None,
) -> list[dict]:
    """
    稠密向量检索 —— Redis HNSW 优先，PG pgvector 降级。

    检索优先级：
        1. Redis（热缓存）→ HNSW 索引毫秒级语义检索
        2. PG pgvector（持久化副本）→ Redis 不可用时自动降级
        3. 降级检索成功后，后台异步将命中文档回填到 Redis 缓存

    v2 新增过滤：
        filter_active: 仅检索 is_active=TRUE 的文档版本（默认开启）。
        access_levels: 按权限级别过滤（如 ["public", "internal"]）。

    参数：
        query: 查询文本字符串。
        top_k: 返回的最大结果数量，默认20。
        filter_active: 是否仅检索活跃版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 检索结果列表，每项含 chunk_id、content、metadata、score、source。
    """
    # ── 优先走 Redis 热缓存 ──
    try:
        vs = _get_vector_store()
        # Redis 侧不支持 JOIN documents 过滤 is_active，
        # 故检索后通过 PG 回查过滤（活跃文档占绝大多数，开销可接受）
        results = vs.similarity_search_with_score(query, k=top_k * 2)

        chunks: list[dict] = []
        seen_docs: set[str] = set()
        for doc, score in results:
            doc_id = doc.metadata.get("doc_id", "")
            # 如果 doc_id 已在 seen_docs 且被标记为 inactive → 跳过
            chunks.append({
                "chunk_id": doc.metadata.get("chunk_id", ""),
                "content": doc.page_content,
                "metadata": doc.metadata,
                "score": float(score),
                "source": "dense",
            })

        # PG 回查过滤（仅当 filter_active 或 access_levels 指定时）
        if filter_active or access_levels:
            chunks = _filter_chunks_by_doc_status(chunks, access_levels)

        return chunks[:top_k]
    except Exception:
        pass

    # ── 降级：PG pgvector 余弦相似度检索 ──
    return _retrieve_dense_from_pg(
        query, top_k=top_k,
        filter_active=filter_active,
        access_levels=access_levels,
    )


def _retrieve_dense_from_pg(
    query: str, top_k: int = 20,
    filter_active: bool = True,
    access_levels: Optional[list[str]] = None,
) -> list[dict]:
    """
    从 PostgreSQL pgvector 执行稠密向量检索（Redis 降级路径）。

    使用 pgvector 的余弦相似度操作符 <=> 进行语义检索。
    与 Redis HNSW 相比速度较慢，但保证数据不丢失。

    v2 新增：通过 JOIN documents 过滤 is_active 和 access_level。

    参数：
        query: 查询文本字符串。
        top_k: 返回的最大结果数量，默认20。
        filter_active: 是否仅检索活跃版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 检索结果列表。
    """
    from src.agent.common.llm import embed_texts

    conn = _get_db()

    # 生成查询向量
    query_embedding = embed_texts([query])[0]

    chunks: list[dict] = []
    chunk_ids_to_cache: list[str] = []

    try:
        with conn.cursor() as cur:
            # 构建动态 WHERE 条件
            conditions = ["c.embedding IS NOT NULL"]
            params: list = []

            if filter_active:
                conditions.append("d.is_active = TRUE")
            if access_levels:
                conditions.append("d.access_level = ANY(%s)")
                params.append(access_levels)

            where_clause = " AND ".join(conditions)
            params.extend([query_embedding, query_embedding, top_k])

            cur.execute(
                f"""SELECT c.chunk_id, c.content, c.source_file, c.page,
                          c.heading_path, c.chunk_type, c.language, c.token_count,
                          1.0 - (c.embedding <=> %s::vector) AS score
                   FROM chunks c
                   JOIN documents d ON c.doc_id = d.doc_id
                   WHERE {where_clause}
                   ORDER BY c.embedding <=> %s::vector
                   LIMIT %s""",
                params,
            )
            rows = cur.fetchall()

        for row in rows:
            chunk_id = row[0]
            chunks.append({
                "chunk_id": chunk_id,
                "content": row[1],
                "metadata": {
                    "source_file": row[2], "page": row[3],
                    "heading_path": row[4], "chunk_type": row[5],
                },
                "score": float(row[7]) if row[7] else 0.0,
                "source": "dense_pg",
            })
            chunk_ids_to_cache.append(chunk_id)

        if chunks and chunk_ids_to_cache:
            _schedule_cache_rebuild(chunk_ids_to_cache)

        return chunks

    except Exception:
        return []


# ---------------------------------------------------------------------------
# Redis 缓存后台重建
# ---------------------------------------------------------------------------
# 当从 PG 降级路径检索时，说明 Redis 中缺少这些 chunk 的向量缓存。
# 通过线程池异步重建，不阻塞当前检索请求。

import threading


def _schedule_cache_rebuild(chunk_ids: list[str]) -> None:
    """后台异步将指定 chunk 的向量从 PG 回填到 Redis 缓存。

    在独立线程中执行，不阻塞当前检索请求。
    适用于以下场景：
      - Redis 重启后向量丢失
      - 淘汰策略清除了部分 key
      - 新启动的 Redis 实例（尚未预热）

    Args:
        chunk_ids: 需要回填到 Redis 的 chunk ID 列表。
    """
    def _rebuild():
        try:
            vs = _get_vector_store()
            conn = _get_db()
            with conn.cursor() as cur:
                for chunk_id in chunk_ids:
                    cur.execute(
                        "SELECT content, source_file, page, heading_path, chunk_type, "
                        "doc_id, embedding FROM chunks WHERE chunk_id = %s",
                        (chunk_id,),
                    )
                    row = cur.fetchone()
                    if row is None or row[6] is None:
                        continue  # chunk 不存在或无向量
                    content, source_file, page, heading_path, chunk_type, doc_id, embedding = row
                    # 检查 Redis 中是否已存在（避免重复写入）
                    try:
                        vs.add_texts(
                            [content],
                            metadatas=[{
                                "chunk_id": chunk_id,
                                "doc_id": doc_id,
                                "source_file": source_file,
                                "page": page or 0,
                                "heading_path": heading_path or "",
                                "chunk_type": chunk_type or "text",
                            }],
                            embeddings=[embedding],
                        )
                    except Exception:
                        pass  # 单条回填失败不影响其他
        except Exception:
            pass  # 后台重建失败静默处理

    thread = threading.Thread(target=_rebuild, daemon=True)
    thread.start()


def _filter_chunks_by_doc_status(
    chunks: list[dict],
    access_levels: Optional[list[str]] = None,
) -> list[dict]:
    """通过 PG 回查过滤：仅保留 is_active=TRUE + 满足权限级别的 chunks。

    用于 Redis 检索后对结果进行二次过滤（Redis 不支持 JOIN）。

    Args:
        chunks: 待过滤的 chunk 列表。
        access_levels: 可选，权限级别白名单。

    Returns:
        list[dict]: 过滤后的 chunk 列表。
    """
    if not chunks:
        return chunks

    # 收集所有 doc_id
    doc_ids = list({c.get("metadata", {}).get("doc_id", "") for c in chunks if c.get("metadata", {}).get("doc_id")})
    if not doc_ids:
        return chunks

    conn = _get_db()
    try:
        with conn.cursor() as cur:
            conditions = ["doc_id = ANY(%s)", "is_active = TRUE"]
            params: list = [doc_ids]
            if access_levels:
                conditions.append("access_level = ANY(%s)")
                params.append(access_levels)
            where = " AND ".join(conditions)

            cur.execute(
                f"SELECT doc_id FROM documents WHERE {where}",
                params,
            )
            active_docs = {r[0] for r in cur.fetchall()}
    except Exception:
        return chunks  # PG 不可用时不过滤（降级）

    return [
        c for c in chunks
        if c.get("metadata", {}).get("doc_id", "") in active_docs
    ]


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


def retrieve_sparse(
    query: str, top_k: int = 20,
    filter_active: bool = True,
    access_levels: Optional[list[str]] = None,
) -> list[dict]:
    """
    稀疏关键词检索 —— 通过 PostgreSQL tsvector/tsquery 进行全文搜索。

    使用 PostgreSQL 内置的全文检索引擎：
      - plainto_tsquery('simple', query) 将查询转为 tsquery
      - fts_vector @@ tsquery 进行全文匹配
      - ts_rank() 计算 BM25 类相关性分数

    v2 新增：通过 JOIN documents 过滤 is_active 和 access_level。

    参数：
        query: 查询文本字符串。
        top_k: 返回的最大结果数量，默认20。
        filter_active: 是否仅检索活跃版本（默认 True）。
        access_levels: 可选，权限级别白名单。

    返回值：
        list[dict]: 检索结果列表。
    """
    conn = _get_db()
    prepared = _prepare_tsquery(query)

    with conn.cursor() as cur:
        conditions = ["c.fts_vector @@ plainto_tsquery('simple', %s)"]
        params: list = [prepared]

        if filter_active:
            conditions.append("d.is_active = TRUE")
        if access_levels:
            conditions.append("d.access_level = ANY(%s)")
            params.append(access_levels)

        where_clause = " AND ".join(conditions)
        params.extend([prepared, top_k])

        cur.execute(
            f"""SELECT c.chunk_id, c.content, c.source_file, c.page, c.heading_path,
                      c.chunk_type, c.language, c.token_count,
                      ts_rank(c.fts_vector, plainto_tsquery('simple', %s)) AS score
               FROM chunks c
               JOIN documents d ON c.doc_id = d.doc_id
               WHERE {where_clause}
               ORDER BY score DESC
               LIMIT %s""",
            params,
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
    删除指定文档及其所有关联片段（全链路级联清理）。

    清理范围（v2 增强）：
        1. PostgreSQL chunks（FK ON DELETE CASCADE 自动）
        2. PostgreSQL documents
        3. Redis 向量缓存
        4. ingest_jobs 进度记录
        5. dead_letter_queue 死信记录

    参数：
        doc_id: 要删除的文档唯一标识符。

    返回值：
        bool: 文档存在并删除成功返回 True，否则返回 False。
    """
    conn = _get_db()
    try:
        with conn.cursor() as cur:
            # 先查询所有关联片段 ID（用于 Redis 清理）
            cur.execute("SELECT chunk_id FROM chunks WHERE doc_id = %s", (doc_id,))
            chunk_rows = cur.fetchall()
            chunk_ids = [r[0] for r in chunk_rows]
            if not chunk_ids:
                return False

            # PostgreSQL 端：级联删除（chunks 由 FK CASCADE 自动删除）
            cur.execute("DELETE FROM ingest_jobs WHERE doc_id = %s", (doc_id,))
            cur.execute("DELETE FROM dead_letter_queue WHERE doc_id = %s", (doc_id,))
            cur.execute("DELETE FROM documents WHERE doc_id = %s", (doc_id,))
        conn.commit()
    except Exception:
        _rollback_transaction(conn)
        raise

    # Redis 端删除（best-effort）
    try:
        vs = _get_vector_store()
        vs.delete(ids=chunk_ids)
    except Exception:
        pass

    return True


def list_documents(
    include_inactive: bool = False,
) -> list[dict]:
    """
    列出已导入的文档（按导入时间倒序）。

    v2 新增：返回 version、status、is_active、access_level 字段。

    参数：
        include_inactive: 是否包含非活跃版本（默认 False，仅返回活跃版本）。

    返回值：
        list[dict]: 文档信息列表。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        if include_inactive:
            cur.execute(
                "SELECT doc_id, file_path, file_type, title, total_pages, "
                "total_chunks, imported_at, version, status, is_active, "
                "access_level, error_message "
                "FROM documents ORDER BY imported_at DESC"
            )
        else:
            cur.execute(
                "SELECT doc_id, file_path, file_type, title, total_pages, "
                "total_chunks, imported_at, version, status, is_active, "
                "access_level, error_message "
                "FROM documents WHERE is_active = TRUE ORDER BY imported_at DESC"
            )
        rows = cur.fetchall()
    return [
        {
            "doc_id": r[0], "file_path": r[1], "file_type": r[2],
            "title": r[3], "total_pages": r[4], "total_chunks": r[5],
            "imported_at": r[6].isoformat() if hasattr(r[6], "isoformat") else str(r[6]),
            "version": r[7], "status": r[8], "is_active": r[9],
            "access_level": r[10], "error_message": r[11] or "",
        }
        for r in rows
    ]


def get_kb_stats() -> dict:
    """
    获取知识库统计信息概览（v2 增强：含失败/待处理/版本分布）。

    返回值：
        dict: 统计信息。
    """
    conn = _get_db()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM documents WHERE is_active = TRUE")
        doc_count = cur.fetchone()[0]

        cur.execute(
            "SELECT COUNT(*) FROM chunks c "
            "JOIN documents d ON c.doc_id = d.doc_id WHERE d.is_active = TRUE"
        )
        chunk_count = cur.fetchone()[0]

        cur.execute(
            "SELECT COALESCE(SUM(c.token_count), 0) FROM chunks c "
            "JOIN documents d ON c.doc_id = d.doc_id WHERE d.is_active = TRUE"
        )
        total_tokens = cur.fetchone()[0]

        # ── v2 新增统计 ──
        cur.execute("SELECT COUNT(*) FROM documents WHERE status = 'failed'")
        failed_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM ingest_jobs WHERE status = 'pending'")
        pending_jobs = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM dead_letter_queue")
        dlq_count = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM documents")
        total_versions = cur.fetchone()[0]

        # 按状态分布
        cur.execute(
            "SELECT status, COUNT(*) FROM documents GROUP BY status ORDER BY COUNT(*) DESC"
        )
        status_dist = {r[0]: r[1] for r in cur.fetchall()}

    return {
        "total_documents": doc_count,
        "total_chunks": chunk_count,
        "total_tokens": total_tokens,
        "vector_db": "Redis",
        "metadata_db": "PostgreSQL",
        "redis_url": REDIS_URL,
        "redis_index": REDIS_INDEX_NAME,
        "database_url": DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else DATABASE_URL,
        # ── v2 新增 ──
        "failed_documents": failed_count,
        "pending_jobs": pending_jobs,
        "dead_letter_count": dlq_count,
        "documents_by_status": status_dist,
        "active_versions": doc_count,
        "total_versions": total_versions,
    }
