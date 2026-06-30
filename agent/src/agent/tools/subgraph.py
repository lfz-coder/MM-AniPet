"""子图包装工具 —— 将 LangGraph 编译子图包装为可被 create_agent 调用的工具。

架构定位（LangChain v1.0+ 标准模式）：
  - LangChain: 负责 Agent 层的 create_agent（对话 + 工具编排 + 并发调度）
  - LangGraph:  负责图基础设施层的子图构建（StateGraph + 条件边 + 编译）

本模块将 LangGraph 编译好的子图包装为标准的 BaseTool，
让 create_agent 可以把它们当作普通工具一样并发调用。

包装的子图（5 个）：
  - rag_graph           → query_knowledge_base       （完整 RAG 查询：检索+生成）
  - rag_ingest_graph    → ingest_documents           （文档摄入：解析+分块+存储）
  - orchestrator_graph  → execute_orchestrated_task  （多步骤编排执行）
  - supervisor_graph    → execute_supervised_task    （专家分配执行）
  - reflect_graph       → execute_reflective_task    （反思审查执行）

使用方式：
    from src.agent.tools.subgraph import get_subgraph_tools

    subgraph_tools = get_subgraph_tools()
    # subgraph_tools 可直接传给 create_agent(tools=all_tools + subgraph_tools)
"""

from typing import Optional

from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

# ---------------------------------------------------------------------------
# 工具参数模型
# ---------------------------------------------------------------------------


class QueryKnowledgeBaseInput(BaseModel):
    """query_knowledge_base 的参数模型。"""
    query: str = Field(
        description="要查询的问题，越具体越好（如「销售数据中2025年的趋势」）",
    )


class ExecuteOrchestratedTaskInput(BaseModel):
    """execute_orchestrated_task 的参数模型。"""
    task: str = Field(
        description="要执行的复杂任务描述，会被自动拆解为子任务并依次执行",
    )


class ExecuteSupervisedTaskInput(BaseModel):
    """execute_supervised_task 的参数模型。"""
    task: str = Field(
        description="要执行的任务描述，会自动分配给合适的专家角色执行",
    )


class ExecuteReflectiveTaskInput(BaseModel):
    """execute_reflective_task 的参数模型。"""
    task: str = Field(
        description="要执行的任务描述，执行后会自动审查和修正结果",
    )


class IngestDocumentsInput(BaseModel):
    """ingest_documents 的参数模型。"""
    paths: list[str] = Field(
        description="待摄入的文档路径列表，支持本地文件（PDF/Word/Markdown/TXT/图片）和远程 URL",
    )


# ---------------------------------------------------------------------------
# 子图包装工具
# ---------------------------------------------------------------------------


@tool(args_schema=QueryKnowledgeBaseInput)
async def query_knowledge_base(query: str) -> str:
    """查询本地知识库，使用完整 RAG 流水线生成带引用的回答。

    适用场景：
    - 用户问"文档里说了什么"、"根据之前导入的资料回答XX"
    - 需要对已导入文档进行深度理解和回答
    - 不是简单的关键词检索，而是需要 LLM 理解文档后生成答案

    流水线：查询重写 → HyDE 假设文档 → 混合检索 → 重排序 → 压缩 → 生成回答
    返回带引用来源的完整回答。
    """
    if not query or not query.strip():
        return "请提供要查询的具体问题喵~"

    try:
        from src.agent.graphs.rag_graph import rag_graph

        result = await rag_graph.ainvoke({
            "messages": [HumanMessage(content=query.strip())],
        })

        # 提取最后一条 AI 消息作为回答
        messages = result.get("messages", [])
        if messages:
            last_msg = messages[-1]
            content = last_msg.content if hasattr(last_msg, "content") else str(last_msg)
            return content if content else "知识库没有找到相关内容喵~"

        return "知识库查询完成，但没有生成回答喵~"

    except Exception as e:
        return f"[知识库查询失败] {str(e)}"


@tool(args_schema=ExecuteOrchestratedTaskInput)
async def execute_orchestrated_task(task: str) -> str:
    """执行复杂的多步骤任务 —— 自动规划、拆解子任务、依次执行、汇总结果。

    适用场景：
    - 需要多步骤协调的复杂操作（如"搭建开发环境"、"清理系统垃圾并生成报告"）
    - 任务之间有依赖关系，需要按顺序执行
    - 涉及多个文件/目录的结构化操作

    工作流程：规划拆解 → 子任务执行 → 结果综合汇总
    最多拆解 5 个子任务。
    """
    if not task or not task.strip():
        return "请提供要执行的任务描述喵~"

    try:
        from src.agent.modes.orchestrator import orchestrator_graph

        result = await orchestrator_graph.ainvoke({
            "messages": [HumanMessage(content=task.strip())],
            "task": task.strip(),
        })

        final_answer = result.get("final_answer", "")
        if final_answer:
            return final_answer

        # 兜底：从消息中提取
        messages = result.get("messages", [])
        if messages:
            last_msg = messages[-1]
            return last_msg.content if hasattr(last_msg, "content") else str(last_msg)

        return "编排任务执行完成喵~"

    except Exception as e:
        return f"[编排任务执行失败] {str(e)}"


@tool(args_schema=ExecuteSupervisedTaskInput)
async def execute_supervised_task(task: str) -> str:
    """执行跨领域复合任务 —— 自动分析并分配给合适的专家角色执行。

    适用场景：
    - 跨领域任务（既要写代码又要分析数据）
    - 需要不同视角的复杂决策
    - 涉及多种技术栈的综合项目

    可用的专家角色：coder(编程)、analyst(分析)、tester(测试)、ops(运维)
    主管会自动选择 1-2 个最合适的专家。
    """
    if not task or not task.strip():
        return "请提供要执行的任务描述喵~"

    try:
        from src.agent.modes.supervisor import supervisor_graph

        result = await supervisor_graph.ainvoke({
            "messages": [HumanMessage(content=task.strip())],
            "task": task.strip(),
        })

        final_answer = result.get("final_answer", "")
        if final_answer:
            return final_answer

        messages = result.get("messages", [])
        if messages:
            last_msg = messages[-1]
            return last_msg.content if hasattr(last_msg, "content") else str(last_msg)

        return "主管分配任务执行完成喵~"

    except Exception as e:
        return f"[主管任务执行失败] {str(e)}"


@tool(args_schema=ExecuteReflectiveTaskInput)
async def execute_reflective_task(task: str) -> str:
    """执行需要质量审查的任务 —— 执行后自动反思和修正，确保输出质量。

    适用场景：
    - 代码编写和修复（需要审查代码质量）
    - 文档撰写（需要检查内容完整性）
    - 配置生成（需要验证安全性）
    - 任何对输出质量有较高要求的任务

    工作流程：执行 → 自我审查（正确性/安全性/完整性/风格）→ 修正
    最多反思 2 次。
    """
    if not task or not task.strip():
        return "请提供要执行的任务描述喵~"

    try:
        from src.agent.modes.reflect import reflect_graph

        result = await reflect_graph.ainvoke({
            "messages": [HumanMessage(content=task.strip())],
            "task": task.strip(),
        })

        final_answer = result.get("final_answer", "")
        if final_answer:
            return final_answer

        messages = result.get("messages", [])
        if messages:
            last_msg = messages[-1]
            return last_msg.content if hasattr(last_msg, "content") else str(last_msg)

        return "反思审查任务执行完成喵~"

    except Exception as e:
        return f"[反思任务执行失败] {str(e)}"


@tool(args_schema=IngestDocumentsInput)
async def ingest_documents(paths: list[str]) -> str:
    """将文档摄入本地知识库，支持 PDF/Word/Markdown/TXT/图片/URL。

    适用场景：
    - 用户说"帮我把这个 PDF 导入知识库"
    - 需要先将文档存入知识库，后续才能用 query_knowledge_base 查询
    - 批量导入多个文件

    流水线（8 阶段）：解析 → 预处理去噪 → 语义分块 → 语义重叠 → 元数据增强 → 后置校验 → 向量嵌入 → Redis + PostgreSQL 双写存储
    返回摄入统计信息（文件数、块数、token 数等）。
    """
    if not paths:
        return "请提供要摄入的文档路径喵~"

    try:
        from src.agent.graphs.rag_ingest_graph import rag_ingest_graph

        result = await rag_ingest_graph.ainvoke({
            "source_paths": list(paths),
        })

        stats = result.get("stats", {})
        error = result.get("error", "")
        if error and not stats.get("total_chunks"):
            return f"[文档摄入失败] {error}"

        chunks = stats.get("total_chunks", 0)
        tokens = stats.get("total_tokens", 0)
        files = stats.get("file_count", len(paths))
        title = stats.get("title", "")
        errors = stats.get("errors", [])
        title_info = f"，标题: {title}" if title else ""

        msg = f"✅ 已摄入 {files} 个文档{title_info}，共 {chunks} 个语义块，约 {tokens} tokens"
        if errors:
            msg += f"\n⚠️ 部分失败: {'; '.join(errors)}"
        return msg + "喵~"

    except Exception as e:
        return f"[文档摄入失败] {str(e)}"


# ---------------------------------------------------------------------------
# 工具集合
# ---------------------------------------------------------------------------


def get_subgraph_tools() -> list:
    """返回所有子图包装工具，可传给 create_agent。

    Returns:
        list[BaseTool]: 子图包装工具列表，包含：
            - query_knowledge_base（RAG 查询）
            - ingest_documents（文档摄入）
            - execute_orchestrated_task（编排执行）
            - execute_supervised_task（主管分配）
            - execute_reflective_task（反思审查）
    """
    return [
        query_knowledge_base,
        ingest_documents,
        execute_orchestrated_task,
        execute_supervised_task,
        execute_reflective_task,
    ]
