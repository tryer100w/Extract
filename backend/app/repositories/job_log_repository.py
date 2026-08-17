"""JobLog repository - data access layer for cabinet_extra.job_logs.

约定:
- 接收 session: Session 参数(由调用方 with ctx.session() 注入),不接触 ctx.
- 用 PostgreSQL 原生 INSERT 写入(INFOMATION_SCHEMA 对齐:job_id VARCHAR(64) NOT NULL,
  log_level VARCHAR(16) NOT NULL, step_name VARCHAR(128) NOT NULL,
  message TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP).
- status / log_level 字段使用归一集合(INFO / WARNING / ERROR),非法值统一为 INFO.
- 所有写入失败时由调用方(详见 app.services.job_log.add_job_log)统一降级为 warning,
  repository 层不抛业务异常,只保证原子 SQL.

历史背景:
job_logs 是历史表,曾经用于业务运行期记录 step-level 日志,后被结构化明细表
(component_detections / slot_detections) 与文件日志(logs/app.log) 取代,写入路径断流。
本 repository 是"恢复 JobLog 写入"的接入层,按用户决策只写库、不暴露 API,
写入粒度为阶段级(每个 pipeline/MQ/检测/审核关键节点一条),失败降级为 warning。
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logger import get_logger

logger = get_logger(__name__)


# log_level 归一集合(与 UI 展示习惯一致,允许扩展为 DEBUG)
_VALID_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_DEFAULT_LEVEL = "INFO"


def _normalize_level(level: Any) -> str:
    """归一化 log_level:非法值统一为 INFO."""
    if level is None:
        return _DEFAULT_LEVEL
    s = str(level).strip().upper()
    if s in _VALID_LEVELS:
        return s
    logger.warning("[job_log_repository] 非法的 log_level=%r,归一为 'INFO'", level)
    return _DEFAULT_LEVEL


def _truncate_message(message: Any, max_len: int = 4000) -> str:
    """message 截断到 max_len;非字符串转字符串再截.

    job_logs.message 是 TEXT,理论上不限长度,但日志表条目过多时影响查询,
    按 step 阶段级日志估算单条 ≤ 4K 字符足够。
    """
    if message is None:
        return ""
    s = str(message)
    if len(s) > max_len:
        return s[:max_len] + "..."
    return s


def _truncate_step(step_name: Any, max_len: int = 128) -> str:
    """step_name 截断到列宽 128."""
    if step_name is None:
        return ""
    s = str(step_name).strip()
    if len(s) > max_len:
        return s[:max_len]
    return s


def insert_log(
    session: Session,
    *,
    job_id: str,
    log_level: Any = "INFO",
    step_name: Any,
    message: Any,
) -> None:
    """插入一条 job_log. 失败抛 SQLAlchemy 原生异常(由调用方降级处理)."""
    level = _normalize_level(log_level)
    step = _truncate_step(step_name)
    msg = _truncate_message(message)
    if not step:
        # step_name NOT NULL,空字符串兜底,避免写入失败
        step = "unknown"
    if not msg:
        # message NOT NULL,空串也允许,但显式占位便于排错
        msg = "(empty)"
    session.execute(
        text(
            """
            INSERT INTO cabinet_extra.job_logs (
                job_id, log_level, step_name, message
            ) VALUES (
                :job_id, :log_level, :step_name, :message
            )
            """
        ),
        {
            "job_id": job_id,
            "log_level": level,
            "step_name": step,
            "message": msg,
        },
    )


def list_by_job(
    session: Session,
    job_id: str,
    *,
    log_level: Optional[str] = None,
    step_name: Optional[str] = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """按 job_id 列出日志(时间倒序),可选 level / step 过滤.

    注: 当前仅供运维 SQL 直连排错,不对外暴露 HTTP 接口;
    一旦未来需要 GET /api/jobs/{job_id}/logs,直接调用本函数即可,无需改 SQL。
    """
    sql = """
        SELECT id, job_id, log_level, step_name, message, created_at
        FROM cabinet_extra.job_logs
        WHERE job_id = :job_id
    """
    params: dict[str, Any] = {"job_id": job_id}
    if log_level:
        sql += " AND log_level = :log_level"
        params["log_level"] = _normalize_level(log_level)
    if step_name:
        sql += " AND step_name = :step_name"
        params["step_name"] = _truncate_step(step_name)
    sql += " ORDER BY id DESC LIMIT :limit"
    params["limit"] = max(1, min(int(limit), 5000))

    rows = session.execute(text(sql), params).fetchall()

    def _iso(value: Any) -> Optional[str]:
        return value.isoformat() if value is not None else None

    return [
        {
            "id": r.id,
            "job_id": r.job_id,
            "log_level": r.log_level,
            "step_name": r.step_name,
            "message": r.message,
            "created_at": _iso(r.created_at),
        }
        for r in rows
    ]