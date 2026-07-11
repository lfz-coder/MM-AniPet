"""Agent 集中配置 —— 所有可调参数的单一来源。

本模块将所有分散在各中间件中的硬编码常量集中到一个地方，
支持通过环境变量覆盖默认值。新增可调参数只需在此文件中添加一个字段。

使用方式：
    from src.agent.config import AgentConfig
    config = AgentConfig()  # 单例，读取环境变量

设计原则：
    - 每个配置项必须有明确的默认值和环境变量名
    - 环境变量全部大写，前缀 ANIPET_
    - 所有字段 frozen，运行时不可变（避免远程修改的隐患）
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name, "")
    return int(val) if val.strip() else default


def _env_float(name: str, default: float) -> float:
    val = os.getenv(name, "")
    return float(val) if val.strip() else default


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name, "").lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class AgentConfig:
    """Agent 全局配置单例。

    所有字段通过 ANIPET_* 环境变量覆盖默认值。
    实例化后不可变（frozen=True），避免运行时被意外修改。
    """

    # =========================================================================
    # 工具检索（ToolRetrievalMiddleware）
    # =========================================================================

    # 每次注入 LLM 的最大工具数量
    max_tools_per_call: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_TOOLS_PER_CALL", 8)
    )

    # 是否启用意图提炼（LLM 提炼后检索更精准，但多一次 LLM 调用）
    enable_intent_refinement: bool = field(
        default_factory=lambda: _env_bool("ANIPET_ENABLE_INTENT_REFINEMENT", True)
    )

    # 语义缓存：是否启用
    enable_semantic_cache: bool = field(
        default_factory=lambda: _env_bool("ANIPET_ENABLE_SEMANTIC_CACHE", True)
    )

    # 语义缓存：相似度阈值（余弦相似度 ≥ 此值视为命中）
    semantic_cache_threshold: float = field(
        default_factory=lambda: _env_float("ANIPET_SEMANTIC_CACHE_THRESHOLD", 0.92)
    )

    # 语义缓存：TTL（秒）
    semantic_cache_ttl: int = field(
        default_factory=lambda: _env_int("ANIPET_SEMANTIC_CACHE_TTL", 300)
    )

    # 语义缓存：每会话最大条目数
    semantic_cache_max_entries: int = field(
        default_factory=lambda: _env_int("ANIPET_SEMANTIC_CACHE_MAX_ENTRIES", 32)
    )

    # =========================================================================
    # 死循环治理（LoopDefenseMiddleware）
    # =========================================================================

    # 最大步数（每次 LLM 推理计 1 步），超限强制终止
    max_steps: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_STEPS", 20)
    )

    # 步数预算预警阈值（提前 N 步提醒）
    budget_warning_steps: int = field(
        default_factory=lambda: _env_int("ANIPET_BUDGET_WARNING_STEPS", 15)
    )

    # 工具调用哈希去重：连续相同次数触发 L1 干预
    hash_dedup_threshold: int = field(
        default_factory=lambda: _env_int("ANIPET_HASH_DEDUP_THRESHOLD", 3)
    )

    # 语义循环检测：相似度阈值（超过此值判定为思维反刍）
    semantic_loop_threshold: float = field(
        default_factory=lambda: _env_float("ANIPET_SEMANTIC_LOOP_THRESHOLD", 0.99)
    )

    # 语义循环检测：分析最近 N 步的思考内容
    semantic_loop_window: int = field(
        default_factory=lambda: _env_int("ANIPET_SEMANTIC_LOOP_WINDOW", 5)
    )

    # 错误螺旋：同一错误类型连续 N 次触发 L3 干预
    max_consecutive_errors: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_CONSECUTIVE_ERRORS", 3)
    )

    # 卡死时的动态温度
    temperature_high: float = field(
        default_factory=lambda: _env_float("ANIPET_TEMPERATURE_HIGH", 0.7)
    )

    # 正常温度
    temperature_normal: float = field(
        default_factory=lambda: _env_float("ANIPET_TEMPERATURE_NORMAL", 0.0)
    )

    # 审批缓存 TTL（秒）
    approval_cache_ttl: int = field(
        default_factory=lambda: _env_int("ANIPET_APPROVAL_CACHE_TTL", 60)
    )

    # =========================================================================
    # Token 预算与追踪（AgentTraceMiddleware）
    # =========================================================================

    # 会话级 Token 预算上限
    max_token_budget: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_TOKEN_BUDGET", 100_000)
    )

    # 消耗至 80% 时发出提醒
    budget_warning_ratio: float = field(
        default_factory=lambda: _env_float("ANIPET_BUDGET_WARNING_RATIO", 0.8)
    )

    # 工具结果在 trace 中的最大截断长度
    result_preview_max_chars: int = field(
        default_factory=lambda: _env_int("ANIPET_RESULT_PREVIEW_MAX_CHARS", 200)
    )

    # state 中 _trace_records 的最大条数
    trace_record_max_count: int = field(
        default_factory=lambda: _env_int("ANIPET_TRACE_RECORD_MAX_COUNT", 50)
    )

    # =========================================================================
    # 对话摘要（SummaryMiddleware）
    # =========================================================================

    # LLM 上下文 Token 预算
    max_context_tokens: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_CONTEXT_TOKENS", 4000)
    )

    # 始终保留原文的最近对话轮数
    min_recent_turns: int = field(
        default_factory=lambda: _env_int("ANIPET_MIN_RECENT_TURNS", 4)
    )

    # =========================================================================
    # 错误自愈（ErrorRecoveryMiddleware）
    # =========================================================================

    # 每个工具调用的最大重试次数
    max_retries: int = field(
        default_factory=lambda: _env_int("ANIPET_MAX_RETRIES", 2)
    )

    # 是否启用状态反思
    enable_reflection: bool = field(
        default_factory=lambda: _env_bool("ANIPET_ENABLE_REFLECTION", True)
    )

    # =========================================================================
    # LLM
    # =========================================================================

    # Agent 推理温度
    llm_temperature: float = field(
        default_factory=lambda: _env_float("ANIPET_LLM_TEMPERATURE", 0.3)
    )

    # 宠物名
    pet_name: str = field(
        default_factory=lambda: _env_str("ANIPET_PET_NAME", "小麦")
    )


# 全局单例
_agent_config: AgentConfig | None = None


def get_config() -> AgentConfig:
    """获取 AgentConfig 单例。

    Returns:
        AgentConfig: 全局配置实例（冻结，不可变）
    """
    global _agent_config
    if _agent_config is None:
        _agent_config = AgentConfig()
    return _agent_config


# 在模块顶层创建单例，供所有模块直接导入
config: AgentConfig = AgentConfig()
"""全局配置单例。导入方式：
    from src.agent.config import config
    max_tools = config.max_tools_per_call
"""
