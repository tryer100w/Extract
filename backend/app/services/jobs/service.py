"""Job service - business logic for job-related operations.

2026-08 重构：MQ 任务编排（enqueue_component_detect_* / get_component_detect_task /
cancel_component_detect_task）已抽到 ``app.services.jobs.tasks``，本模块 re-export
以保持 ``from app.services.job_service import ...`` 调用方零改动。

本模块保留：
  - CRUD: create_job / upload_pdf / start_pipeline / ensure_job_exists / get_job_row
  - 视图组装: list_jobs_view / get_job_view / get_slot_review_view / save_slot_review_view
  - 审核数据: get_component_review_data / save_component_review
  - 检测结果读取: get_slot_result_data / get_component_result_data
  - 工具: validate_pdf / _format_dt / _format_job_view
  - 全部异步包装（*_async）

异步包装：所有 HTTP 路由直接调用的同步函数都额外提供 `xxx_async` 包装，
内部用 `await asyncio.to_thread(xxx, ...)` 让出事件循环。pipeline_service /
mq_consumer / BackgroundTasks 仍直接调用同步版本，不做修改。
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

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
from app.services.roi_service import (
    get_slot_review_payload,
    save_slot_review,
)
from app.services.slot_detection import (
    get_slot_result_data,
    get_component_result_data,
    detect_single_slot,
    detect_multiple_slots,
)

logger = get_logger(__name__)


# Re-export MQ 任务编排函数（2026-08 重构：原 service.py 现抽到 jobs/tasks.py），
# 保持 ``from app.services.job_service import enqueue_component_detect_single`` 旧路径可用。
from app.services.jobs.tasks import (  # noqa: E402,F401  (re-export)
    _is_mq_enabled,
    _check_job_exists,
    cancel_component_detect_task,
    cancel_component_detect_task_async,
    enqueue_component_detect_batch,
    enqueue_component_detect_single,
    get_component_detect_task,
    get_component_detect_task_async,
)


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
        "style": job_row.get("style") or "白底黑字",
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


def get_slot_review_view(ctx: AppContext, job_id: str) -> dict:
    """返回仓位审核页数据 {job, rois}."""
    try:
        payload = get_slot_review_payload(ctx, job_id)
        # 格式化任务字段（与 _format_job_view 一致）
        if "job" in payload:
            payload["job"] = _format_job_view(payload["job"])
        return {"data": payload}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_slot_review_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def save_slot_review_view(ctx: AppContext, job_id: str, rois: list, decision: str) -> dict:
    """保存仓位审核结果（用户编辑后的 ROI/Slot 列表）."""
    try:
        corrected_path = save_slot_review(ctx, job_id, rois, decision)
        return {"data": {"slot_summary_path": str(corrected_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service save_slot_review_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def create_job(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
    style: str = "白底黑字",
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

        # 防御性归一: 非法 style 视为默认基色,避免 repo 抛 CHECK 违规
        normalized_style = style if style in ("白底黑字", "黑底白字") else "白底黑字"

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
                style=normalized_style,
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


# ---------------------------------------------------------------------------
# 异步包装层（HTTP 路由使用，后台调用方保持同步调用不变）
# ---------------------------------------------------------------------------
# 路由入口已经在 event loop 中，需通过 asyncio.to_thread 让出事件循环，
# 避免同步 DB / 文件 IO 阻塞同 worker 内的其它请求。同步函数本体不变，
# 只是额外暴露 *_async 入口让 routers 直接 await。

async def list_jobs_view_async(
    ctx: AppContext,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    return await asyncio.to_thread(
        list_jobs_view,
        ctx,
        employee_id=employee_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )


async def get_job_view_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_job_view, ctx, job_id)


async def get_slot_review_view_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_slot_review_view, ctx, job_id)


async def save_slot_review_view_async(
    ctx: AppContext, job_id: str, rois: list, decision: str
) -> dict:
    return await asyncio.to_thread(save_slot_review_view, ctx, job_id, rois, decision)


async def create_job_async(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
    style: str = "白底黑字",
) -> dict:
    return await asyncio.to_thread(
        create_job,
        ctx,
        employee_id=employee_id,
        filename=filename,
        payload=payload,
        project_number=project_number,
        cabinet_name=cabinet_name,
        style=style,
    )


async def upload_pdf_async(ctx: AppContext, job_id: str, content: bytes) -> dict:
    return await asyncio.to_thread(upload_pdf, ctx, job_id, content)


async def get_artifact_path_async(
    ctx: AppContext, job_id: str, artifact_type: str, filename: str
) -> Path:
    return await asyncio.to_thread(
        get_artifact_path, ctx, job_id, artifact_type, filename
    )


# 注意：get_component_detect_task_async / cancel_component_detect_task_async 已迁到
# app.services.jobs.tasks（顶部 re-export 暴露），不再在此处定义，避免重定义冲突。


async def get_job_row_async(ctx: AppContext, job_id: str) -> Optional[dict]:
    return await asyncio.to_thread(get_job_row, ctx, job_id)


async def get_component_review_data_async(ctx: AppContext, job_id: str) -> dict:
    """元件审核数据查询（来自 component_review 模块 re-export）."""
    return await asyncio.to_thread(get_component_review_data, ctx, job_id)


async def save_component_review_async(
    ctx: AppContext, job_id: str, rois: list
) -> dict:
    return await asyncio.to_thread(save_component_review, ctx, job_id, rois)


async def get_slot_result_data_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_slot_result_data, ctx, job_id)


async def get_component_result_data_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_component_result_data, ctx, job_id)
