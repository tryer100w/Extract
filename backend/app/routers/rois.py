"""ROI routes - API endpoints for ROI management."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app.core.exceptions import NotFoundError

from ..models.schemas import AppContext
from ..services.roi_service import (
    get_job_result,
    get_page_rois,
    get_slot_review_payload,
    render_preview_for_page,
    save_page_rois,
    save_slot_review,
)
from ..repositories import get_job

router = APIRouter(prefix="/api/jobs", tags=["rois"])


def get_ctx(request: Request) -> AppContext:
    """Get app context from request."""
    return request.app.state.ctx


@router.get(
    "/{job_id}/pages/{page_index}/preview",
    summary="获取页面预览图",
    response_description="返回页面预览图片",
    responses={404: {"description": "任务或预览图片未找到"}},
)
async def get_page_preview(request: Request, job_id: str, page_index: int):
    """Get preview image for a page."""
    ctx = get_ctx(request)
    job_row = get_job(ctx, job_id)
    if job_row is None:
        raise NotFoundError(message="Job not found.")
    
    meta = render_preview_for_page(ctx, job_row, page_index)
    
    from ..core.utils import resolve_db_path
    image_path = resolve_db_path(ctx.storage_root, meta["image_path"])
    if not image_path.exists():
        raise NotFoundError(message="Preview image not found.")
    
    return FileResponse(str(image_path))


@router.get(
    "/{job_id}/pages/{page_index}/rois",
    summary="获取页面ROI数据",
    response_description="返回页面的ROI标注数据列表",
    responses={404: {"description": "任务未找到"}},
)
async def get_rois(request: Request, job_id: str, page_index: int):
    """Get ROIs for a page."""
    ctx = get_ctx(request)
    rois = get_page_rois(ctx, job_id, page_index)
    return {"job_id": job_id, "page_index": page_index, "rois": rois}


@router.post(
    "/{job_id}/pages/{page_index}/rois",
    summary="保存页面ROI数据",
    response_description="保存结果，包含保存的ROI数量",
    responses={404: {"description": "任务未找到"}},
)
async def save_rois(request: Request, job_id: str, page_index: int):
    """Save ROIs for a page."""
    ctx = get_ctx(request)
    payload = await request.json()
    rois = payload.get("rois", [])
    
    try:
        saved_count = save_page_rois(ctx, job_id, page_index, rois)
        return {
            "status": "ok",
            "job_id": job_id,
            "page_index": page_index,
            "saved_count": saved_count,
        }
    except ValueError as e:
        raise NotFoundError(message=str(e))


@router.get(
    "/{job_id}/result",
    summary="获取任务结果",
    response_description="返回任务的所有产物数据",
    responses={404: {"description": "任务未找到"}},
)
async def get_result(request: Request, job_id: str):
    """Get job result with all artifacts."""
    ctx = get_ctx(request)
    try:
        result = get_job_result(ctx, job_id)
        return result
    except ValueError as e:
        raise NotFoundError(message=str(e))


@router.get(
    "/{job_id}/slot-review",
    summary="获取仓位审核数据",
    response_description="返回仓位审核的完整数据",
    responses={404: {"description": "任务未找到"}},
)
async def get_slot_review(request: Request, job_id: str):
    """Get slot review payload."""
    ctx = get_ctx(request)
    try:
        payload = get_slot_review_payload(ctx, job_id)
        return payload
    except ValueError as e:
        raise NotFoundError(message=str(e))


@router.post(
    "/{job_id}/slot-review",
    summary="保存仓位审核结果",
    response_description="保存结果，包含修正后的文件路径",
    responses={404: {"description": "任务未找到"}},
)
async def save_slot_review_route(request: Request, job_id: str):
    """Save slot review results."""
    ctx = get_ctx(request)
    payload = await request.json()
    rois = payload.get("rois", [])
    decision = payload.get("decision", "corrected")
    
    try:
        corrected_path = save_slot_review(ctx, job_id, rois, decision)
        return {
            "status": "ok",
            "job_id": job_id,
            "corrected_path": str(corrected_path),
        }
    except ValueError as e:
        raise NotFoundError(message=str(e))


@router.get(
    "/{job_id}/artifacts/{artifact_path:path}",
    summary="获取任务产物文件",
    response_description="返回任务产物文件内容",
    responses={404: {"description": "任务或产物文件未找到"}},
)
async def get_artifact(request: Request, job_id: str, artifact_path: str):
    """Get artifact file."""
    ctx = get_ctx(request)
    job_row = get_job(ctx, job_id)
    if job_row is None:
        raise NotFoundError(message="Job not found.")
    
    from pathlib import Path
    artifact_full_path = ctx.resolve_job_root(job_row) / artifact_path
    if not artifact_full_path.exists():
        raise NotFoundError(message="Artifact not found.")
    
    return FileResponse(str(artifact_full_path))
