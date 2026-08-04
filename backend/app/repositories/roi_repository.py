"""ROI repository - data access layer for ROIs using SQLAlchemy."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..models.orm import Roi


def list_rois(session: Session, job_id: str, page_index: int | None = None) -> list[dict[str, Any]]:
    """List ROIs for a job, optionally filtered by page."""
    query = session.query(Roi).filter(Roi.job_id == job_id)
    if page_index is not None:
        query = query.filter(Roi.page_index == page_index)
    rois = query.order_by(Roi.page_index, Roi.roi_index).all()
    return [roi.to_dict() for roi in rois]


def replace_rois_for_page(
    session: Session,
    job_id: str,
    page_index: int,
    normalized_rois: list[Roi],
) -> int:
    """Replace all ROIs for a page (纯数据库操作)."""
    session.execute(
        delete(Roi).where(
            Roi.job_id == job_id,
            Roi.page_index == page_index,
        )
    )
    if normalized_rois:
        session.add_all(normalized_rois)
    session.commit()
    return len(normalized_rois)


def update_roi_artifact_path(session: Session, roi_id: int, artifact_name: str) -> None:
    """更新单条 ROI 的 artifact_path（纯数据库操作）."""
    roi = session.get(Roi, roi_id)
    if roi:
        roi.artifact_path = artifact_name
        roi.updated_at = dt.datetime.now()
        session.commit()
