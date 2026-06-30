"""Agent 执行模式子包 —— 提供四种智能体执行模式。

本包包含以下执行模式的子图实现：
- chain:        Chain 模式（线性步骤执行），用于固定流程任务
- reflect:      Reflection 模式（执行→反思→修正循环），用于需要自我审查的任务
- orchestrator: Orchestrator 模式（规划→分配→综合），用于复杂多步骤任务
- supervisor:   Supervisor 模式（主管→专家并行→综合），用于需要多专家协作的任务

这些模式通过 subgraph.py 包装为 BaseTool 后供 agent_graph 调用。
ReAct 模式由 create_agent 内置循环 + 中间件链实现，无需单独子图。
"""
