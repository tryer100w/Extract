"""Job routes - API endpoints for job management."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse

from ..models.schemas import AppContext
from ..repositories import create_job_from_upload, get_job, list_jobs
from ..services.pipeline_service import process_job_pipeline

router = APIRouter(prefix="/jobs", tags=["jobs"])


def get_ctx(request: Request) -> AppContext:
    """Get app context from request."""
    return request.app.state.ctx


@router.post("", response_model=dict)
async def create_job(
    request: Request,
    background_tasks: BackgroundTasks,
    employee_id: str = Form(...),
    pdf_file: UploadFile = File(...),
    project_number: str = Form(""),
    cabinet_name: str = Form(""),
):
    """Create a new job from PDF upload."""
    ctx = get_ctx(request)
    payload = await pdf_file.read()
    
    if not employee_id.strip():
        raise HTTPException(status_code=400, detail="employee_id is required.")
    if not pdf_file.filename or not pdf_file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file.")
    
    try:
        job_id = create_job_from_upload(
            ctx,
            employee_id,
            pdf_file.filename,
            payload,
            project_number=project_number,
            cabinet_name=cabinet_name,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    
    # Start pipeline processing in background
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    
    return {"job_id": job_id, "status": "created"}


@router.get("", response_model=list)
async def list_all_jobs(
    request: Request,
    employee_id: str = "",
    status: str = "",
    date_from: str = "",
    date_to: str = "",
):
    """List all jobs with optional filters."""
    ctx = get_ctx(request)
    jobs = list_jobs(ctx, employee_id, status, date_from, date_to)
    return [dict(job) for job in jobs]


@router.get("/{job_id}", response_model=dict)
async def get_job_detail(request: Request, job_id: str):
    """Get job details."""
    ctx = get_ctx(request)
    job = get_job(ctx, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return dict(job)


@router.post("/{job_id}/process", response_model=dict)
async def process_job(request: Request, job_id: str, background_tasks: BackgroundTasks):
    """Manually trigger job processing."""
    ctx = get_ctx(request)
    job = get_job(ctx, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    return {"job_id": job_id, "status": "processing"}
