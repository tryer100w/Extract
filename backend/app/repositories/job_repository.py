"""Job repository - data access layer for jobs using SQLAlchemy."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select, func, and_
from sqlalchemy.orm import Session

from ..core.utils import sanitize_token
from ..core.context import AppContext
from ..models.orm import Job, Roi


def create_job_from_upload(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
) -> str:
    """从 PDF 上传创建新任务."""
    try:
        import fitz  # PyMuPDF 库
    except ImportError:
        raise RuntimeError("PyMuPDF is required. Install pymupdf before running the service.")

    employee_id = sanitize_token(employee_id, "employee")
    if not payload:
        raise ValueError("Uploaded PDF is empty.")

    job_id = ctx.build_job_id()
    created_at = dt.datetime.now()
    root = ctx.job_root(employee_id, created_at.isoformat(), job_id)

    from ..core.utils import ensure_dir
    for key in ctx.dirs.values():
        ensure_dir(root / key)

    source_pdf_name = sanitize_token(filename.rsplit(".", 1)[0], "source") + ".pdf"
    source_pdf_path = root / ctx.dirs["input"] / ctx.config["storage"]["source_pdf_name"]
    source_pdf_path.write_bytes(payload)

    with fitz.open(source_pdf_path) as doc:
        page_count = doc.page_count

    with ctx.session() as session:
        job = Job(
            job_id=job_id,
            employee_id=employee_id,
            source_pdf_name=source_pdf_name,
            source_pdf_path=str(source_pdf_path),
            created_at=created_at,
            updated_at=created_at,
            status="uploaded",
            page_count=page_count,
            preview_dpi=120,
            export_dpi=450,
            project_number=project_number.strip(),
            cabinet_name=cabinet_name.strip(),
        )
        session.add(job)
        session.commit()
    return job_id


def get_job(ctx: AppContext, job_id: str) -> dict[str, Any] | None:
    """Get job by ID."""
    with ctx.session() as session:
        job = session.get(Job, job_id)
        if job:
            return job.to_dict()
    return None


def list_jobs(
    ctx: AppContext,
    employee_id: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
) -> list[dict[str, Any]]:
    """List jobs with optional filters."""
    with ctx.session() as session:
        query = select(
            Job,
            func.count(Roi.id).label("roi_count"),
            func.count(func.distinct(Roi.page_index)).label("saved_page_count"),
        ).outerjoin(Roi, Roi.job_id == Job.job_id)

        conditions = []
        if employee_id.strip():
            conditions.append(Job.employee_id == sanitize_token(employee_id, "employee"))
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


def update_job(ctx: AppContext, job_id: str, **fields: Any) -> None:
    """Update job fields."""
    if not fields:
        return
    fields["updated_at"] = dt.datetime.now()
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        return
    with ctx.session() as session:
        job = session.get(Job, job_id)
        if job:
            for key, value in fields.items():
                setattr(job, key, value)
            session.commit()
