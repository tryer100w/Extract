"""SlotDetection repository - data access layer for slot_detections.

约定:
- 接收 session: Session 参数(由 service 层 with ctx.session() 注入),不接触 ctx.
- 用 PostgreSQL 原生 INSERT ... ON CONFLICT DO UPDATE 避免主键竞争 + 保证幂等.
- version 字段: 'raw'(YOLO 原始)/ 'corrected'(用户审核后)/ 'decision'(决策汇总行)
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

import re

from sqlalchemy import text
from sqlalchemy.orm import Session


# version 枚举(与 DB CHECK 一致)
_VALID_VERSIONS = ("raw", "corrected", "decision")
_VALID_DECISIONS = ("approved", "rejected", "modified")
_DEFAULT_VERSION = "raw"


def _normalize_version(version: Any) -> str:
    if version is None:
        return _DEFAULT_VERSION
    s = str(version).strip()
    if s in _VALID_VERSIONS:
        return s
    return _DEFAULT_VERSION


def _normalize_decision(decision: Any) -> Optional[str]:
    """decision 允许 NULL;非法值归一为 None."""
    if decision is None:
        return None
    s = str(decision).strip()
    if s in _VALID_DECISIONS:
        return s
    return None


def _normalize_confidence(confidence: Any) -> Optional[float]:
    if confidence is None:
        return None
    try:
        v = float(confidence)
        if v < 0 or v > 1:
            return None
        return v
    except (TypeError, ValueError):
        return None


def _truncate(value: Any, max_len: int) -> Optional[str]:
    """字符串字段最大长度截断;None 保留;非字符串转字符串再截."""
    if value is None:
        return None
    s = str(value)
    if len(s) > max_len:
        return s[:max_len]
    return s


def _bbox_get(bbox: Any, key: str, default: int = 0) -> int:
    """兼容 dict 和 {x0, y0, x1, y1} 两种形态."""
    if bbox is None:
        return default
    if isinstance(bbox, dict):
        return int(bbox.get(key) or default)
    return default


# slot_detections 列名(与 ORM/__table__ 一致)
_COLUMNS = (
    "job_id",
    "roi_id",
    "slot_index",
    "version",
    "bbox_x0",
    "bbox_y0",
    "bbox_x1",
    "bbox_y1",
    "confidence",
    "source_label",
    "slot_crop_path",
    "decision",
    "page_index",
    "page_number",
)


def _row_from_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    """规范化单条记录为入库行."""
    job_id = str(payload.get("job_id") or "").strip()
    roi_id = str(payload.get("roi_id") or "").strip()
    if not job_id or not roi_id:
        return None
    try:
        slot_index = int(payload.get("slot_index") or 0)
    except (TypeError, ValueError):
        return None
    bbox = payload.get("bbox") or {}
    bbox_x0 = _bbox_get(bbox, "x0")
    bbox_y0 = _bbox_get(bbox, "y0")
    bbox_x1 = _bbox_get(bbox, "x1")
    bbox_y1 = _bbox_get(bbox, "y1")
    # 矩形校验:不合法直接抛给 DB CHECK 拦(也由 service 层 try/except)
    if bbox_x1 <= bbox_x0 or bbox_y1 <= bbox_y0:
        return None
    return {
        "job_id": job_id,
        "roi_id": roi_id,
        "slot_index": slot_index,
        "version": _normalize_version(payload.get("version")),
        "bbox_x0": bbox_x0,
        "bbox_y0": bbox_y0,
        "bbox_x1": bbox_x1,
        "bbox_y1": bbox_y1,
        "confidence": _normalize_confidence(payload.get("confidence")),
        "source_label": payload.get("source_label"),
        "slot_crop_path": _truncate(payload.get("slot_crop_path"), 128),
        "decision": _normalize_decision(payload.get("decision")),
        "page_index": payload.get("page_index"),
        "page_number": payload.get("page_number"),
    }


def bulk_upsert(session: Session, slots: Iterable[dict[str, Any]]) -> int:
    """批量 upsert 仓位明细. 每条 slot 必须包含 job_id + roi_id + slot_index.

    Returns:
        受影响行数(INSERT + UPDATE 累计).
    """
    rows = []
    for s in slots:
        if not isinstance(s, dict):
            continue
        row = _row_from_payload(s)
        if row:
            rows.append(row)

    if not rows:
        return 0

    # 过滤孤儿 job_id(历史任务在 jobs 表中无记录,常见于清理过 jobs 表但保留产物的环境)
    unique_job_ids = list({r["job_id"] for r in rows if r.get("job_id")})
    if unique_job_ids:
        existing_job_ids = _filter_existing_job_ids(session, unique_job_ids)
        rows = [r for r in rows if r["job_id"] in existing_job_ids]
        if not rows:
            return 0

    insert_cols = ", ".join(_COLUMNS)
    placeholders = ", ".join(f":{col}" for col in _COLUMNS)
    update_cols = ", ".join(
        f"{col} = EXCLUDED.{col}"
        for col in _COLUMNS
        if col not in ("job_id", "roi_id", "slot_index", "version")
    )

    sql = text(f"""
        INSERT INTO cabinet_extra.slot_detections ({insert_cols})
        VALUES ({placeholders})
        ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE
        SET {update_cols}, updated_at = CURRENT_TIMESTAMP
    """)
    try:
        result = session.execute(sql, rows)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return result.rowcount or 0


def _filter_existing_job_ids(session: Session, job_ids: list[str]) -> set[str]:
    """查询 jobs 表中实际存在的 job_id 集合. 用于过滤孤儿数据."""
    if not job_ids:
        return set()
    sql = text("SELECT job_id FROM cabinet_extra.jobs WHERE job_id = ANY(:ids)")
    rows = session.execute(sql, {"ids": job_ids}).scalars().all()
    return set(rows)


def list_by_job(
    session: Session, job_id: str, version: Optional[str] = None
) -> list[dict[str, Any]]:
    """按 job_id 列出仓位明细. version=None 表示全部版本.

    按 (roi_id, slot_index, version) 排序.
    """
    params: dict[str, Any] = {"job_id": job_id}
    version_filter = ""
    if version:
        version_filter = "AND version = :version"
        params["version"] = _normalize_version(version)
    sql = text(f"""
        SELECT id, job_id, roi_id, slot_index, version,
               bbox_x0, bbox_y0, bbox_x1, bbox_y1, confidence,
               source_label, slot_crop_path, decision,
               page_index, page_number, created_at, updated_at
        FROM cabinet_extra.slot_detections
        WHERE job_id = :job_id {version_filter}
        ORDER BY roi_id ASC, slot_index ASC, version ASC
    """)
    rows = session.execute(sql, params).mappings().all()
    return [dict(r) for r in rows]


def delete_by_job(session: Session, job_id: str) -> int:
    """删除某 job 的全部仓位明细. Returns 删除行数."""
    sql = text("DELETE FROM cabinet_extra.slot_detections WHERE job_id = :job_id")
    result = session.execute(sql, {"job_id": job_id})
    session.commit()
    return result.rowcount or 0


def list_corrected_with_reviewed(session: Session, job_id: str) -> list[dict[str, Any]]:
    """按 job_id 列出 version='corrected' 的仓位明细及 reviewed 状态.

    按 (roi_id, slot_index) 升序.
    """
    sql = text("""
        SELECT job_id, roi_id, slot_index, reviewed
        FROM cabinet_extra.slot_detections
        WHERE job_id = :job_id AND version = 'corrected'
        ORDER BY roi_id ASC, slot_index ASC
    """)
    rows = session.execute(sql, {"job_id": job_id}).mappings().all()
    return [dict(r) for r in rows]


def mark_all_corrected_reviewed(session: Session, job_id: str) -> int:
    """把某 job 全部 version='corrected' 的仓位标记为 reviewed=true.

    Returns:
        受影响行数.
    """
    sql = text("""
        UPDATE cabinet_extra.slot_detections
        SET reviewed = TRUE, updated_at = CURRENT_TIMESTAMP
        WHERE job_id = :job_id AND version = 'corrected' AND reviewed = FALSE
    """)
    result = session.execute(sql, {"job_id": job_id})
    session.commit()
    return result.rowcount or 0


def mark_all_slots_reviewed(
    session: Session, job_id: str, slot_keys: list[tuple[str, int]]
) -> int:
    """把给定的 slot 列表全部 upsert 为 version='corrected', reviewed=TRUE.
    用于"一键确认元件审核"场景:
      - slot_keys 来自 read_slot_summary 的完整 (roi_id, slot_index) 列表
      - 已存在 corrected 行 → UPDATE reviewed=TRUE
      - 不存在 → INSERT 占位行(reviewed=TRUE,其余字段填默认值)
    Returns: 受影响行数(UPDATE+INSERT 合计).
    """
    if not slot_keys:
        return 0
    sql = text("""
        INSERT INTO cabinet_extra.slot_detections (
            job_id, roi_id, slot_index, version, reviewed,
            bbox_x0, bbox_y0, bbox_x1, bbox_y1,
            confidence, source_label, slot_crop_path, decision,
            page_index, page_number
        ) VALUES (
            :job_id, :roi_id, :slot_index, 'corrected', TRUE,
            0, 0, 1, 1,
            1.0, 'placeholder', '', 'approved',
            0, 0
        )
        ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE
        SET reviewed = TRUE, updated_at = CURRENT_TIMESTAMP
        WHERE cabinet_extra.slot_detections.reviewed = FALSE
    """)
    total = 0
    for roi_id, slot_index in slot_keys:
        try:
            si = int(slot_index)
        except (TypeError, ValueError):
            continue
        result = session.execute(
            sql,
            {"job_id": job_id, "roi_id": str(roi_id), "slot_index": si},
        )
        total += result.rowcount or 0
    session.commit()
    return total


def reset_corrected_reviewed(session: Session, job_id: str) -> int:
    """重置某 job 全部 version='corrected' 的 reviewed=false.

    主要用于任务回到 waiting_component_review 时,允许用户重新审核仓位。
    Returns: 受影响行数.
    """
    sql = text("""
        UPDATE cabinet_extra.slot_detections
        SET reviewed = FALSE, updated_at = CURRENT_TIMESTAMP
        WHERE job_id = :job_id AND version = 'corrected' AND reviewed = TRUE
    """)
    result = session.execute(sql, {"job_id": job_id})
    session.commit()
    return result.rowcount or 0


def mark_single_slot_reviewed(
    session: Session, job_id: str, slot_id: str
) -> int:
    """把单个 slot(version='corrected')的 reviewed 置 true(幂等).

    slot_id 形如 'page_001_roi_001_slot_001',内部按 (roi_id, slot_index) 解析后
    精确 upsert。**不依赖该 slot 已有 corrected 行** —— 若不存在则 INSERT 一行
    占位记录(只填 job_id/roi_id/slot_index/version='corrected'/reviewed=true,
    其余列由 DB DEFAULT 给出)。后续 save_component_review 的 bulk_upsert 不会
    因复合主键 (job_id,roi_id,slot_index,version) 冲突而重置 reviewed 列,
    保证用户已经点过的"确认元件审核"标志不会被后续保存清掉。

    Returns: 受影响行数(0 或 1)。语义上"成功置为 reviewed"即视为 1。
    """
    # 从 slot_id 末尾提取 slot_index;其余部分视为 roi_id(可含 page 前缀)
    m = re.match(r"^(.*)_slot_(\d+)$", slot_id or "")
    if not m:
        return 0
    roi_id = m.group(1)
    try:
        slot_index = int(m.group(2))
    except ValueError:
        return 0

    # 用 INSERT ... ON CONFLICT ... DO UPDATE:已存在则更新 reviewed 列,
    # 不存在则 INSERT 一行占位记录。INSERT 时必须填齐所有 NOT NULL 列
    # (bbox_* NOT NULL, source_label NOT NULL, decision NOT NULL,
    #  page_index/n NULLABLE),占位行用占位值:
    #   - bbox=0,0,1,1 满足 slot_detections_bbox_check
    #   - source_label='placeholder' 标记此行非业务数据
    #   - decision='approved'(占位,无业务含义)
    sql = text("""
        INSERT INTO cabinet_extra.slot_detections (
            job_id, roi_id, slot_index, version, reviewed,
            bbox_x0, bbox_y0, bbox_x1, bbox_y1,
            confidence, source_label, slot_crop_path, decision,
            page_index, page_number
        ) VALUES (
            :job_id, :roi_id, :slot_index, 'corrected', TRUE,
            0, 0, 1, 1,
            1.0, 'placeholder', '', 'approved',
            0, 0
        )
        ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE
        SET reviewed = TRUE, updated_at = CURRENT_TIMESTAMP
        WHERE cabinet_extra.slot_detections.reviewed = FALSE
    """)
    result = session.execute(
        sql,
        {"job_id": job_id, "roi_id": roi_id, "slot_index": slot_index},
    )
    session.commit()
    return result.rowcount or 0


__all__ = [
    "bulk_upsert",
    "list_by_job",
    "delete_by_job",
    "list_corrected_with_reviewed",
    "mark_all_corrected_reviewed",
    "mark_all_slots_reviewed",
    "mark_single_slot_reviewed",
    "reset_corrected_reviewed",
    "_normalize_version",
    "_normalize_decision",
    "_VALID_VERSIONS",
    "_VALID_DECISIONS",
    "_DEFAULT_VERSION",
]