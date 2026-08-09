"""LangGraph 运行时上下文模式定义模块。

本模块定义了 LangGraph 图的运行时上下文（Runtime Context）结构。
运行时上下文在图执行期间被注入到每个节点中，携带跨节点的共享配置信息。
与状态（State）不同，上下文不会被节点修改——它是只读的全局配置，
通过 LangGraph 的 context_schema 机制传入。

设计理念：
  将用户身份、宠物个性化配置等"会话级常量"放入 Context 而非 State，
  避免这些不变数据在状态更新中反复传递。State 专注于追踪图中
  动态变化的数据，Context 提供静态的运行时环境参数。
"""

from typing import TypedDict


class ContextSchema(TypedDict):
    """LangGraph 图的运行时上下文模式。

    作为图的 context_schema 使用，每个节点执行时均可通过
    config["configurable"]["context"] 访问其中的字段。
    上下文内容在整个图执行期间保持不变。

    Attributes:
        user_id: 当前会话的唯一用户标识符。用于：
            - 日志记录和调试追踪
            - 多用户["租"户]场景下的数据隔离
            - 用户偏好和历史记录的关联查询
        pet_name: 宠物的显示名称，默认值为 "小麦"。用于：
            - 生成带宠物名称的个性化回复
            - UI 界面的宠物名称显示
            - 系统提示词中宠物身份的设定
    """
    user_id: str
    pet_name: str
