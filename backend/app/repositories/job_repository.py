"""Job repository - data access layer for jobs."""
from __future__ import annotations

from typing import Any

from ..core.utils import now_iso, sanitize_token
from ..models.schemas import AppContext


def create_job_from_upload(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
) -> str:
    """Create a new job from PDF upload."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise RuntimeError("PyMuPDF is required. Install pymupdf before running the service.")

    employee_id = sanitize_token(employee_id, "employee")
    if not payload:
        raise ValueError("Uploaded PDF is empty.")

    job_id = ctx.build_job_id()
    created_at = now_iso()
    root = ctx.job_root(employee_id, created_at, job_id)

    from ..core.utils import ensure_dir
    for key in ctx.dirs.values():
        ensure_dir(root / key)

    source_pdf_name = sanitize_token(filename.rsplit(".", 1)[0], "source") + ".pdf"
    source_pdf_path = root / ctx.dirs["input"] / ctx.config["storage"]["source_pdf_name"]
    source_pdf_path.write_bytes(payload)

    with fitz.open(source_pdf_path) as doc:
        page_count = doc.page_count

    with ctx.connect() as conn:
        conn.execute(
            """
            INSERT INTO cabinet_extra.jobs (
                job_id, employee_id, source_pdf_name, source_pdf_path, created_at, updated_at,
                status, page_count, pipeline_mode, preview_dpi, export_dpi,
                project_number, cabinet_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                employee_id,
                source_pdf_name,
                str(source_pdf_path),
                created_at,
                created_at,
                "uploaded",
                page_count,
                ctx.pipeline_mode,
                ctx.preview_dpi,
                ctx.export_dpi,
                project_number.strip(),
                cabinet_name.strip(),
            ),
        )
    return job_id


def get_job(ctx: AppContext, job_id: str) -> dict[str, Any] | None:
    """Get job by ID."""
    with ctx.connect() as conn:
        row = conn.execute("SELECT * FROM cabinet_extra.jobs WHERE job_id = ?", (job_id,)).fetchone()
    return row


def list_jobs(
    ctx: AppContext,
    employee_id: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
) -> list[dict[str, Any]]:
    """List jobs with optional filters."""
    query = """
        SELECT
            j.*,
            COUNT(r.id) AS roi_count,
            COUNT(DISTINCT r.page_index) AS saved_page_count
        FROM cabinet_extra.jobs j
        LEFT JOIN cabinet_extra.rois r ON r.job_id = j.job_id
    """
    where_clauses: list[str] = []
    args: list[Any] = []

    if employee_id.strip():
        where_clauses.append("j.employee_id = ?")
        args.append(sanitize_token(employee_id, "employee"))

    normalized_status = status.strip().lower()
    if normalized_status:
        where_clauses.append("j.status = ?")
        args.append(normalized_status)

    if date_from.strip():
        where_clauses.append("SUBSTRING(j.created_at FROM 1 FOR 10) >= ?")
        args.append(date_from.strip())

    if date_to.strip():
        where_clauses.append("SUBSTRING(j.created_at FROM 1 FOR 10) <= ?")
        args.append(date_to.strip())

    if where_clauses:
        query += " WHERE " + " AND ".join(where_clauses)

    query += " GROUP BY j.job_id, j.employee_id, j.source_pdf_name, j.source_pdf_path, j.created_at, j.updated_at, j.status, j.page_count, j.pipeline_mode, j.manifest_path, j.slot_summary_path, j.component_summary_path, j.ocr_summary_path, j.excel_path, j.error_message, j.preview_dpi, j.export_dpi, j.project_number, j.cabinet_name ORDER BY j.created_at DESC "

    with ctx.connect() as conn:
        rows = conn.execute(query, args).fetchall()
    return rows


def update_job(ctx: AppContext, job_id: str, **fields: Any) -> None:
    """Update job fields."""
    if not fields:
        return
    fields["updated_at"] = now_iso()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    args = list(fields.values()) + [job_id]
    with ctx.connect() as conn:
        conn.execute(f"UPDATE cabinet_extra.jobs SET {assignments} WHERE job_id = ?", args)
