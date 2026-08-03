"""任务路由 - 仅负责 HTTP 层，业务逻辑统一由 service 层处理."""
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    File,
    Form,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse

from app.core.logger import get_logger
from app.core.response import ok
from app.services import job_service
from app.services.pipeline_service import process_job_pipeline

logger = get_logger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get(
    "",
    summary="获取任务列表",
    response_description="返回任务列表",
    responses={400: {"description": "请求参数错误"}, 404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def list_jobs(
    request: Request,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    ctx = request.app.state.ctx
    result = job_service.list_jobs_view(
        ctx,
        employee_id=employee_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )
    return ok(**result)


@router.post(
    "",
    summary="创建新任务（上传PDF）",
    response_description="返回创建的任务信息",
    responses={400: {"description": "请求参数错误或PDF无效"}, 500: {"description": "服务器内部错误"}},
)
async def create_job(
    request: Request,
    employee_id: str = Form(...),
    project_number: str = Form(""),
    cabinet_name: str = Form(""),
    pdf_file: UploadFile = File(...),
):
    payload = await pdf_file.read()
    ctx = request.app.state.ctx
    result = job_service.create_job(
        ctx,
        employee_id=employee_id,
        filename=pdf_file.filename or "source.pdf",
        payload=payload,
        project_number=project_number,
        cabinet_name=cabinet_name,
    )
    return ok(**result)


@router.get(
    "/{job_id}",
    summary="获取任务详情",
    response_description="返回指定任务的详细信息",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_job(request: Request, job_id: str):
    ctx = request.app.state.ctx
    result = job_service.get_job_view(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/upload",
    summary="上传PDF文件",
    response_description="返回上传后的任务状态",
    responses={404: {"description": "任务不存在"}, 400: {"description": "文件上传失败"}, 500: {"description": "服务器内部错误"}},
)
async def upload_pdf(request: Request, job_id: str, file: UploadFile = File(...)):
    content = await file.read()
    ctx = request.app.state.ctx
    result = job_service.upload_pdf(ctx, job_id, content)
    return ok(**result)


@router.post(
    "/{job_id}/process",
    summary="启动任务管道处理",
    response_description="返回处理已启动的状态信息",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def process_job(request: Request, job_id: str, background_tasks: BackgroundTasks):
    """通过管道处理任务（仓位检测、OCR、元件检测、融合）."""
    ctx = request.app.state.ctx
    job_service.ensure_job_exists(ctx, job_id)
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    return ok(data={"status": "processing", "job_id": job_id})


@router.get(
    "/{job_id}/artifacts/{artifact_type}/{filename}",
    summary="获取任务产物文件",
    response_description="返回请求的产物文件内容",
    responses={404: {"description": "任务或产物不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_artifact(request: Request, job_id: str, artifact_type: str, filename: str):
    ctx = request.app.state.ctx
    file_path = job_service.get_artifact_path(ctx, job_id, artifact_type, filename)
    return FileResponse(file_path)


@router.get(
    "/{job_id}/component-review",
    summary="获取元件审核数据",
    response_description="返回元件检测和OCR合并的审核数据",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_component_review(request: Request, job_id: str):
    """获取元件审核数据（元件检测 + OCR 结果）."""
    ctx = request.app.state.ctx
    result = job_service.get_component_review_data(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/component-review",
    summary="保存元件审核结果",
    response_description="返回保存后的状态和路径",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def save_component_review(request: Request, job_id: str):
    """保存元件审核数据（用户编辑后的元件信息）."""
    payload = await request.json()
    rois = payload.get("rois", [])
    ctx = request.app.state.ctx
    result = job_service.save_component_review(ctx, job_id, rois)
    return ok(**result)


@router.get(
    "/{job_id}/slot-result",
    summary="获取仓位检测结果",
    response_description="返回仓位检测的历史数据",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_slot_result(request: Request, job_id: str):
    """获取仓位检测结果数据（历史视图）."""
    ctx = request.app.state.ctx
    result = job_service.get_slot_result_data(ctx, job_id)
    return ok(**result)


@router.get(
    "/{job_id}/component-result",
    summary="获取元件检测结果",
    response_description="返回元件检测的历史数据",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_component_result(request: Request, job_id: str):
    """获取元件检测结果数据（历史视图）."""
    ctx = request.app.state.ctx
    result = job_service.get_component_result_data(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/detect-slot",
    summary="检测单个仓位元件",
    response_description="返回指定仓位的元件检测结果",
    responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}},
)
async def detect_single_slot(request: Request, job_id: str):
    """检测单个仓位的元件."""
    payload = await request.json()
    roi_index = payload.get("roi_index", 0)
    slot_index = payload.get("slot_index", 0)
    ctx = request.app.state.ctx
    result = job_service.detect_single_slot(ctx, job_id, roi_index, slot_index)
    return ok(**result)


@router.post(
    "/{job_id}/detect-slots",
    summary="批量检测多个仓位元件",
    response_description="返回所有仓位的元件检测结果",
    responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}},
)
async def detect_multiple_slots(request: Request, job_id: str):
    """批量检测多个仓位的元件，使用线程池并行执行."""
    payload = await request.json()
    slots_to_detect = payload.get("slots", [])
    batch_size = payload.get("batch_size", 4)
    ctx = request.app.state.ctx
    result = await job_service.detect_multiple_slots(ctx, job_id, slots_to_detect, batch_size)
    return ok(**result)
