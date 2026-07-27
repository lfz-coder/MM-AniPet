"""安全审计日志 —— 记录所有安全决策，支持事后追溯和异常检测。

设计理念：
  每次安全决策（允许/阻止/确认/拒绝）都产生一条可追溯的审计记录。
  内存环形缓冲区 + 可选 JSON 文件持久化。

使用方式：
    from src.agent.sandbox.audit import auditor

    auditor.record(
        session_id="user123:thread456",
        tool_name="run_shell",
        decision="blocked",
        reason="检测到危险命令模式: rm -rf /",
        args={"command": "rm -rf /"},
    )
"""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


# =============================================================================
# 数据结构
# =============================================================================


@dataclass
class AuditRecord:
    """单条安全审计记录。

    Attributes:
        timestamp: Unix 时间戳
        session_id: 会话标识符（{user_id}:{thread_id}）
        tool_name: 工具名称
        decision: 决策结果 —— allowed / blocked / confirmed / denied / error
        reason: 决策原因
        path: 涉及的路径（如有）
        url: 涉及的 URL（如有）
        args_summary: 参数摘要（截断后的关键参数）
    """

    timestamp: float = field(default_factory=time.time)
    session_id: str = ""
    tool_name: str = ""
    decision: str = ""  # allowed | blocked | confirmed | denied | error
    reason: str = ""
    path: str = ""
    url: str = ""
    args_summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    def to_line(self) -> str:
        """单行摘要，用于日志输出。"""
        return (
            f"[{self.decision.upper():7s}] "
            f"{self.tool_name:25s} "
            f"| {self.reason[:80]}"
            + (f" | path={self.path}" if self.path else "")
            + (f" | url={self.url}" if self.url else "")
        )


# =============================================================================
# AuditLogger
# =============================================================================


class AuditLogger:
    """安全审计日志记录器。

    特性：
    - 内存环形缓冲区（默认保留最近 1000 条记录）
    - 可选 JSON 文件持久化
    - 支持按会话查询
    - 异常模式检测（连续被阻止的工具调用）

    Attributes:
        _records: 环形缓冲区（deque）
        _max_records: 内存中最大记录数
        _file_path: 持久化 JSON 文件路径（None = 不持久化）
    """

    def __init__(
        self,
        max_records: int = 1000,
        file_path: Optional[Path] = None,
    ):
        self._records: deque[AuditRecord] = deque(maxlen=max_records)
        self._max_records = max_records
        self._file_path = file_path

    # -------------------------------------------------------------------------
    # 记录
    # -------------------------------------------------------------------------

    def record(
        self,
        session_id: str = "",
        tool_name: str = "",
        decision: str = "",
        reason: str = "",
        path: str = "",
        url: str = "",
        args: Optional[dict] = None,
    ) -> None:
        """记录一条安全审计记录。

        Args:
            session_id: 会话标识符
            tool_name: 工具名称
            decision: 决策（allowed/blocked/confirmed/denied/error）
            reason: 决策原因
            path: 涉及的文件路径（可选）
            url: 涉及的 URL（可选）
            args: 工具参数（可选，会被摘要截断）
        """
        args_summary = ""
        if args:
            # 截断参数值以防止审计日志膨胀
            truncated = {}
            for k, v in args.items():
                v_str = str(v)
                truncated[k] = v_str[:100] + "..." if len(v_str) > 100 else v_str
            args_summary = json.dumps(truncated, ensure_ascii=False)

        record = AuditRecord(
            session_id=session_id,
            tool_name=tool_name,
            decision=decision,
            reason=reason,
            path=path,
            url=url,
            args_summary=args_summary,
        )
        self._records.append(record)

        # 日志输出
        if decision in ("blocked", "denied"):
            logger.warning("AUDIT: %s", record.to_line())
        else:
            logger.debug("AUDIT: %s", record.to_line())

        # 可选：JSON 文件持久化
        if self._file_path:
            self._flush_to_file()

    # -------------------------------------------------------------------------
    # 查询
    # -------------------------------------------------------------------------

    def recent(self, n: int = 20) -> list[AuditRecord]:
        """返回最近 N 条审计记录。"""
        items = list(self._records)
        return items[-n:]

    def by_session(self, session_id: str) -> list[AuditRecord]:
        """按会话查询审计记录。"""
        return [r for r in self._records if r.session_id == session_id]

    def blocked_tools(self, session_id: str = "") -> list[AuditRecord]:
        """查询被阻止的工具调用记录。"""
        records = self.by_session(session_id) if session_id else list(self._records)
        return [r for r in records if r.decision == "blocked"]

    def count_by_decision(self, session_id: str = "") -> dict[str, int]:
        """统计各决策类型的记录数。"""
        records = self.by_session(session_id) if session_id else list(self._records)
        counts: dict[str, int] = {}
        for r in records:
            counts[r.decision] = counts.get(r.decision, 0) + 1
        return counts

    # -------------------------------------------------------------------------
    # 异常检测
    # -------------------------------------------------------------------------

    def detect_anomalies(self, session_id: str = "", threshold: int = 5) -> list[str]:
        """检测异常安全模式。

        检测项：
        - 同一工具连续被阻止超过 threshold 次
        - 短时间内大量 blocked 决策

        Args:
            session_id: 会话标识符（空 = 全局）
            threshold: 异常阈值

        Returns:
            list[str]: 异常描述列表
        """
        records = self.by_session(session_id) if session_id else list(self._records)
        anomalies: list[str] = []

        # 检测连续 blocked
        consecutive_blocked = 0
        blocked_tool = ""
        for r in records:
            if r.decision == "blocked":
                if r.tool_name == blocked_tool:
                    consecutive_blocked += 1
                else:
                    blocked_tool = r.tool_name
                    consecutive_blocked = 1
                if consecutive_blocked >= threshold:
                    anomalies.append(
                        f"工具 [{blocked_tool}] 连续被阻止 {consecutive_blocked} 次"
                    )
            else:
                consecutive_blocked = 0
                blocked_tool = ""

        # 检测短期大量 blocked
        now = time.time()
        recent_blocked = [
            r for r in records
            if r.decision == "blocked" and (now - r.timestamp) < 60
        ]
        if len(recent_blocked) >= threshold:
            anomalies.append(
                f"最近 60 秒内 {len(recent_blocked)} 次工具调用被阻止"
            )

        return anomalies

    # -------------------------------------------------------------------------
    # 持久化
    # -------------------------------------------------------------------------

    def _flush_to_file(self) -> None:
        """将当前缓冲区写入 JSON 文件（追加模式）。"""
        if not self._file_path:
            return
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._file_path, "a", encoding="utf-8") as f:
                record = self._records[-1]  # 只写入最新的一条（追加）
                f.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
        except Exception:
            pass  # 审计日志写入失败不影响主流程

    def clear(self) -> None:
        """清空审计记录。"""
        self._records.clear()


# 全局单例
auditor = AuditLogger()
"""全局审计日志单例。内存环形缓冲区（1000 条），不写文件。"""
