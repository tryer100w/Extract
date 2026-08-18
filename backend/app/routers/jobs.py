"""任务路由 - 仅负责 HTTP 层，业务逻辑统一由 service 层处理.

所有路由入口都已是 `async def`，且内部对同步 service 的调用统一通过
`*_async` 包装（asyncio.to_thread），避免同步 DB / 文件 IO 阻塞事件循环。
"""
import asyncio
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
from app.services.jobs import service as job_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _resolve_style_color(raw_style: str) -> str:
    """把用户上传的 style 基色开关映射成 jobs.style 基色枚举.

    合法输入: '白底' / '白字'.
    非法输入(包括空串): 默认 '白底' → '白底黑字'.

    说明: 这里只决定基色(用户选择的底色系列),具体是否翻成红字由下游 LLM
    三角+R 检测结果决定,见 component_review.resolve_final_style.
    """
    if raw_style == "白字":
        return "黑底白字"
    return "白底黑字"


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
    result = await job_service.list_jobs_view_async(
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
    style: str = Form(""),
    pdf_file: UploadFile = File(...),
):
    payload = await pdf_file.read()
    ctx = request.app.state.ctx
    # 用户上传的 style 是基色开关（白底 / 白字），映射成基色枚举后透传给 service
    style_color = _resolve_style_color(style)
    result = await job_service.create_job_async(
        ctx,
        employee_id=employee_id,
        filename=pdf_file.filename or "source.pdf",
        payload=payload,
        project_number=project_number,
        cabinet_name=cabinet_name,
        style=style_color,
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
    result = await job_service.get_job_view_async(ctx, job_id)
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
    result = await job_service.upload_pdf_async(ctx, job_id, content)
    return ok(**result)


@router.post(
    "/{job_id}/process",
    summary="启动任务管道处理",
    response_description="返回处理已启动的状态信息",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def process_job(request: Request, job_id: str, background_tasks: BackgroundTasks):
    """通过管道处理任务（仓位检测、OCR、元件检测、融合）.

    同步 service 启动逻辑（ensure_job_exists）放到线程池内执行，
    避免同步 DB 查询阻塞事件循环；后台 pipeline 任务仍由 BackgroundTask 调度。
    """
    ctx = request.app.state.ctx
    await asyncio.to_thread(job_service.ensure_job_exists, ctx, job_id)
    job_service.start_pipeline(ctx, job_id, background_tasks)
    return ok(data={"status": "processing", "job_id": job_id})


@router.get(
    "/{job_id}/artifacts/{artifact_type}/{filename}",
    summary="获取任务产物文件",
    response_description="返回请求的产物文件内容",
    responses={404: {"description": "任务或产物不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_artifact(request: Request, job_id: str, artifact_type: str, filename: str):
    ctx = request.app.state.ctx
    file_path = await job_service.get_artifact_path_async(
        ctx, job_id, artifact_type, filename
    )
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
    result = await job_service.get_component_review_data_async(ctx, job_id)
    return ok(**result)


@router.get(
    "/{job_id}/slot-review",
    summary="获取仓位审核数据",
    response_description="返回仓位审核页所需的任务信息和 ROI/Slot 列表",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_slot_review(request: Request, job_id: str):
    """获取仓位审核数据（任务信息 + 检测到的仓位列表）."""
    ctx = request.app.state.ctx
    result = await job_service.get_slot_review_view_async(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/slot-review",
    summary="保存仓位审核结果",
    response_description="返回保存后的 corrected_slot_summary.json 路径",
    responses={404: {"description": "任务不存在"}, 400: {"description": "请求参数错误"}, 500: {"description": "服务器内部错误"}},
)
async def save_slot_review(request: Request, job_id: str):
    """保存仓位审核数据（用户编辑后的 ROI/Slot 列表）."""
    payload = await request.json()
    rois = payload.get("rois", [])
    decision = payload.get("decision", "corrected")
    ctx = request.app.state.ctx
    result = await job_service.save_slot_review_view_async(
        ctx, job_id, rois, decision
    )
    return ok(**result)


@router.post(
    "/{job_id}/component-review",
    summary="保存元件审核结果",
    response_description="返回保存后的状态和路径",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def save_component_review(request: Request, job_id: str):
    """保存元件审核数据（用户编辑后的元件信息）.

    payload 字段:
      - rois: 用户编辑后的 rois（必填）
      - overwrite_mapping: 是否把编辑后的 line1-line4 覆盖到 component_mappings 表,
        默认 False（不覆盖）。
    """
    payload = await request.json()
    rois = payload.get("rois", [])
    overwrite_mapping = bool(payload.get("overwrite_mapping", False))
    target_mapping_keys = payload.get("target_mapping_keys") or None
    if target_mapping_keys is not None and not isinstance(target_mapping_keys, list):
        target_mapping_keys = None
    ctx = request.app.state.ctx
    result = await job_service.save_component_review_async(
        ctx, job_id, rois, overwrite_mapping, target_mapping_keys
    )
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
    result = await job_service.get_slot_result_data_async(ctx, job_id)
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
    result = await job_service.get_component_result_data_async(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/detect-slot",
    summary="检测单个仓位元件",
    response_description="同步返回检测结果(不走 MQ)",
    responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}},
)
async def detect_single_slot(request: Request, job_id: str):
    """检测单个仓位的元件.

    单仓位检测固定走同步路径,不经过 MQ(批量检测仍走 MQ)。
    同步 service 调用通过 asyncio.to_thread 丢到默认线程池执行,
    避免豆包 API 同步 HTTP 调用阻塞 FastAPI 事件循环,
    进而阻塞同一 worker 内的其它 HTTP 请求(如查询历史任务)。
    """
    payload = await request.json()
    roi_index = payload.get("roi_index", 0)
    slot_index = payload.get("slot_index", 0)
    ctx = request.app.state.ctx
    result = await asyncio.to_thread(
        job_service.detect_single_slot,
        ctx, job_id, roi_index, slot_index,
    )
    return ok(**result)


@router.post(
    "/{job_id}/detect-slots",
    summary="批量检测多个仓位元件",
    response_description="MQ 启用时返回 task_id 数组,否则返回同步结果",
    responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}},
)
async def detect_multiple_slots(request: Request, job_id: str):
    """批量检测多个仓位的元件.

    MQ 路径: 每个 slot 独立入队,返回 task_id 数组.
    同步路径: 沿用 ThreadPoolExecutor 并行执行（async def，内部已异步化）。
    """
    payload = await request.json()
    slots_to_detect = payload.get("slots", [])
    batch_size = payload.get("batch_size", 4)
    ctx = request.app.state.ctx
    if await asyncio.to_thread(job_service._is_mq_enabled, ctx):
        try:
            results = await job_service.enqueue_component_detect_batch(ctx, job_id, slots_to_detect)
            return ok(data={"mode": "queued", "tasks": results})
        except Exception as exc:
            logger.warning(
                "[detect-slots] MQ 入队失败, 回退同步路径: %s", exc
            )
            result = await job_service.detect_multiple_slots(
                ctx, job_id, slots_to_detect, batch_size
            )
            return ok(**result)
    result = await job_service.detect_multiple_slots(ctx, job_id, slots_to_detect, batch_size)
    return ok(**result)


@router.get(
    "/{job_id}/detect-tasks/{task_id}",
    summary="查询元件检测任务状态",
    response_description="返回 task_id 的当前状态/结果/错误",
    responses={404: {"description": "检测任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_component_detect_task(request: Request, job_id: str, task_id: str):
    """按 task_id 查询检测任务状态(MQ 路径下前端轮询使用)."""
    ctx = request.app.state.ctx
    result = await job_service.get_component_detect_task_async(ctx, job_id, task_id)
    return ok(data=result)


@router.post(
    "/{job_id}/detect-tasks/{task_id}/cancel",
    summary="取消元件检测任务",
    response_description="把任务标记为 cancelled(若已进入 succeeded/failed 则直接返回当前状态)",
    responses={404: {"description": "检测任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def cancel_component_detect_task(request: Request, job_id: str, task_id: str):
    """可选能力: 取消一个尚未结束的检测任务."""
    ctx = request.app.state.ctx
    result = await job_service.cancel_component_detect_task_async(ctx, job_id, task_id)
    return ok(data=result)


@router.get(
    "/{job_id}/review-status",
    summary="获取任务审核状态（仓位 reviewed + jobs.component_reviewed）",
    response_description="返回 {component_reviewed, slots, unreviewed_count, total_slot_count}",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def get_review_status(request: Request, job_id: str):
    """审核状态聚合接口：供前端"确认并导出"前检查是否存在未确认仓位。

    slots 形如 [{slot_id, reviewed}, ...]，前端用它与 componentData.rois 对齐展示。
    """
    ctx = request.app.state.ctx
    result = await job_service.get_review_status_async(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/slot-review/confirm",
    summary="一键确认仓位审核完成",
    response_description="把该 job 全部 corrected slot 的 reviewed 置 true,返回更新条数",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def confirm_slot_review(request: Request, job_id: str):
    """仓位审核页一键确认完成。

    仅作用于 version='corrected' 的 slot 行，decision 行不受影响。
    幂等：未审核仓位会被全部标记为 reviewed，已 reviewed 的不会被再次修改。
    """
    ctx = request.app.state.ctx
    result = await job_service.confirm_slot_review_async(ctx, job_id)
    return ok(**result)


@router.post(
    "/{job_id}/slot-review/{slot_id}/confirm",
    summary="单个仓位确认审核完成",
    response_description="把单个 slot(version='corrected')的 reviewed 置 true;幂等",
    responses={
        400: {"description": "slot_id 缺失或格式错误"},
        404: {"description": "任务或仓位不存在"},
        500: {"description": "服务器内部错误"},
    },
)
async def confirm_single_slot_review(
    request: Request, job_id: str, slot_id: str
):
    """单个仓位确认审核完成。

    仅作用于 version='corrected' 的对应 slot 行，幂等。
    slot_id 形如 'page_001_roi_001_slot_001'，与 componentData.rois[].slots[].slot_id 对齐。
    """
    ctx = request.app.state.ctx
    result = await job_service.confirm_single_slot_review_async(
        ctx, job_id, slot_id
    )
    return ok(**result)


@router.post(
    "/{job_id}/component-review/confirm",
    summary="一键确认元件审核完成",
    response_description="把 jobs.component_reviewed 置 true",
    responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}},
)
async def confirm_component_review(request: Request, job_id: str):
    """元件审核页一键确认完成：仅置 component_reviewed=true，不影响 slot 的 reviewed。

    幂等：重复调用只会把已 true 的字段保持 true。
    """
    ctx = request.app.state.ctx
    result = await job_service.confirm_component_review_async(ctx, job_id)
    return ok(**result)