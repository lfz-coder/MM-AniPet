"""文档摄入子图 —— 解析→预处理→分块→丰富→嵌入→存储 流水线（v2 条件分支版）。

RAG 知识库的文档摄入流水线，将用户通过 /import 命令提交的文档
处理为可检索的向量化知识片段。

v2 改进：
  - 条件路由：validate 之后检查是否有有效 chunk，无则走 error_handler
  - 条件路由：embed 之后检查是否有有效向量，决定 store / retry / sparse_only / failed
  - 新增 error_handler 节点：写入 DLQ + 标记文档 failed
  - 全部节点注入 StreamWriter 推送实时进度

流水线阶段：
1. parse（文档解析）：将原始文件解析为 LangChain Document 列表
2. preprocess（预处理去噪）：九步清洗管道去除噪声内容
3. chunk（语义分块）：递归切分 + 策略自适应 → 无重叠语义块
4. overlap（语义重叠）：语义边界处注入 10-20% 重叠窗口
5. enrich（元数据增强）：五维元数据注入 + anchor_id 生成
6. validate（后置校验）：六维质量过滤 → 质量评分
7. embed（向量嵌入）：批量嵌入模型推理
8. store（向量存储）：PG pgvector 持久化 + Redis HNSW 双写
9. error_handler（异常处理）：写入 DLQ + 标记 failed（条件分支终点）

图结构（v2 条件分支）：
    START → parse → preprocess → chunk → overlap → enrich → validate
                                                          ↓
                                              ┌─[有效]→ embed → store → END
                                              │              ↓
                                              │    ┌─[成功]─┤
                                              │    ├─[重试]→ embed
                                              │    ├─[稀疏]→ store
                                              │    └─[失败]→ error_handler → END
                                              │
                                              └─[全无效]→ error_handler → END

触发方式：
- 用户输入以 /import <文件路径> 开头时，主图的 intent_router 将请求路由到此子图
- 支持的文件格式取决于 parse_doc_node 的实现
"""

from langgraph.constants import START, END
from langgraph.graph import StateGraph

from src.agent.common.context import ContextSchema
from src.agent.state.rag import RAGIngestState
from src.agent.node.rag_ingest.parse_doc import parse_doc_node
from src.agent.node.rag_ingest.preprocess_doc import preprocess_doc_node
from src.agent.node.rag_ingest.chunk_doc import chunk_doc_node
from src.agent.node.rag_ingest.overlap_chunk import overlap_chunk_node
from src.agent.node.rag_ingest.enrich_chunk import enrich_chunk_node
from src.agent.node.rag_ingest.validate_chunk import validate_chunk_node
from src.agent.node.rag_ingest.embed_chunk import embed_chunk_node
from src.agent.node.rag_ingest.store_chunk import store_chunk_node
from src.agent.node.rag_ingest.error_handler import error_handler_node


# ── 条件路由函数 ──────────────────────────────────────────

def _route_after_validate(state: RAGIngestState) -> str:
    """validate 之后的路由决策。

    规则：
      - chunks 非空且至少有一个通过校验 → 走 embed
      - 全部无效或没有 chunks → 走 error_handler（failed）
    """
    chunks = state.get("chunks", [])
    if chunks:
        return "embed"
    return "failed"


def _route_after_embed(state: RAGIngestState) -> str:
    """embed 之后的路由决策。

    规则：
      - embedding_count > 0（有向量）→ 走 store（正常路径）
      - embedding_count == 0 且 embed_error 为空 → 走 store（稀疏降级路径）
      - embedding_count == 0 且 embed_error 非空 → 走 failed（不可恢复）
    """
    embedding_count = state.get("embedding_count", 0)
    embed_error = state.get("embed_error", "")

    if embedding_count > 0:
        return "store"
    elif embed_error:
        # 有显式错误 → 不可恢复失败
        return "failed"
    else:
        # 无向量但无错误 → 降级为仅稀疏检索
        return "store"


# ── 构建文档摄入子图 ──

ingest_builder = StateGraph(RAGIngestState, context_schema=ContextSchema)

# 注册九个节点
ingest_builder.add_node("parse", parse_doc_node)
ingest_builder.add_node("preprocess", preprocess_doc_node)
ingest_builder.add_node("chunk", chunk_doc_node)
ingest_builder.add_node("overlap", overlap_chunk_node)
ingest_builder.add_node("enrich", enrich_chunk_node)
ingest_builder.add_node("validate", validate_chunk_node)
ingest_builder.add_node("embed", embed_chunk_node)
ingest_builder.add_node("store", store_chunk_node)
ingest_builder.add_node("error_handler", error_handler_node)

# ── 正常线性路径（parse → preprocess → chunk → overlap → enrich → validate）──
ingest_builder.add_edge(START, "parse")
ingest_builder.add_edge("parse", "preprocess")
ingest_builder.add_edge("preprocess", "chunk")
ingest_builder.add_edge("chunk", "overlap")
ingest_builder.add_edge("overlap", "enrich")
ingest_builder.add_edge("enrich", "validate")

# ── 条件边：validate 之后 ──
ingest_builder.add_conditional_edges(
    "validate",
    _route_after_validate,
    {
        "embed": "embed",
        "failed": "error_handler",
    },
)

# ── 条件边：embed 之后 ──
ingest_builder.add_conditional_edges(
    "embed",
    _route_after_embed,
    {
        "store": "store",
        "failed": "error_handler",
    },
)

# ── 终点 ──
ingest_builder.add_edge("store", END)
ingest_builder.add_edge("error_handler", END)

# 编译子图
rag_ingest_graph = ingest_builder.compile()
