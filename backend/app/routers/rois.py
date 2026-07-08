"""ROI routes - API endpoints for ROI management."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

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


@router.get("/{job_id}/pages/{page_index}/preview")
async def get_page_preview(request: Request, job_id: str, page_index: int):
    """Get preview image for a page."""
    ctx = get_ctx(request)
    job_row = get_job(ctx, job_id)
    if job_row is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    
    meta = render_preview_for_page(ctx, job_row, page_index)
    
    from ..core.utils import resolve_db_path
    image_path = resolve_db_path(ctx.storage_root, meta["image_path"])
    if not image_path.exists():
        raise HTTPException(status_code=404, detail="Preview image not found.")
    
    return FileResponse(str(image_path))


@router.get("/{job_id}/pages/{page_index}/rois")
async def get_rois(request: Request, job_id: str, page_index: int):
    """Get ROIs for a page."""
    ctx = get_ctx(request)
    rois = get_page_rois(ctx, job_id, page_index)
    return {"job_id": job_id, "page_index": page_index, "rois": rois}


@router.post("/{job_id}/pages/{page_index}/rois")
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
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{job_id}/result")
async def get_result(request: Request, job_id: str):
    """Get job result with all artifacts."""
    ctx = get_ctx(request)
    try:
        result = get_job_result(ctx, job_id)
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{job_id}/slot-review")
async def get_slot_review(request: Request, job_id: str):
    """Get slot review payload."""
    ctx = get_ctx(request)
    try:
        payload = get_slot_review_payload(ctx, job_id)
        return payload
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{job_id}/slot-review")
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
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{job_id}/artifacts/{artifact_path:path}")
async def get_artifact(request: Request, job_id: str, artifact_path: str):
    """Get artifact file."""
    ctx = get_ctx(request)
    job_row = get_job(ctx, job_id)
    if job_row is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    
    from pathlib import Path
    artifact_full_path = ctx.resolve_job_root(job_row) / artifact_path
    if not artifact_full_path.exists():
        raise HTTPException(status_code=404, detail="Artifact not found.")
    
    return FileResponse(str(artifact_full_path))
