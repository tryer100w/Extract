"""Job service - business logic for job-related operations.

本模块保留 CRUD / 视图组装 / 流程编排核心职责，并对拆分出的子模块公共函数做 re-export
（get_component_review_data / save_component_review / get_slot_result_data /
get_component_result_data / detect_single_slot / detect_multiple_slots），
保证 routers 中 `job_service.xxx(...)` 式调用不受影响。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.utils import ensure_dir, sanitize_token
from app.repositories import (
    create_job as repo_create_job,
    get_job,
    list_jobs,
)
from app.services.component_match import resolve_job_dir
from app.services.component_review import (
    get_component_review_data,
    save_component_review,
)
from app.services.slot_detection import (
    get_slot_result_data,
    get_component_result_data,
    detect_single_slot,
    detect_multiple_slots,
)

logger = get_logger(__name__)


def _format_dt(val):
    """将datetime对象转为ISO格式字符串."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def validate_pdf(payload: bytes) -> int:
    """验证 PDF 是否有效，返回 page_count."""
    if not payload:
        raise BadRequestError(message="上传的 PDF 为空")

    try:
        import fitz
        with fitz.open(stream=payload, filetype="pdf") as doc:
            page_count = doc.page_count
            if page_count < 1:
                raise BadRequestError(message="PDF 没有页面")
            return page_count
    except (BadRequestError, NotFoundError, DatabaseError):
        raise
    except Exception as exc:
        raise BadRequestError(message=f"无效的 PDF 文件: {exc}")


def _format_job_view(job_row: dict) -> dict:
    """格式化单个 job 行数据为前端展示格式."""
    return {
        "job_id": job_row.get("job_id"),
        "employee_id": job_row.get("employee_id"),
        "source_pdf_name": job_row.get("source_pdf_name"),
        "status": job_row.get("status"),
        "created_at": _format_dt(job_row.get("created_at")),
        "updated_at": _format_dt(job_row.get("updated_at")),
        "page_count": job_row.get("page_count") or 0,
        "project_number": job_row.get("project_number") or "",
        "cabinet_name": job_row.get("cabinet_name") or "",
    }


def list_jobs_view(
    ctx: AppContext,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """返回前端展示格式的任务列表（含格式化时间）."""
    try:
        # 清洗查询参数（业务逻辑）
        employee_id = sanitize_token(employee_id, "") if employee_id else ""
        with ctx.session() as session:
            rows = list_jobs(
                session,
                employee_id=employee_id,
                status=status or "",
                date_from=start_date or "",
                date_to=end_date or "",
            )
        jobs = [_format_job_view(row) for row in rows]
        return {"data": jobs}
    except Exception as db_exc:
        logger.error(f"Service list_jobs_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_job_view(ctx: AppContext, job_id: str) -> dict:
    """返回前端展示格式的单个任务."""
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")
        return {"data": _format_job_view(row)}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_job_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def create_job(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
) -> dict:
    """创建新任务（上传 PDF），返回前端展示格式的任务数据."""
    page_count = validate_pdf(payload)

    try:
        employee_id = sanitize_token(employee_id, "employee")
        if not payload:
            raise BadRequestError(message="上传的 PDF 为空")

        job_id = ctx.build_job_id()
        created_at = datetime.now()
        root = ctx.job_root(employee_id, created_at.isoformat(), job_id)

        for key in ctx.dirs.values():
            ensure_dir(root / key)

        source_pdf_name = sanitize_token(filename.rsplit(".", 1)[0], "source") + ".pdf"
        source_pdf_path = root / ctx.dirs["input"] / ctx.config["storage"]["source_pdf_name"]
        source_pdf_path.write_bytes(payload)

        with ctx.session() as session:
            repo_create_job(
                session,
                job_id=job_id,
                employee_id=employee_id,
                source_pdf_name=source_pdf_name,
                source_pdf_path=str(source_pdf_path),
                page_count=page_count,
                status="uploaded",
                preview_dpi=120,
                export_dpi=450,
                project_number=(project_number or "").strip(),
                cabinet_name=(cabinet_name or "").strip(),
            )
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")
        return {"data": _format_job_view(row)}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service create_job failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def upload_pdf(ctx: AppContext, job_id: str, content: bytes) -> dict:
    """上传 PDF 到已有任务."""
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        job_dir = resolve_job_dir(Path(ctx.storage_root), row)
        file_path = job_dir / "input" / "source.pdf"
        file_path.parent.mkdir(parents=True, exist_ok=True)

        file_path.write_bytes(content)

        from app.repositories import update_job

        with ctx.session() as session:
            update_job(session, job_id, status="uploaded", source_pdf_path=str(file_path))

        return {"data": {"job_id": job_id, "status": "uploaded", "file_path": str(file_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service upload_pdf failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_artifact_path(ctx: AppContext, job_id: str, artifact_type: str, filename: str) -> Path:
    """获取任务产物文件路径，不存在时抛出 NotFoundError."""
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        job_dir = resolve_job_dir(Path(ctx.storage_root), row)
        file_path = job_dir / artifact_type / filename

        if not file_path.exists():
            raise NotFoundError(message="Artifact not found")

        return file_path
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_artifact_path failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def ensure_job_exists(ctx: AppContext, job_id: str) -> None:
    """确保任务存在，不存在则抛出 NotFoundError."""
    with ctx.session() as session:
        row = get_job(session, job_id)
    if not row:
        raise NotFoundError(message="任务不存在")


def start_pipeline(ctx: AppContext, job_id: str, background_tasks) -> None:
    """启动管道处理（后台任务）: 确保任务存在并调度管道."""
    ensure_job_exists(ctx, job_id)
    from app.services.pipeline_service import process_job_pipeline  # 延迟 import 避免循环
    background_tasks.add_task(process_job_pipeline, ctx, job_id)


def get_job_row(ctx: AppContext, job_id: str) -> Optional[dict]:
    """获取任务完整数据库行（未格式化），不存在时返回 None."""
    with ctx.session() as session:
        return get_job(session, job_id)
