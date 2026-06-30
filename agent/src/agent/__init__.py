"""AniPet 智能体 —— 猫耳桌面宠物 AI 助手。

架构（LangChain v1.0+ 标准模式）：
    - LangChain:  Agent 层 → create_agent(对话 + 工具编排 + 并发调度)
    - LangGraph:  图基础设施 → 子图编译（rag、执行模式等）
    - Middleware:  中间件层 → SummaryMiddleware（对话摘要 + Store 持久化）

启动方式：
    langgraph dev

环境变量（参见 .env 文件）：
    DEEPSEEK_API_KEY   — DeepSeek API 密钥
    DEEPSEEK_BASE_URL  — DeepSeek API 基础 URL

架构层次：
    src/agent/
    ├── __init__.py           # 包入口
    ├── safety.py             # 安全沙箱
    ├── graphs/               # 图定义（agent / rag / rag_ingest）
    ├── node/                 # 节点实现（rag_query / rag_ingest / task）
    ├── modes/                # 执行模式子图（chain / orchestrator / supervisor / reflect）
    ├── tools/                # 工具集（原子工具 + 子图包装工具）
    ├── middleware/            # Agent 中间件
    ├── skills/               # 技能系统
    ├── state/                # 状态定义
    ├── common/                # 公共模块（LLM/上下文）
    ├── rag/                  # RAG 基础设施
    └── mcp/                  # MCP 集成
"""

from src.agent.graphs.agent_graph import agent_graph
from src.agent.state import AniPetState

__all__ = ["agent_graph", "AniPetState"]
