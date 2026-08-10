"""Job repository - data access layer for jobs using SQLAlchemy."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session

from ..models.orm import Job, Roi


def create_job(
    session: Session,
    job_id: str,
    employee_id: str,
    source_pdf_name: str,
    source_pdf_path: str,
    page_count: int,
    status: str,
    preview_dpi: int,
    export_dpi: int,
    project_number: str = "",
    cabinet_name: str = "",
    style: str = "白底黑字",
) -> str:
    """创建任务记录（纯数据库操作）."""
    created_at = dt.datetime.now()
    job = Job(
        job_id=job_id,
        employee_id=employee_id,
        source_pdf_name=source_pdf_name,
        source_pdf_path=source_pdf_path,
        created_at=created_at,
        updated_at=created_at,
        status=status,
        page_count=page_count,
        preview_dpi=preview_dpi,
        export_dpi=export_dpi,
        project_number=project_number,
        cabinet_name=cabinet_name,
        style=style,
    )
    session.add(job)
    session.commit()
    return job_id


def get_job(session: Session, job_id: str) -> dict[str, Any] | None:
    """Get job by ID."""
    job = session.get(Job, job_id)
    if job:
        return job.to_dict()
    return None


def list_jobs(
    session: Session,
    employee_id: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
) -> list[dict[str, Any]]:
    """List jobs with optional filters."""
    query = select(
        Job,
        func.count(Roi.id).label("roi_count"),
        func.count(func.distinct(Roi.page_index)).label("saved_page_count"),
    ).outerjoin(Roi, Roi.job_id == Job.job_id)

    conditions = []
    if employee_id.strip():
        conditions.append(Job.employee_id == employee_id.strip())
    if status.strip():
        conditions.append(Job.status == status.strip().lower())
    if date_from.strip():
        conditions.append(func.date(Job.created_at) >= date_from.strip())
    if date_to.strip():
        conditions.append(func.date(Job.created_at) <= date_to.strip())

    if conditions:
        query = query.where(and_(*conditions))

    query = query.group_by(Job.job_id).order_by(Job.created_at.desc())

    results = session.execute(query).all()
    rows = []
    for row in results:
        job = row[0]
        job_dict = job.to_dict()
        job_dict["roi_count"] = row[1]
        job_dict["saved_page_count"] = row[2]
        rows.append(job_dict)
    return rows


def update_job(session: Session, job_id: str, **fields: Any) -> None:
    """Update job fields."""
    if not fields:
        return
    fields["updated_at"] = dt.datetime.now()
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        return
    job = session.get(Job, job_id)
    if job:
        for key, value in fields.items():
            setattr(job, key, value)
        session.commit()
