"""ROI routes - API endpoints for ROI management.

所有路由入口都已是 `async def`，且内部对同步 service 的调用统一通过
`*_async` 包装（asyncio.to_thread），避免同步 DB / 文件 IO / PyMuPDF 渲染
阻塞事件循环。
"""
# 注: 不使用 ``from __future__ import annotations``。
# routers 中的 Body(...) 默认值依赖 Pydantic 在模块加载时立即解析 schema,
# 关闭 PEP563 后能让 ``payload: SaveRoisRequest = Body(...)`` 的 default
# 类对象被 FastAPI 正确注册到 OpenAPI, 不会变成不可解析的 ForwardRef。

import asyncio

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse

from app.core.context import AppContext
from app.core.exceptions import NotFoundError
from app.core.response import ok
from app.schemas import (
    SaveRoisRequest,
    SaveRotationRequest,
    SaveSlotReviewRequest,
)
from app.services.roi import (
    get_page_rois_async,
    save_page_rois_async,
    save_slot_review_async,
)
from app.services.roi.preview import render_preview_for_page_async
from app.services.roi.query import (
    get_annotate_rotation_async,
    get_job_result_async,
    get_slot_review_payload_async,
)
from app.services.jobs.service import get_job_row_async
from app.services.roi.save import save_annotate_rotation_async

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
    job_row = await get_job_row_async(ctx, job_id)
    if job_row is None:
        raise NotFoundError(message="Job not found.")

    meta = await render_preview_for_page_async(ctx, job_row, page_index)

    from app.utils.file_utils import resolve_db_path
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
    rois = await get_page_rois_async(ctx, job_id, page_index)
    return ok(data={"job_id": job_id, "page_index": page_index, "rois": rois})


@router.post(
    "/{job_id}/pages/{page_index}/rois",
    summary="保存页面ROI数据",
    response_description="保存结果，包含保存的ROI数量",
    responses={404: {"description": "任务未找到"}},
)
async def save_rois(
    request: Request,
    job_id: str,
    page_index: int,
    payload: SaveRoisRequest = Body(...),
):
    """Save ROIs for a page."""
    ctx = get_ctx(request)
    saved_count = await save_page_rois_async(ctx, job_id, page_index, payload.rois)
    return ok(data={
        "status": "ok",
        "job_id": job_id,
        "page_index": page_index,
        "saved_count": saved_count,
    })


@router.get(
    "/{job_id}/rotation",
    summary="获取标注旋转角度",
    response_description="返回标注页旋转角度（0-3，表示 0/90/180/270 度）",
)
async def get_rotation(request: Request, job_id: str):
    """Get annotated page rotation angle."""
    ctx = get_ctx(request)
    rotation = await get_annotate_rotation_async(ctx, job_id)
    return ok(data={"job_id": job_id, "rotation": rotation})


@router.put(
    "/{job_id}/rotation",
    summary="保存标注旋转角度",
    response_description="保存标注页旋转角度（0-3，表示 0/90/180/270 度）",
)
async def save_rotation(
    request: Request,
    job_id: str,
    payload: SaveRotationRequest = Body(...),
):
    """Save annotated page rotation angle."""
    ctx = get_ctx(request)
    # SaveRotationRequest 已在 schema 层校验 rotation ∈ [0, 3]
    await save_annotate_rotation_async(ctx, job_id, payload.rotation)
    return ok(data={"job_id": job_id, "rotation": payload.rotation})


@router.get(
    "/{job_id}/result",
    summary="获取任务结果",
    response_description="返回任务的所有产物数据",
    responses={404: {"description": "任务未找到"}},
)
async def get_result(request: Request, job_id: str):
    """Get job result with all artifacts."""
    ctx = get_ctx(request)
    result = await get_job_result_async(ctx, job_id)
    return ok(data=result)


@router.get(
    "/{job_id}/slot-review",
    summary="获取仓位审核数据",
    response_description="返回仓位审核的完整数据",
    responses={404: {"description": "任务未找到"}},
)
async def get_slot_review(request: Request, job_id: str):
    """Get slot review payload."""
    ctx = get_ctx(request)
    payload = await get_slot_review_payload_async(ctx, job_id)
    return ok(data=payload)


@router.post(
    "/{job_id}/slot-review",
    summary="保存仓位审核结果",
    response_description="保存结果，包含修正后的文件路径",
    responses={404: {"description": "任务未找到"}},
)
async def save_slot_review_route(
    request: Request,
    job_id: str,
    payload: SaveSlotReviewRequest = Body(...),
):
    """Save slot review results."""
    ctx = get_ctx(request)
    corrected_path = await save_slot_review_async(
        ctx, job_id, payload.rois, payload.decision
    )
    return ok(data={
        "status": "ok",
        "job_id": job_id,
        "corrected_path": str(corrected_path),
    })


@router.get(
    "/{job_id}/artifacts/{artifact_path:path}",
    summary="获取任务产物文件",
    response_description="返回任务产物文件内容",
    responses={404: {"description": "任务或产物文件未找到"}},
)
async def get_artifact(request: Request, job_id: str, artifact_path: str):
    """Get artifact file."""
    ctx = get_ctx(request)
    job_row = await get_job_row_async(ctx, job_id)
    if job_row is None:
        raise NotFoundError(message="Job not found.")

    from pathlib import Path
    artifact_full_path = ctx.resolve_job_root(job_row) / artifact_path
    if not artifact_full_path.exists():
        raise NotFoundError(message="Artifact not found.")

    return FileResponse(str(artifact_full_path))