"""智能体工具子包 —— 桌面自动化和系统操作的工具集合。

本包提供 AniPet 智能体的全部工具能力，分为六大类：

工具分类：
- files（文件操作）:   read_file, write_file, list_directory, search_files, move_file, delete_file
- shell（命令执行）:   run_shell
- desktop（桌面自动化）: screenshot, keyboard_type, mouse_click
- system（系统操作）:   get_system_info, read_clipboard, write_clipboard, open_application, find_window
- web（网络操作）:      web_search, web_fetch
- rag（知识库检索）:    search_knowledge_base

工具架构（v1.0 —— 基于 @tool 装饰器 + Pydantic）：
- collection.py:  工具收集模块（ALL_TOOLS 列表 + get_all_tools() + 按名查找）
- subgraph.py:     子图包装工具（将 LangGraph 编译子图包装为 BaseTool）
- definitions.py:  工具元数据注册中心（四层架构第 1 层：单一事实来源）
- retriever.py:    BGE-M3 工具语义检索器（四层架构第 2 层）
- registry.py:     统一执行入口 execute_tool()，基于 @tool 的 ainvoke()
- *.py:            各分类工具的具体实现（@tool 装饰 + Pydantic args_schema）
- ✅ Schema 从 Pydantic model 自动生成，消除手动同步维护
- ✅ 运行时参数校验（Pydantic validation）
- ✅ 可直接传给 model.bind_tools()，无需手动转换格式
- ✅ LangChain 生态兼容（LangSmith 追踪、langchain-hub 工具）

安全说明：
- 所有工具调用在执行前都会经过 SafetyGuard（safety.py）的风险校验
- 写操作和 Shell 执行为 confirm 级别，需要用户确认
- 通过统一入口 execute_tool() 调度，确保安全策略覆盖
"""
