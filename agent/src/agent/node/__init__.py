"""智能体节点子包 —— LangGraph 流水线的所有节点函数。

本包的节点按所属子图分三个子目录组织：

节点分类：
    rag_query/   RAG 查询流水线节点（图定义在 graphs/rag_graph.py）
        rewrite_query.py  查询改写：消解指代词（"那个文件"→具体文档名），拆复合问题
        hyde.py           HyDE 增强：LLM 生成"假设回答"，桥接短查询与长文档的向量鸿沟
        retrieve.py       混合检索：稠密（语义）+ 稀疏（关键词）双路召回 top-15
        rerank.py         精排：Cross-Encoder 深度评分，15→top-8
        compress.py       压缩：拼接 + 去重 + 标注来源编号，控制 token 预算
        generate_rag.py   生成回答：LLM 基于上下文生成猫娘风格的带引用回答

    rag_ingest/  RAG 文档摄入流水线节点（图定义在 graphs/rag_ingest_graph.py）
        parse_doc.py      文档解析：按文件类型（PDF/Word/Markdown/URL）调用对应解析器
        chunk_doc.py      语义分块：将页面切分为带重叠窗口的语义块
        enrich_chunk.py   元数据丰富：Phase 1 恒等透传（预留后续关键词/摘要/实体标注扩展）
        embed_chunk.py    向量嵌入：批量调用 Embedding 模型生成稠密向量
        store_chunk.py    双写存储：Redis（向量）+ PostgreSQL tsquery（全文）持久化

    task/        共享任务节点（被 modes/ 各执行模式共用）
        finalize.py       收尾节点：产出最终答案，持久化任务记录到 LangGraph Store
                         （被 modes/chain、orchestrator、supervisor、reflect 共用）

使用方式：各图/模式文件按需精确导入，不走 __init__ 统一导出。
"""
