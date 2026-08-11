"""通用组件模块 —— LLM 实例、向量化模型及工具函数。

本模块是 Agent 系统的核心基础设施层，提供：
  1. 大语言模型（LLM）的单例实例，基于 DeepSeek API
  2. 向量化模型（Embedding Model）的惰性加载单例，默认 m3e-base
  3. LangChain Embeddings 接口封装，供 RedisVectorStore 等 LangChain 组件复用
  4. 文本批量向量化和查询向量化的工具函数

设计理念：
  - 模块加载时通过 dotenv 读取环境变量，确保 API 密钥等配置可用
  - LLM 实例为模块级单例，所有子图共享同一模型连接，避免重复初始化
  - 向量化模型采用惰性加载（lazy loading），仅在首次调用 embed 时
    加载 SentenceTransformer，减少启动时的内存占用和加载时间
  - 温度（temperature）设为 0.0，确保 Agent 的工具调用决策具有
    确定性和可复现性，适合自动化任务执行场景
  - 嵌入模型通过 LangChain Embeddings 接口暴露，方便与
    RedisVectorStore / ChromaDB 等向量数据库无缝集成

环境变量：
  EMBEDDING_MODEL: 嵌入模型名称，默认 m3e-base（moka-ai/m3e-base，768 维，~400MB）
"""

import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from langchain_deepseek import ChatDeepSeek
from langchain_core.language_models import BaseChatModel
from langchain_core.embeddings import Embeddings
from langchain_huggingface import HuggingFaceEmbeddings

# 加载 .env 文件中的环境变量（DEEPSEEK_API_KEY、DEEPSEEK_BASE_URL 等）
# 必须在模块顶层调用，确保后续代码能读取到正确的配置值
load_dotenv()

logger = logging.getLogger(__name__)

# 全局 LLM 实例 —— 基于 DeepSeek Chat API 的大语言模型
# 所有子图（chat、task、rag）均使用此同一实例
# temperature 从集中配置读取（环境变量 ANIPET_LLM_TEMPERATURE 可覆盖，默认 0.3）
from src.agent.config import config as _cfg

model: BaseChatModel = ChatDeepSeek(
    model="deepseek-chat",
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
    temperature=_cfg.llm_temperature,  # 从集中配置读取，默认 0.3
    max_retries=3,  # Windows ProactorEventLoop 下 httpx 偶发连接中断，自动重试
)

# ---------------------------------------------------------------------------
# 向量化模型（Embedding Model）—— 惰性加载单例
# ---------------------------------------------------------------------------
# 默认使用 m3e-base（moka-ai/m3e-base）：
#   - 向量维度：768
#   - 模型大小：~400MB（远小于 BGE-M3 的 2GB）
#   - 支持语言：中文为主
#   - 选择理由：轻量、中文效果好、加载快
# 可通过环境变量 EMBEDDING_MODEL 切换（如 BAAI/bge-m3）
#
# 采用惰性加载模式：首次调用 get_embedding_model() 时初始化，
# 后续调用直接返回已加载的实例。

_embedding_model = None  # type: ignore
"""向量化模型的惰性加载缓存，None 表示尚未初始化。"""


# ---------------------------------------------------------------------------
# 共享：HuggingFace 模型加载工具（SentenceTransformer / CrossEncoder 复用）
# ---------------------------------------------------------------------------

def _is_model_cached(model_name: str) -> bool:
    """检查 HuggingFace 模型是否已下载到本地缓存。

    通过检查 HuggingFace 标准缓存路径下 snapshots 目录是否非空来判断。

    Args:
        model_name: HuggingFace 模型名称，如 "moka-ai/m3e-base"。

    Returns:
        bool: True 表示模型已缓存，可离线加载。
    """
    cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
    model_dir_name = f"models--{model_name.replace('/', '--')}"
    model_cache_path = cache_dir / model_dir_name
    if model_cache_path.exists():
        snapshots = model_cache_path / "snapshots"
        if snapshots.exists() and any(snapshots.iterdir()):
            return True
    return False


def _build_hf_error_message(model_name: str, error: Exception) -> str:
    """构建 HuggingFace 模型加载失败时的统一排查提示。

    Args:
        model_name: 模型名称。
        error: 捕获的异常。

    Returns:
        str: 多行排查建议。
    """
    return (
        f"加载模型失败: {model_name}\n"
        f"错误详情: {error}\n\n"
        f"排查建议:\n"
        f"  1. 确认模型名称正确（HuggingFace 上是否存在）\n"
        f"  2. 国内用户设置镜像: HF_ENDPOINT=https://hf-mirror.com\n"
        f"  3. 手动下载: huggingface-cli download {model_name}\n"
        f"  4. 当前 HF_ENDPOINT={os.getenv('HF_ENDPOINT', '未设置（直连 huggingface.co）')}"
    )


def load_sentence_transformer(model_name: str, model_type: str = "SentenceTransformer"):
    """加载 SentenceTransformer 族模型（含 CrossEncoder），智能离线/在线模式。

    核心逻辑：
    - 模型已缓存 → local_files_only=True，零网络请求，秒级加载
    - 模型未缓存 → 走正常下载流程（依赖 HF_ENDPOINT 镜像）

    此函数被 get_embedding_model() 和 reranker._get_reranker() 共用，
    避免重复实现缓存检测和错误处理。

    Args:
        model_name: HuggingFace 模型名称。
        model_type: "SentenceTransformer" 或 "CrossEncoder"。

    Returns:
        加载好的模型实例。

    Raises:
        RuntimeError: 模型加载失败，附带排查建议。
    """
    from sentence_transformers import SentenceTransformer, CrossEncoder

    model_cls = CrossEncoder if model_type == "CrossEncoder" else SentenceTransformer
    display = f"{model_type}({model_name})"

    cached = _is_model_cached(model_name)

    if cached:
        logger.info(f"模型已缓存，离线加载: {display}")
        try:
            return model_cls(model_name, local_files_only=True)
        except Exception as e:
            raise RuntimeError(_build_hf_error_message(model_name, e)) from e
    else:
        logger.warning(
            f"模型未缓存，即将从 HuggingFace 下载: {display}\n"
            f"  镜像: HF_ENDPOINT={os.getenv('HF_ENDPOINT', '未设置（直连 huggingface.co）')}"
        )
        try:
            return model_cls(model_name)
        except Exception as e:
            raise RuntimeError(_build_hf_error_message(model_name, e)) from e


def get_embedding_model():
    """获取向量化模型的单例实例，懒加载 SentenceTransformer。

    首次调用时加载模型（默认 m3e-base，~400MB），
    后续调用直接返回已加载的实例。

    模型名称通过环境变量 EMBEDDING_MODEL 配置，
    支持任意 SentenceTransformer 兼容模型。

    Returns:
        SentenceTransformer: 向量化模型实例。
    """
    global _embedding_model
    if _embedding_model is None:
        model_name = os.getenv("EMBEDDING_MODEL", "m3e-base")
        logger.info(f"正在加载嵌入模型: {model_name} ...")
        _embedding_model = load_sentence_transformer(model_name, "SentenceTransformer")
        logger.info(f"嵌入模型加载完成: {model_name}")
    return _embedding_model


def embed_texts(texts: list[str]) -> list[list[float]]:
    """对文本列表进行批量稠密向量化。

    将多个文本编码为稠密向量，使用 L2 归一化确保向量模长为 1，
    便于余弦相似度计算。

    Args:
        texts: 待向量化的文本字符串列表。

    Returns:
        list[list[float]]: 向量列表，每个向量维度取决于模型（m3e-base: 768），
        已做 L2 归一化处理。返回顺序与输入顺序一致。
    """
    model = get_embedding_model()
    embeddings = model.encode(
        texts,
        normalize_embeddings=True,   # L2 归一化，便于余弦相似度检索
        show_progress_bar=False,      # 关闭进度条，适配服务端环境
    )
    return embeddings.tolist()


def embed_query(query: str) -> list[float]:
    """对单个查询文本进行向量化。

    这是 embed_texts 的单文本便捷封装。

    Args:
        query: 待向量化的查询字符串。

    Returns:
        list[float]: 归一化稠密向量。
    """
    return embed_texts([query])[0]


# ===========================================================================
# LangChain Embeddings 接口封装 —— 供 RedisVectorStore 等 LangChain 组件使用
# ===========================================================================
# 设计理由：
#   LangChain 的向量存储组件（如 RedisVectorStore、Chroma）都依赖标准的
#   Embeddings 接口。将 SentenceTransformer 封装为此接口后，可在不修改任何
#   LangChain 组件代码的情况下复用我们已有的嵌入模型，避免重复加载模型文件。
#
# 使用方式：
#   from src.agent.common.llm import get_langchain_embeddings
#   embeddings = get_langchain_embeddings()
#   vector_store = RedisVectorStore(embeddings, config=redis_config)


# LangChain Embeddings 单例缓存
_langchain_embeddings: Embeddings | None = None


def get_langchain_embeddings() -> Embeddings:
    """获取 LangChain 兼容的嵌入模型单例（使用 HuggingFaceEmbeddings）。

    首次调用时创建 HuggingFaceEmbeddings 实例（内部触发模型的惰性加载），
    后续调用直接返回缓存的实例。

    HuggingFaceEmbeddings 是 LangChain 官方的 HuggingFace 嵌入封装，
    替代了之前的自定义 LocalEmbeddings 适配器，提供：
      - 标准 LangChain Embeddings 接口（embed_documents / embed_query）
      - 自动 SentenceTransformer 加载和缓存管理
      - 开箱即用的 L2 归一化和批量推理

    Returns:
        Embeddings: LangChain 兼容的嵌入模型实例，可直接传入
        RedisVectorStore、Chroma 等 LangChain 向量存储组件。
    """
    global _langchain_embeddings
    if _langchain_embeddings is None:
        model_name = os.getenv("EMBEDDING_MODEL", "moka-ai/m3e-base")
        logger.info(f"正在加载 LangChain 嵌入模型: {model_name} ...")
        _langchain_embeddings = HuggingFaceEmbeddings(
            model_name=model_name,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        logger.info(f"LangChain 嵌入模型加载完成: {model_name}")
    return _langchain_embeddings
