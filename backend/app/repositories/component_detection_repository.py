"""ComponentDetection repository - data access layer for component_detections.

约定:
- 接收 session: Session 参数(由 service 层 with ctx.session() 注入),不接触 ctx.
- 用 PostgreSQL 原生 INSERT ... ON CONFLICT DO UPDATE 避免主键竞争 + 保证幂等.
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logger import get_logger

logger = get_logger(__name__)


# 元件级合法 style 值(与 DB CHECK 约束一致,4 枚举;白底橘字已被收敛删除)
_VALID_STYLES = ("白底红字", "白底黑字", "红底白字", "黑底白字")
_DEFAULT_STYLE = "白底黑字"


def _normalize_style(style: Any) -> str:
    """归一化 style 字段:非法值统一为白底黑字,与前端/后端兜底一致."""
    if style is None:
        return _DEFAULT_STYLE
    s = str(style).strip()
    if s in _VALID_STYLES:
        return s
    return _DEFAULT_STYLE


def _normalize_score(score: Any) -> float | None:
    """score 转 float,非法值/None 保留为 None(列允许 NULL)."""
    if score is None:
        return None
    try:
        return float(score)
    except (TypeError, ValueError):
        return None


# component_detections 列名(与 ORM/__table__ 一致)
# 字段最大长度对齐实际库定义(alter.md):
#   detection_id VARCHAR(64)
#   id_text/specification/line1-4/review_reason VARCHAR(64)
#   top_left/top_right VARCHAR(32)
_COLUMNS = (
    "job_id",
    "slot_id",
    "detection_id",
    "score",
    "id_text",
    "specification",
    "line1",
    "line2",
    "line3",
    "line4",
    "top_left_corner",
    "top_right_corner",
    "review_reason",
    "style",
)
_COL_MAX_LEN = {
    "detection_id": 64,
    "id_text": 64,
    "specification": 64,
    "line1": 64,
    "line2": 64,
    "line3": 64,
    "line4": 64,
    "top_left_corner": 32,
    "top_right_corner": 32,
    "review_reason": 64,
}


def _truncate(value: Any, max_len: int) -> str | None:
    """对字符串字段做最大长度截断;None 保留 None;非字符串转字符串再截."""
    if value is None:
        return None
    s = str(value)
    if len(s) > max_len:
        return s[:max_len]
    return s


# component_detections 列名(与 ORM/__table__ 一致)
# 字段最大长度对齐实际库定义(alter.md):重复定义已合并到上方


def bulk_upsert(session: Session, detections: Iterable[dict[str, Any]]) -> int:
    """批量 upsert 元件明细. detection 必须包含 detection_id;其余字段可选.

    Returns:
        受影响行数(INSERT + UPDATE 累计).
    """
    rows = []
    for det in detections:
        if not isinstance(det, dict):
            continue
        detection_id = str(det.get("detection_id") or "").strip()
        if not detection_id:
            continue
        # VARCHAR(64) 字段截断到 64;top_left/right 截到 32
        row = {
            "job_id": str(det.get("job_id") or "").strip(),
            "slot_id": str(det.get("slot_id") or "").strip(),
            "detection_id": detection_id,
            "score": _normalize_score(det.get("score")),
            "id_text": _truncate(det.get("id_text"), 64) or "",
            "specification": _truncate(det.get("specification"), 64) or "",
            "line1": _truncate(det.get("line1"), 64) or "",
            "line2": _truncate(det.get("line2"), 64) or "",
            "line3": _truncate(det.get("line3"), 64) or "",
            "line4": _truncate(det.get("line4"), 64) or "",
            "top_left_corner": _truncate(det.get("top_left_corner"), 32) or "",
            "top_right_corner": _truncate(det.get("top_right_corner"), 32) or "",
            "review_reason": _truncate(det.get("review_reason"), 64) or "",
            "style": _normalize_style(det.get("style")),
        }
        rows.append(row)

    if not rows:
        return 0

    # 过滤孤儿 job_id(历史任务在 jobs 表中无记录,常见于清理过 jobs 表但保留产物的环境)
    unique_job_ids = list({r["job_id"] for r in rows if r.get("job_id")})
    if unique_job_ids:
        existing_job_ids = _filter_existing_job_ids(session, "cabinet_extra.component_detections", unique_job_ids)
        rows = [r for r in rows if r["job_id"] in existing_job_ids]
        if not rows:
            logger.warning(
                "[component_detection_repository] bulk_upsert 过滤后无有效行 job_ids=%s (孤儿 job_id 在 jobs 表中不存在)",
                unique_job_ids,
            )
            return 0

    insert_cols = ", ".join(_COLUMNS)
    placeholders = ", ".join(f":{col}" for col in _COLUMNS)
    update_cols = ", ".join(f"{col} = EXCLUDED.{col}" for col in _COLUMNS if col != "detection_id")

    sql = text(f"""
        INSERT INTO cabinet_extra.component_detections ({insert_cols})
        VALUES ({placeholders})
        ON CONFLICT (detection_id) DO UPDATE
        SET {update_cols}, updated_at = CURRENT_TIMESTAMP
    """)
    try:
        result = session.execute(sql, rows)
        session.commit()
    except Exception:
        session.rollback()
        raise
    # SQLAlchemy rowcount: PostgreSQL 上为 ON CONFLICT 影响的行数(含 UPDATE)
    return result.rowcount or 0


def fetch_ids_by_detection_ids(
    session: Session, detection_ids: Iterable[str]
) -> dict[str, int]:
    """根据 detection_id(字符串) 查 component_detections.id(主键).

    返回 {detection_id(字符串): id(整数)}. 仅返回存在的行. 用于在
    bulk_upsert 后将 component_detections.id 映射写 Redis.
    """
    ids = [str(d) for d in detection_ids if d]
    if not ids:
        return {}
    sql = text(
        "SELECT id, detection_id FROM cabinet_extra.component_detections "
        "WHERE detection_id = ANY(:dids)"
    )
    out: dict[str, int] = {}
    for row in session.execute(sql, {"dids": ids}).mappings().all():
        out[str(row["detection_id"])] = int(row["id"])
    return out


def bulk_upsert_returning_ids(
    session: Session, detections: Iterable[dict[str, Any]]
) -> tuple[int, list[dict[str, Any]]]:
    """与 bulk_upsert 行为相同, 但同时 RETURNING ``(id, detection_id)``.

    返回 (受影响行数, rows), 其中 rows 为按写入顺序的 [{id, detection_id}, ...] 列表。
    用于在检测完成后把 detection_id → component_detections.id(数据库主键) 映射
    写到 Redis 缓存, 供审核"覆盖元件映射表"按主键反查 component_mappings.id。

    本函数不调用 session.commit, 由调用方在同一事务内完成 commit/rollback, 以便
    与 delete_by_slot(commit=False) 等组合为同一事务; 同时避免 expire_on_commit
    关闭 cursor 导致 fetchall 失败。
    """
    rows_in = []
    for det in detections:
        if not isinstance(det, dict):
            continue
        detection_id = str(det.get("detection_id") or "").strip()
        if not detection_id:
            continue
        row = {
            "job_id": str(det.get("job_id") or "").strip(),
            "slot_id": str(det.get("slot_id") or "").strip(),
            "detection_id": detection_id,
            "score": _normalize_score(det.get("score")),
            "id_text": _truncate(det.get("id_text"), 64) or "",
            "specification": _truncate(det.get("specification"), 64) or "",
            "line1": _truncate(det.get("line1"), 64) or "",
            "line2": _truncate(det.get("line2"), 64) or "",
            "line3": _truncate(det.get("line3"), 64) or "",
            "line4": _truncate(det.get("line4"), 64) or "",
            "top_left_corner": _truncate(det.get("top_left_corner"), 32) or "",
            "top_right_corner": _truncate(det.get("top_right_corner"), 32) or "",
            "review_reason": _truncate(det.get("review_reason"), 64) or "",
            "style": _normalize_style(det.get("style")),
        }
        rows_in.append(row)

    if not rows_in:
        return 0, []

    unique_job_ids = list({r["job_id"] for r in rows_in if r.get("job_id")})
    if unique_job_ids:
        existing_job_ids = _filter_existing_job_ids(
            session, "cabinet_extra.component_detections", unique_job_ids
        )
        rows_in = [r for r in rows_in if r["job_id"] in existing_job_ids]
        if not rows_in:
            logger.warning(
                "[component_detection_repository] bulk_upsert_returning_ids 过滤后无有效行 "
                "job_ids=%s", unique_job_ids,
            )
            return 0, []

    insert_cols = ", ".join(_COLUMNS)
    placeholders = ", ".join(f":{col}" for col in _COLUMNS)
    update_cols = ", ".join(f"{col} = EXCLUDED.{col}" for col in _COLUMNS if col != "detection_id")

    sql = text(f"""
        INSERT INTO cabinet_extra.component_detections ({insert_cols})
        VALUES ({placeholders})
        ON CONFLICT (detection_id) DO UPDATE
        SET {update_cols}, updated_at = CURRENT_TIMESTAMP
        RETURNING id, detection_id
    """)
    try:
        result = session.execute(sql, rows_in)
        rows_out = [
            {"id": int(r[0]), "detection_id": str(r[1])}
            for r in result.fetchall()
        ]
        rowcount = result.rowcount or 0
        # 注意：不在此处 commit。调用方应在同一事务内 commit/rollback,
        # 否则 expire_on_commit=True 会让 result 被关闭, fetchall 失败。
    except Exception:
        session.rollback()
        raise
    return rowcount, rows_out


def _filter_existing_job_ids(
    session: Session, fk_table: str, job_ids: list[str]
) -> set[str]:
    """查询 jobs 表中实际存在的 job_id 集合. 用于过滤孤儿数据."""
    if not job_ids:
        return set()
    sql = text("SELECT job_id FROM cabinet_extra.jobs WHERE job_id = ANY(:ids)")
    rows = session.execute(sql, {"ids": job_ids}).scalars().all()
    return set(rows)


def count_by_job(session: Session, job_id: str) -> int:
    """按 job_id 统计 component_detections 行数. 用于排查 'DB 有但装配为空' 问题."""
    sql = text("SELECT count(*) FROM cabinet_extra.component_detections WHERE job_id = :job_id")
    return int(session.execute(sql, {"job_id": job_id}).scalar() or 0)


def list_by_job(session: Session, job_id: str) -> list[dict[str, Any]]:
    """按 job_id 列出全部元件明细,按 (slot_id, id) 排序."""
    sql = text("""
        SELECT id, job_id, slot_id, detection_id, score, id_text, specification,
               line1, line2, line3, line4, top_left_corner, top_right_corner,
               review_reason, style, created_at, updated_at
        FROM cabinet_extra.component_detections
        WHERE job_id = :job_id
        ORDER BY slot_id ASC, id ASC
    """)
    rows = session.execute(sql, {"job_id": job_id}).mappings().all()
    return [dict(r) for r in rows]


def delete_by_job(session: Session, job_id: str) -> int:
    """删除某 job 的全部元件明细. Returns 删除行数."""
    sql = text("DELETE FROM cabinet_extra.component_detections WHERE job_id = :job_id")
    result = session.execute(sql, {"job_id": job_id})
    session.commit()
    return result.rowcount or 0


def delete_by_slot(session: Session, job_id: str, slot_id: str, *, commit: bool = True) -> int:
    """删除某 job 下指定 slot 的全部元件明细. Returns 删除行数.

    用于 detect_single_slot / save_component_review 在覆盖写入前先清空旧行。
    默认 commit=True 直接落库；commit=False 时不提交，由调用方在同一事务中与
    bulk_upsert 一起提交——保证"先删后插"原子性，避免 delete 生效但 upsert 失败
    导致 slot 数据被清空。
    """
    sql = text(
        "DELETE FROM cabinet_extra.component_detections "
        "WHERE job_id = :job_id AND slot_id = :slot_id"
    )
    result = session.execute(sql, {"job_id": job_id, "slot_id": slot_id})
    if commit:
        session.commit()
    return result.rowcount or 0


__all__ = [
    "bulk_upsert",
    "bulk_upsert_returning_ids",
    "list_by_job",
    "delete_by_job",
    "delete_by_slot",
    "_normalize_style",
    "_VALID_STYLES",
    "_DEFAULT_STYLE",
]