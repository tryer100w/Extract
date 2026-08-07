"""ComponentDetectionTask repository - data access layer for component_detection_tasks.

约定:
- 接收 session: Session 参数(由 service 层 with ctx.session() 注入),不接触 ctx.
- 用 PostgreSQL 原生 INSERT ... ON CONFLICT DO UPDATE 避免主键竞争 + 保证幂等.
- status 字段使用 CHECK 约束的可信集合,非法值归一为 'failed'(并打 warning).
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logger import get_logger

logger = get_logger(__name__)


# status 枚举(与 DB CHECK 一致)
_VALID_STATUS = ("queued", "running", "succeeded", "failed", "cancelled")
_DEFAULT_STATUS = "queued"


def _normalize_status(status: Any) -> str:
    """归一化 status 字段:非法值统一为 'failed',保留默认 'queued'."""
    if status is None:
        return _DEFAULT_STATUS
    s = str(status).strip()
    if s in _VALID_STATUS:
        return s
    logger.warning("[component_detection_task_repository] 非法的 status=%r,归一为 'failed'", status)
    return "failed"


def _truncate_error(message: Any, max_len: int = 1000) -> Optional[str]:
    """error_message 截断到 max_len;None 保留;非字符串转字符串再截."""
    if message is None:
        return None
    s = str(message)
    if len(s) > max_len:
        return s[:max_len] + "..."
    return s


def insert_task(
    session: Session,
    *,
    task_id: str,
    job_id: str,
    roi_index: int,
    slot_index: int,
    payload: Optional[dict[str, Any]] = None,
) -> None:
    """插入一条 queued 任务. 若 task_id 已存在则忽略(幂等)."""
    # 使用 PostgreSQL 原生 SQL 以支持 JSONB 与 ON CONFLICT
    stmt = text(
        """
        INSERT INTO cabinet_extra.component_detection_tasks (
            task_id, job_id, roi_index, slot_index, status, payload
        ) VALUES (
            :task_id, :job_id, :roi_index, :slot_index, 'queued',
            CAST(:payload AS JSONB)
        )
        ON CONFLICT (task_id) DO NOTHING
        """
    )
    import json as _json

    payload_str = _json.dumps(payload or {}, ensure_ascii=False)
    session.execute(
        stmt,
        {
            "task_id": task_id,
            "job_id": job_id,
            "roi_index": int(roi_index),
            "slot_index": int(slot_index),
            "payload": payload_str,
        },
    )


def _update_task_status(
    session: Session,
    task_id: str,
    *,
    status: str,
    result_summary: Optional[dict[str, Any]] = None,
    error_message: Optional[str] = None,
    set_started: bool = False,
    set_finished: bool = False,
) -> None:
    """内部统一的 status 更新函数."""
    status = _normalize_status(status)
    err_trunc = _truncate_error(error_message) if error_message is not None else None

    sets = ["status = :status"]
    params: dict[str, Any] = {"task_id": task_id, "status": status}

    if set_started:
        sets.append("started_at = CURRENT_TIMESTAMP")
    if set_finished:
        sets.append("finished_at = CURRENT_TIMESTAMP")
    if result_summary is not None:
        import json as _json

        sets.append("result_summary = CAST(:result_summary AS JSONB)")
        params["result_summary"] = _json.dumps(result_summary, ensure_ascii=False)
    if err_trunc is not None:
        sets.append("error_message = :error_message")
        params["error_message"] = err_trunc
    elif error_message is None and status in {"succeeded"}:
        # succeeded 时清空 error_message
        sets.append("error_message = NULL")

    sql = f"""
        UPDATE cabinet_extra.component_detection_tasks
        SET {', '.join(sets)}
        WHERE task_id = :task_id
    """
    session.execute(text(sql), params)


def mark_running(session: Session, task_id: str) -> None:
    """标记任务进入 running(同时写 started_at)."""
    _update_task_status(session, task_id, status="running", set_started=True)


def mark_succeeded(
    session: Session,
    task_id: str,
    *,
    result_summary: Optional[dict[str, Any]] = None,
) -> None:
    """标记任务成功(同时写 finished_at)."""
    _update_task_status(
        session,
        task_id,
        status="succeeded",
        result_summary=result_summary,
        set_finished=True,
    )


def mark_failed(session: Session, task_id: str, error_message: str) -> None:
    """标记任务失败(同时写 finished_at)."""
    _update_task_status(
        session,
        task_id,
        status="failed",
        error_message=error_message,
        set_finished=True,
    )


def mark_cancelled(session: Session, task_id: str) -> None:
    """标记任务取消(同时写 finished_at)."""
    _update_task_status(session, task_id, status="cancelled", set_finished=True)


def get_by_task_id(session: Session, task_id: str) -> Optional[dict[str, Any]]:
    """按 task_id 查询任务,找不到返回 None."""
    row = session.execute(
        text(
            """
            SELECT id, task_id, job_id, roi_index, slot_index, status,
                   payload, result_summary, error_message,
                   queued_at, started_at, finished_at
            FROM cabinet_extra.component_detection_tasks
            WHERE task_id = :task_id
            """
        ),
        {"task_id": task_id},
    ).first()
    if row is None:
        return None
    return _row_to_dict(row)


def list_by_job(
    session: Session, job_id: str, *, status: Optional[str] = None
) -> list[dict[str, Any]]:
    """按 job_id 列出任务,可选 status 过滤."""
    sql = """
        SELECT id, task_id, job_id, roi_index, slot_index, status,
               payload, result_summary, error_message,
               queued_at, started_at, finished_at
        FROM cabinet_extra.component_detection_tasks
        WHERE job_id = :job_id
    """
    params: dict[str, Any] = {"job_id": job_id}
    if status:
        sql += " AND status = :status"
        params["status"] = _normalize_status(status)
    sql += " ORDER BY queued_at DESC"
    rows = session.execute(text(sql), params).fetchall()
    return [_row_to_dict(r) for r in rows]


def _row_to_dict(row: Any) -> dict[str, Any]:
    """SQLAlchemy Row → dict,处理 JSONB/时间字段."""
    def _iso(value: Any) -> Optional[str]:
        return value.isoformat() if value is not None else None

    return {
        "id": row.id,
        "task_id": row.task_id,
        "job_id": row.job_id,
        "roi_index": row.roi_index,
        "slot_index": row.slot_index,
        "status": row.status,
        "payload": row.payload,
        "result_summary": row.result_summary,
        "error_message": row.error_message,
        "queued_at": _iso(row.queued_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
    }