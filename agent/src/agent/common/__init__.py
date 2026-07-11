"""Agent 通用组件模块。

本模块（common）是 Agent 系统的基础设施层，提供各子图共享的核心组件：

子模块结构：
    - context.py: LangGraph 运行时上下文模式定义（ContextSchema）
    - llm.py: LLM 实例（DeepSeek Chat）、向量化 API（DeepSeek Embedding）及工具函数
    - session.py: 会话标识符提取工具（make_session_key），供各中间件复用

使用方式：
    各子图模块通过以下方式导入所需组件：
        from src.agent.common.llm import model, embed_query, embed_texts
        from src.agent.common.llm import aembed_query, aembed_texts  # 异步版
        from src.agent.common.context import ContextSchema
        from src.agent.common.session import make_session_key
"""
