"""任务路由."""
import os
import asyncio
import json
from pathlib import Path
from datetime import datetime
from typing import List, Optional
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, UploadFile, File, Form, Request, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.logger import get_logger
from app.core.exceptions import NotFoundError, BadRequestError, BusinessError, DatabaseError
from app.core.response import ok

logger = get_logger(__name__)

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _get_storage_root(request: Request) -> Path:
    """从 AppContext 解析存储根目录（单一数据源）.

    使用 request.app.state.ctx.storage_root 确保使用与启动时
    （main.py:48）相同的绝对路径，而不是通过
    Path(__file__).parent.parent... 重新推导，因为当调用方在
    backend/app/routers/ 中时，该路径会浅一层.
    """
    return Path(request.app.state.ctx.storage_root)


class JobCreate(BaseModel):
    employee_id: str
    source_pdf_name: str

def _format_dt(val):
    """将datetime对象转为ISO格式字符串."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


class JobResponse(BaseModel):
    job_id: str
    employee_id: str
    source_pdf_name: str
    status: str
    created_at: str
    updated_at: str
    page_count: Optional[int] = 0
    project_number: Optional[str] = ""
    cabinet_name: Optional[str] = ""

@router.get("", summary="获取任务列表", response_description="返回任务列表", responses={400: {"description": "请求参数错误"}, 404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def list_jobs(
    request: Request,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None
):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            
            query = """
                SELECT job_id, employee_id, source_pdf_name, status,
                       created_at, updated_at, page_count, project_number, cabinet_name
                FROM cabinet_extra.jobs
                WHERE 1=1
            """
            params = []
            
            if employee_id:
                query += " AND employee_id = %s"
                params.append(employee_id)
            
            if status:
                query += " AND status = %s"
                params.append(status)
            
            if start_date:
                query += " AND created_at >= %s"
                params.append(f"{start_date}T00:00:00")
            
            if end_date:
                query += " AND created_at <= %s"
                params.append(f"{end_date}T23:59:59")
            
            query += " ORDER BY created_at DESC"
            
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
            jobs = []
            for row in rows:
                jobs.append({
                    "job_id": row["job_id"],
                    "employee_id": row["employee_id"],
                    "source_pdf_name": row["source_pdf_name"],
                    "status": row["status"],
                    "created_at": _format_dt(row["created_at"]),
                    "updated_at": _format_dt(row["updated_at"]),
                    "page_count": row["page_count"] or 0,
                    "project_number": row["project_number"] or "",
                    "cabinet_name": row["cabinet_name"] or ""
                })
            return ok(data=jobs)
    except Exception as db_exc:
        logger.error(f"API Database query failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")

@router.post("", summary="创建新任务（上传PDF）", response_description="返回创建的任务信息", responses={400: {"description": "请求参数错误或PDF无效"}, 500: {"description": "服务器内部错误"}})
async def create_job(
    request: Request,
    employee_id: str = Form(...),
    project_number: str = Form(""),
    cabinet_name: str = Form(""),
    pdf_file: UploadFile = File(...)
):
    payload = await pdf_file.read()
    if not payload:
        raise BadRequestError(message="上传的 PDF 为空")

    try:
        import fitz
        with fitz.open(stream=payload, filetype="pdf") as doc:
            page_count = doc.page_count
            if page_count < 1:
                raise BadRequestError(message="PDF 没有页面")
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        raise BadRequestError(message=f"无效的 PDF 文件: {exc}")

    job_id = f"job_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{os.urandom(4).hex()}"
    storage_root = _get_storage_root(request)
    job_dir = storage_root / employee_id / datetime.now().strftime("%Y-%m-%d") / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    # 保存 PDF 文件
    file_path = job_dir / "input" / "source.pdf"
    file_path.parent.mkdir(parents=True, exist_ok=True)

    with open(file_path, "wb") as f:
        f.write(payload)

    now_str = datetime.now().isoformat()
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO cabinet_extra.jobs
                (job_id, employee_id, source_pdf_name, status, created_at, updated_at,
                 page_count, project_number, cabinet_name, source_pdf_path,
                 preview_dpi, export_dpi)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING created_at, updated_at
            """, (job_id, employee_id, pdf_file.filename, "uploaded",
                  now_str, now_str, page_count,
                  project_number, cabinet_name, str(file_path),
                  120, 450))
            row = cur.fetchone()
            conn.commit()
            return ok(data={
                "job_id": job_id,
                "employee_id": employee_id,
                "source_pdf_name": pdf_file.filename,
                "status": "uploaded",
                "created_at": now_str,
                "updated_at": now_str,
                "page_count": page_count,
                "project_number": project_number,
                "cabinet_name": cabinet_name
            })
    except Exception as db_exc:
        logger.error(f"API Database insert failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")

@router.get("/{job_id}", summary="获取任务详情", response_description="返回指定任务的详细信息", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def get_job(request: Request, job_id: str):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT job_id, employee_id, source_pdf_name, status,
                       created_at, updated_at, page_count, project_number, cabinet_name
                FROM cabinet_extra.jobs WHERE job_id = %s
            """, (job_id,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError(message="任务不存在")
            return ok(data={
                "job_id": row["job_id"],
                "employee_id": row["employee_id"],
                "source_pdf_name": row["source_pdf_name"],
                "status": row["status"],
                "created_at": _format_dt(row["created_at"]),
                "updated_at": _format_dt(row["updated_at"]),
                "page_count": row["page_count"] or 0,
                "project_number": row["project_number"] or "",
                "cabinet_name": row["cabinet_name"] or ""
            })
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"API Database query failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")

@router.post("/{job_id}/upload", summary="上传PDF文件", response_description="返回上传后的任务状态", responses={404: {"description": "任务不存在"}, 400: {"description": "文件上传失败"}, 500: {"description": "服务器内部错误"}})
async def upload_pdf(request: Request, job_id: str, file: UploadFile = File(...)):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError(message="任务不存在")

            employee_id = row["employee_id"]
            storage_root = _get_storage_root(request)
            job_dir = storage_root / employee_id / datetime.now().strftime("%Y-%m-%d") / job_id
            job_dir.mkdir(parents=True, exist_ok=True)

            file_path = job_dir / "input" / "source.pdf"
            file_path.parent.mkdir(parents=True, exist_ok=True)
            
            with open(file_path, "wb") as f:
                content = await file.read()
                f.write(content)
            
            cur.execute("""
                UPDATE cabinet_extra.jobs 
                SET status = 'uploaded', source_pdf_path = %s, updated_at = %s
                WHERE job_id = %s
            """, (str(file_path), datetime.now(), job_id))
            conn.commit()
            
            return ok(data={"job_id": job_id, "status": "uploaded", "file_path": str(file_path)})
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"API Database error: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


@router.post("/{job_id}/process", summary="启动任务管道处理", response_description="返回处理已启动的状态信息", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def process_job(request: Request, job_id: str, background_tasks: BackgroundTasks):
    """通过管道处理任务（仓位检测、OCR、元件检测、融合）."""
    from ..services.pipeline_service import process_job_pipeline
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError(message="任务不存在")
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"API Database error: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")
    
    ctx = request.app.state.ctx
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    return ok(data={"status": "processing", "job_id": job_id})


@router.get("/{job_id}/artifacts/{artifact_type}/{filename}", summary="获取任务产物文件", response_description="返回请求的产物文件内容", responses={404: {"description": "任务或产物不存在"}, 500: {"description": "服务器内部错误"}})
async def get_artifact(request: Request, job_id: str, artifact_type: str, filename: str):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError(message="任务不存在")

            employee_id = row["employee_id"]
            created_at = row["created_at"]
            storage_root = _get_storage_root(request)
            
            if isinstance(created_at, str):
                date_str = created_at.split("T")[0]
            else:
                date_str = created_at.strftime("%Y-%m-%d")
            file_path = storage_root / employee_id / date_str / job_id / artifact_type / filename
            
            if not file_path.exists():
                raise NotFoundError(message="Artifact not found")
            
            return FileResponse(file_path)
    except Exception as db_exc:
        logger.error(f"API Database error: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


@router.get("/{job_id}/component-review", summary="获取元件审核数据", response_description="返回元件检测和OCR合并的审核数据", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def get_component_review(request: Request, job_id: str):
    """Get component review data (component detection + OCR results)."""
    import json
    
    try:
        ctx = request.app.state.ctx
        storage_root = Path(ctx.storage_root)
        
        employee_id = None
        date_str = None
        component_path = None
        slot_path = None
        
        try:
            with ctx.connect() as conn:
                cur = conn.execute("SELECT employee_id, component_summary_path, slot_summary_path, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if row:
                    employee_id = row.get("employee_id")
                    component_path = row.get("component_summary_path")
                    slot_path = row.get("slot_summary_path")
                    created_at = row.get("created_at")
                    if isinstance(created_at, str):
                        date_str = created_at.split("T")[0]
                    else:
                        date_str = created_at.strftime("%Y-%m-%d")
        except Exception as db_exc:
            logger.warning(f"API Database query failed, trying filesystem fallback: {db_exc}")
        
        if not employee_id or not date_str:
            parts = job_id.split('_')
            if len(parts) >= 2:
                date_part = parts[1]
                formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
                job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
                if job_dirs:
                    job_dir = job_dirs[0]
                    dir_parts = job_dir.parts
                    employee_id = dir_parts[-3]
                    date_str = dir_parts[-2]
                    logger.info(f"API Resolved employee_id={employee_id}, date_str={date_str} from filesystem")
                else:
                    raise NotFoundError(message="任务不存在")
            else:
                raise NotFoundError(message="任务不存在")
        
        job_base_dir = storage_root / employee_id / date_str / job_id
        
        component_summary = {}
        comp_path = None
        if component_path:
            comp_path = Path(component_path)
            if not comp_path.is_absolute():
                comp_path = job_base_dir / "component_yolo" / "component_summary.json"
        else:
            comp_path = job_base_dir / "component_yolo" / "component_summary.json"
        
        if comp_path and comp_path.exists():
            with open(comp_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)
        else:
            corrected_path = job_base_dir / "component_yolo" / "corrected_component_summary.json"
            if corrected_path.exists():
                with open(corrected_path, "r", encoding="utf-8") as f:
                    component_summary = json.load(f)
        
        slot_summary = {}
        slot_p = job_base_dir / "slot_yolo" / "slot_summary.json"
        
        if slot_p and slot_p.exists():
            with open(slot_p, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        
        corrected_slot_p = job_base_dir / "slot_yolo" / "corrected_slot_summary.json"
        if corrected_slot_p.exists():
            with open(corrected_slot_p, "r", encoding="utf-8") as f:
                corrected_data = json.load(f)
                if corrected_data.get("roi_results") and len(corrected_data["roi_results"]) > 0:
                    slot_summary = corrected_data
        
        slot_bbox_map = {}
        for roi_entry in slot_summary.get("roi_results", []):
            roi_id = str(roi_entry["roi_id"])
            for slot_record in roi_entry.get("records", []):
                slot_index = slot_record["slot_index"]
                slot_key = f"{roi_id}_{slot_index}"
                bbox = slot_record.get("bbox", {})
                if isinstance(bbox, dict):
                    slot_bbox_map[slot_key] = [
                        int(bbox.get("x0", 0)),
                        int(bbox.get("y0", 0)),
                        int(bbox.get("x1", 0)),
                        int(bbox.get("y1", 0)),
                    ]
                elif isinstance(bbox, list) and len(bbox) >= 4:
                    slot_bbox_map[slot_key] = [
                        int(bbox[0]),
                        int(bbox[1]),
                        int(bbox[2]),
                        int(bbox[3]),
                    ]
        
        slot_crop_map = {}
        for roi_result in slot_summary.get("roi_results", []):
            roi_id = roi_result["roi_id"]
            for record in roi_result.get("records", []):
                slot_index = record.get("slot_index", 0)
                slot_crop_path = record.get("slot_crop_path", "")
                if slot_crop_path:
                    slot_crop_map[f"{roi_id}_{slot_index}"] = slot_crop_path
        
        rois = []
        component_roi_results = component_summary.get("roi_results", [])
        
        if component_roi_results:
            # 元件检测已执行，从 component_summary 构建数据
            for roi_entry in component_roi_results:
                roi_id = roi_entry["roi_id"]
                roi_index = roi_entry.get("roi_index", 1)
                roi_png_path = roi_entry.get("roi_png_path", "")
                
                image_url = f"/api/jobs/{job_id}/artifacts/{roi_png_path}"
                
                slots = []
                for slot_result in roi_entry.get("slot_results", []):
                    slot_id = slot_result["slot_id"]
                    slot_index = slot_result["slot_index"]
                    
                    slot_key = f"{roi_id}_{slot_index}"
                    if slot_key not in slot_bbox_map:
                        continue
                    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
                    slot_crop_path = slot_crop_map.get(slot_key, "")
                    
                    x0, y0 = slot_bbox[0], slot_bbox[1]
                    
                    ocr_text = ""
                    ocr_confidence = 0.0
                    
                    components = []
                    for det in slot_result.get("detections", []):
                        det_bbox = det.get("bbox_px", [0, 0, 0, 0])
                        global_bbox = [
                            det_bbox[0] + x0,
                            det_bbox[1] + y0,
                            det_bbox[2] + x0,
                            det_bbox[3] + y0,
                        ]
                        components.append({
                            "score": det.get("score", 0),
                            "bbox_px": global_bbox,
                            "ocr_text": ocr_text,
                            "line1": det.get("line1", ""),
                            "line2": det.get("line2", ""),
                            "line3": det.get("line3", ""),
                            "line4": det.get("line4", ""),
                            "top_left_corner": det.get("top_left_corner", ""),
                            "top_right_corner": det.get("top_right_corner", ""),
                            "review_reason": det.get("review_reason", ""),
                            "id_text": det.get("id_text", ""),
                            "line_name": det.get("line_name", ""),
                            "specification": det.get("specification", ""),
                        })
                    
                    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""
                    
                    slots.append({
                        "slot_id": slot_id,
                        "slot_index": slot_index,
                        "bbox_px": slot_bbox,
                        "components": components,
                        "ocr_text": ocr_text,
                        "ocr_confidence": ocr_confidence,
                        "slot_image_url": slot_image_url,
                    })
                
                rois.append({
                    "roi_id": roi_id,
                    "roi_index": roi_index,
                    "image_url": image_url,
                    "slots": slots,
                })
        else:
            # 元件检测未执行，从 slot_summary 构建基本结构
            for roi_entry in slot_summary.get("roi_results", []):
                roi_id = str(roi_entry.get("roi_id", ""))
                roi_index = roi_entry.get("roi_index", 1)
                roi_png_path = roi_entry.get("roi_png_path", "")
                
                image_url = f"/api/jobs/{job_id}/artifacts/{roi_png_path}"
                
                slots = []
                for record in roi_entry.get("records", []):
                    slot_index = record.get("slot_index", 0)
                    slot_id = record.get("slot_id", f"{roi_id}_slot_{slot_index:03d}")
                    
                    slot_key = f"{roi_id}_{slot_index}"
                    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
                    slot_crop_path = slot_crop_map.get(slot_key, "")
                    
                    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""
                    
                    slots.append({
                        "slot_id": slot_id,
                        "slot_index": slot_index,
                        "bbox_px": slot_bbox,
                        "components": [],
                        "ocr_text": "",
                        "ocr_confidence": 0.0,
                        "slot_image_url": slot_image_url,
                    })
                
                rois.append({
                    "roi_id": roi_id,
                    "roi_index": roi_index,
                    "image_url": image_url,
                    "slots": slots,
                })
        
        return ok(data={"rois": rois})
    except Exception as exc:
        logger.error(f"API Error get_component_review failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


@router.get("/{job_id}/slot-result", summary="获取仓位检测结果", response_description="返回仓位检测的历史数据", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def get_slot_result(request: Request, job_id: str):
    """Get slot detection result data for history view."""
    import json
    
    try:
        ctx = request.app.state.ctx
        storage_root = Path(ctx.storage_root)
        
        employee_id = None
        date_str = None
        slot_path = None
        
        try:
            with ctx.connect() as conn:
                cur = conn.execute("SELECT employee_id, slot_summary_path, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if row:
                    employee_id = row.get("employee_id")
                    slot_path = row.get("slot_summary_path")
                    created_at = row.get("created_at")
                    if isinstance(created_at, str):
                        date_str = created_at.split("T")[0]
                    else:
                        date_str = created_at.strftime("%Y-%m-%d")
        except Exception as db_exc:
            logger.warning(f"API Database query failed, trying filesystem fallback: {db_exc}")
        
        if not employee_id or not date_str:
            parts = job_id.split('_')
            if len(parts) >= 2:
                date_part = parts[1]
                formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
                job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
                if job_dirs:
                    job_dir = job_dirs[0]
                    dir_parts = job_dir.parts
                    employee_id = dir_parts[-3]
                    date_str = dir_parts[-2]
                else:
                    raise NotFoundError(message="任务不存在")
            else:
                raise NotFoundError(message="任务不存在")
        
        job_base_dir = storage_root / employee_id / date_str / job_id
        
        slot_summary = {}
        slot_p = job_base_dir / "slot_yolo" / "slot_summary.json"
        
        if slot_p and slot_p.exists():
            with open(slot_p, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        
        corrected_slot_p = job_base_dir / "slot_yolo" / "corrected_slot_summary.json"
        if corrected_slot_p.exists():
            with open(corrected_slot_p, "r", encoding="utf-8") as f:
                corrected_data = json.load(f)
                if corrected_data.get("roi_results") and len(corrected_data["roi_results"]) > 0:
                    slot_summary = corrected_data
        
        return ok(data=slot_summary)
    except Exception as exc:
        logger.error(f"API Error get_slot_result failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


@router.get("/{job_id}/component-result", summary="获取元件检测结果", response_description="返回元件检测的历史数据", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def get_component_result(request: Request, job_id: str):
    """Get component detection result data for history view."""
    import json
    
    try:
        ctx = request.app.state.ctx
        storage_root = Path(ctx.storage_root)
        
        employee_id = None
        date_str = None
        component_path = None
        
        try:
            with ctx.connect() as conn:
                cur = conn.execute("SELECT employee_id, component_summary_path, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if row:
                    employee_id = row.get("employee_id")
                    component_path = row.get("component_summary_path")
                    created_at = row.get("created_at")
                    if isinstance(created_at, str):
                        date_str = created_at.split("T")[0]
                    else:
                        date_str = created_at.strftime("%Y-%m-%d")
        except Exception as db_exc:
            logger.warning(f"API Database query failed, trying filesystem fallback: {db_exc}")
        
        if not employee_id or not date_str:
            parts = job_id.split('_')
            if len(parts) >= 2:
                date_part = parts[1]
                formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
                job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
                if job_dirs:
                    job_dir = job_dirs[0]
                    dir_parts = job_dir.parts
                    employee_id = dir_parts[-3]
                    date_str = dir_parts[-2]
                else:
                    raise NotFoundError(message="任务不存在")
            else:
                raise NotFoundError(message="任务不存在")
        
        job_base_dir = storage_root / employee_id / date_str / job_id
        
        component_summary = {}
        comp_path = None
        if component_path:
            comp_path = Path(component_path)
            if not comp_path.is_absolute():
                comp_path = job_base_dir / "component_yolo" / "component_summary.json"
        else:
            comp_path = job_base_dir / "component_yolo" / "component_summary.json"
        
        if comp_path and comp_path.exists():
            with open(comp_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)
        else:
            corrected_path = job_base_dir / "component_yolo" / "corrected_component_summary.json"
            if corrected_path.exists():
                with open(corrected_path, "r", encoding="utf-8") as f:
                    component_summary = json.load(f)
        
        return ok(data=component_summary)
    except Exception as exc:
        logger.error(f"API Error get_component_result failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


@router.post("/{job_id}/detect-slot", summary="检测单个仓位元件", response_description="返回指定仓位的元件检测结果", responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}})
async def detect_single_slot(request: Request, job_id: str):
    """Detect components for a single slot using MiniMax API."""
    import json
    
    payload = await request.json()
    roi_index = payload.get("roi_index", 0)
    slot_index = payload.get("slot_index", 0)
    
    try:
        ctx = request.app.state.ctx
        storage_root = _get_storage_root(request)
        
        employee_id = None
        date_str = None
        
        try:
            with ctx.connect() as conn:
                cur = conn.cursor()
                cur.execute("SELECT employee_id, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if row:
                    employee_id = row["employee_id"]
                    created_at = row["created_at"]
                    if isinstance(created_at, str):
                        date_str = created_at.split("T")[0]
                    else:
                        date_str = created_at.strftime("%Y-%m-%d")
        except Exception as db_exc:
            logger.warning(f"API Database query failed, trying filesystem fallback: {db_exc}")
        
        if not employee_id or not date_str:
            parts = job_id.split('_')
            if len(parts) >= 2:
                date_part = parts[1]
                formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
                job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
                if job_dirs:
                    job_dir = job_dirs[0]
                    dir_parts = job_dir.parts
                    employee_id = dir_parts[-3]
                    date_str = dir_parts[-2]
                    logger.info(f"API Resolved employee_id={employee_id}, date_str={date_str} from filesystem")
                else:
                    raise NotFoundError(message="任务不存在")
            else:
                raise NotFoundError(message="任务不存在")
        
        job_dir = storage_root / employee_id / date_str / job_id
        
        slot_summary_path = job_dir / "slot_yolo" / "slot_summary.json"
        if not slot_summary_path.exists():
            slot_summary_path = job_dir / "slot_yolo" / "corrected_slot_summary.json"
            if not slot_summary_path.exists():
                raise NotFoundError(message="仓位摘要不存在")
        
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)
        
        slot_crop_path = None
        slot_record = None
        for roi_entry in slot_summary.get("roi_results", []):
            if roi_entry.get("roi_index") == roi_index:
                for record in roi_entry.get("records", []):
                    if record.get("slot_index") == slot_index:
                        slot_crop_path = record.get("slot_crop_path")
                        slot_record = record
                        break
                break
        
        if not slot_crop_path:
            raise NotFoundError(message="仓位裁剪图不存在")
        
        crop_abs_path = job_dir / slot_crop_path
        if not crop_abs_path.exists():
            raise NotFoundError(message="仓位裁剪图片不存在")
        
        from ..services.pipeline_service import _get_component_api_service
        
        api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
        
        api_service = None
        try:
            api_service = _get_component_api_service(ctx.config, api_provider)
        except Exception as exc:
            return {"error": f"API service initialization failed: {exc}", "components": []}
        
        from ..services.component_mapping_loader import load_component_mapping
        
        mapping_path = Path(os.getenv("COMPONENT_MAPPING_PATH", "./config/元件映射表.md"))
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        component_mapping = load_component_mapping(mapping_path)
        
        slot_id = f"roi_{roi_index}_slot_{slot_index:03d}"
        logger.info(f"detect_single_slot 开始检测 {slot_id}, provider={api_provider}")

        if api_provider == "doubao":
            # 与 pipeline 一致：use_keys_only=True 只发送映射表关键字，避免 prompt 过大
            result = api_service.extract_components_from_image(
                crop_abs_path, component_mapping=component_mapping, use_keys_only=True
            )
            if "error" in result:
                logger.error(f"detect_single_slot 检测失败: {result['error']}")
                return {"error": result["error"], "components": []}

            # 使用 fill_mapping_details 填充 line1-line4（含模糊匹配）
            slot_result = {"slot_id": slot_id, **result}
            filled = api_service.fill_mapping_details({slot_id: slot_result}, component_mapping)
            slot_result = filled.get(slot_id, slot_result)

            components = slot_result.get("components", [])
        else:
            # 非 doubao provider：原有检测 + 自定义匹配逻辑
            result = api_service.extract_components_from_image(crop_abs_path, component_mapping)
            if "error" in result:
                return {"error": result["error"], "components": []}
            components = result.get("components", [])

        processed_components = []
        for comp in components:
            id_text = comp.get("id_text", "").strip()
            line_name = comp.get("line_name", "").strip()
            specification = comp.get("specification", "").strip()
            line1 = comp.get("line1", "").strip()
            line2 = comp.get("line2", "").strip()
            line3 = comp.get("line3", "").strip()
            line4 = comp.get("line4", "").strip()
            top_left_corner = comp.get("top_left_corner", "").strip()
            top_right_corner = comp.get("top_right_corner", "").strip()
            review_reason = comp.get("review_reason", "").strip()

            # 非 doubao provider 使用自定义匹配逻辑（doubao 已由 fill_mapping_details 处理）
            if api_provider != "doubao" and component_mapping:
                matched_key = None
                best_score = 0
                matched_mapping_key = comp.get("matched_mapping_key", "").strip()
                if matched_mapping_key and matched_mapping_key in component_mapping:
                    matched_key = matched_mapping_key
                elif matched_mapping_key:
                    for mapping_key in component_mapping:
                        if matched_mapping_key.strip().upper() == mapping_key.strip().upper():
                            matched_key = mapping_key
                            break

                if not matched_key:
                    all_texts = [id_text, line_name, specification, line1, line2, line3, line4]
                    all_texts = [t.strip().upper() for t in all_texts if t and t.strip()]

                    synonym_map = {
                        '三极': '三相',
                        '四极': '四相',
                        'TPN': '三相',
                        'POLE': '相',
                    }

                    def normalize_text(text):
                        result = text.strip().upper()
                        for old, new in synonym_map.items():
                            result = result.replace(old.upper(), new.upper())
                        return result

                    import re
                    def _extract_english(s: str) -> str:
                        """提取字符串中的连续英文字母，忽略中文、数字、空格等。"""
                        return ''.join(re.findall(r'[A-Z]+', s.upper()))

                    def _has_consecutive_match(s1: str, s2: str, min_len: int = 2) -> bool:
                        """检查是否存在至少min_len个连续英文字母相同（忽略中文、数字、空格）。"""
                        eng1 = _extract_english(s1)
                        eng2 = _extract_english(s2)
                        if len(eng1) < min_len or len(eng2) < min_len:
                            return False
                        for i in range(len(eng1) - min_len + 1):
                            substring = eng1[i:i + min_len]
                            if substring in eng2:
                                return True
                        return False

                    for mapping_key in component_mapping:
                        normalized_key = normalize_text(mapping_key)
                        key_words = set(normalized_key.split())

                        score = 0
                        for text in all_texts:
                            normalized_text = normalize_text(text)
                            text_words = set(normalized_text.split())

                            common_words = key_words & text_words
                            # 只统计长度>=3的单词作为有效匹配
                            meaningful_words = {w for w in common_words if len(w) >= 3}
                            if meaningful_words:
                                score += len(meaningful_words) * 2

                            if normalized_text == normalized_key:
                                score += 10
                            # 包含关系检查：要求至少3个连续字符匹配
                            elif _has_consecutive_match(normalized_text, normalized_key):
                                score += 5

                            if id_text and text == id_text.upper():
                                score += 8

                            if specification and text == specification.upper():
                                score += 6

                        entry = component_mapping[mapping_key]
                        for field in ['line1', 'line2', 'line3', 'line4']:
                            field_value = entry.get(field, '').upper()
                            if field_value:
                                for text in all_texts:
                                    normalized_text = normalize_text(text)
                                    # 字段包含检查：要求至少3个连续字符匹配
                                    if _has_consecutive_match(normalized_text, field_value):
                                        score += 3

                        if score > best_score:
                            best_score = score
                            matched_key = mapping_key

                if matched_key:
                    mapping_entry = component_mapping[matched_key]
                    map_line1 = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
                    map_line2 = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
                    map_line3 = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
                    map_line4 = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")

                    import re
                    current_match = re.search(r'(\d+A)', specification)
                    if current_match:
                        actual_current = current_match.group(1)
                        map_line1 = re.sub(r'\d+A', actual_current, map_line1)
                        map_line3 = re.sub(r'\d+A', actual_current, map_line3)

                    line1 = map_line1
                    line2 = map_line2
                    line3 = map_line3
                    line4 = map_line4
                    if not review_reason:
                        review_reason = f"已在元件映射表中找到匹配（文字信息：{matched_key}）"
                else:
                    if not review_reason:
                        review_reason = "未匹配到"

            if specification and not line1:
                line1 = specification

            if not top_left_corner:
                top_left_corner = id_text

            processed_components.append({
                "score": comp.get("confidence", 0.8),
                "bbox_px": [0, 0, 0, 0],
                "line1": line1,
                "line2": line2,
                "line3": line3,
                "line4": line4,
                "top_left_corner": top_left_corner,
                "top_right_corner": top_right_corner,
                "review_reason": review_reason,
                "id_text": id_text,
                "line_name": line_name,
                "specification": specification,
            })

        logger.info(f"detect_single_slot 检测完成 {slot_id}, 共 {len(processed_components)} 个元件")
        
        return ok(data={
            "status": "ok",
            "roi_index": roi_index,
            "slot_index": slot_index,
            "components": processed_components,
        })
    
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"API Error detect_single_slot failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


@router.post("/{job_id}/detect-slots", summary="批量检测多个仓位元件", response_description="返回所有仓位的元件检测结果", responses={404: {"description": "任务或仓位数据不存在"}, 500: {"description": "服务器内部错误"}})
async def detect_multiple_slots(request: Request, job_id: str):
    """批量检测多个仓位的元件，使用线程池并行执行。"""
    payload = await request.json()
    slots_to_detect = payload.get("slots", [])  # [{"roi_index": 1, "slot_index": 1}, ...]
    batch_size = payload.get("batch_size", 4)
    
    if not slots_to_detect:
        return ok(data={"results": []})
    
    try:
        ctx = request.app.state.ctx
        storage_root = _get_storage_root(request)
        
        employee_id = None
        date_str = None
        
        try:
            with ctx.connect() as conn:
                cur = conn.cursor()
                cur.execute("SELECT employee_id, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
                row = cur.fetchone()
                if row:
                    employee_id = row["employee_id"]
                    created_at = row["created_at"]
                    if isinstance(created_at, str):
                        date_str = created_at.split("T")[0]
                    else:
                        date_str = created_at.strftime("%Y-%m-%d")
        except Exception as db_exc:
            logger.warning(f"API Database query failed, trying filesystem fallback: {db_exc}")
        
        if not employee_id or not date_str:
            parts = job_id.split('_')
            if len(parts) >= 2:
                date_part = parts[1]
                formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
                job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
                if not job_dirs:
                    job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
                if job_dirs:
                    job_dir = job_dirs[0]
                    dir_parts = job_dir.parts
                    employee_id = dir_parts[-3]
                    date_str = dir_parts[-2]
                else:
                    raise NotFoundError(message="任务不存在")
            else:
                raise NotFoundError(message="任务不存在")
        
        job_dir = storage_root / employee_id / date_str / job_id
        
        slot_summary_path = job_dir / "slot_yolo" / "slot_summary.json"
        if not slot_summary_path.exists():
            slot_summary_path = job_dir / "slot_yolo" / "corrected_slot_summary.json"
            if not slot_summary_path.exists():
                raise NotFoundError(message="仓位摘要不存在")
        
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)
        
        # 构建仓位查找映射
        slot_crop_map = {}
        for roi_entry in slot_summary.get("roi_results", []):
            roi_idx = roi_entry.get("roi_index", 0)
            for record in roi_entry.get("records", []):
                slot_idx = record.get("slot_index", 0)
                crop_path = record.get("slot_crop_path", "")
                if crop_path:
                    slot_crop_map[f"{roi_idx}_{slot_idx}"] = crop_path
        
        from ..services.pipeline_service import _get_component_api_service
        
        api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
        api_service = _get_component_api_service(ctx.config, api_provider)
        
        from ..services.component_mapping_loader import load_component_mapping
        
        mapping_path = Path(os.getenv("COMPONENT_MAPPING_PATH", "./config/元件映射表.md"))
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        component_mapping = load_component_mapping(mapping_path)
        
        # 同步检测函数（将在线程池中执行）
        def detect_one_sync(slot_info):
            roi_idx = slot_info["roi_index"]
            slot_idx = slot_info["slot_index"]
            slot_key = f"{roi_idx}_{slot_idx}"
            
            crop_rel_path = slot_crop_map.get(slot_key, "")
            if not crop_rel_path:
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": "仓位裁剪图不存在",
                    "components": [],
                }
            
            crop_abs_path = job_dir / crop_rel_path
            if not crop_abs_path.exists():
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": "仓位裁剪图片不存在",
                    "components": [],
                }
            
            slot_id = f"roi_{roi_idx}_slot_{slot_idx:03d}"
            logger.info(f"detect_multiple_slots 检测 {slot_id}, provider={api_provider}")
            
            try:
                if api_provider == "doubao":
                    result = api_service.extract_components_from_image(
                        crop_abs_path, component_mapping=component_mapping, use_keys_only=True
                    )
                    if "error" in result:
                        return {
                            "roi_index": roi_idx,
                            "slot_index": slot_idx,
                            "error": result["error"],
                            "components": [],
                        }
                    
                    slot_result = {"slot_id": slot_id, **result}
                    filled = api_service.fill_mapping_details({slot_id: slot_result}, component_mapping)
                    slot_result = filled.get(slot_id, slot_result)
                    components = slot_result.get("components", [])
                else:
                    result = api_service.extract_components_from_image(crop_abs_path, component_mapping)
                    if "error" in result:
                        return {
                            "roi_index": roi_idx,
                            "slot_index": slot_idx,
                            "error": result["error"],
                            "components": [],
                        }
                    components = result.get("components", [])
                
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "slot_id": slot_id,
                    "components": components,
                }
            except Exception as e:
                logger.error(f"detect_multiple_slots 检测 {slot_id} 异常: {e}")
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": str(e),
                    "components": [],
                }
        
        total_slots = len(slots_to_detect)
        logger.info(f"detect_multiple_slots 开始并行检测: 共 {total_slots} 个仓位")
        
        # 使用线程池并行执行所有检测任务
        loop = asyncio.get_event_loop()
        with ThreadPoolExecutor(max_workers=min(batch_size, total_slots)) as executor:
            futures = [loop.run_in_executor(executor, detect_one_sync, s) for s in slots_to_detect]
            all_results = await asyncio.gather(*futures)
        
        success_count = sum(1 for r in all_results if not r.get('error'))
        logger.info(f"detect_multiple_slots 并行检测完成: 共 {total_slots} 个仓位，成功 {success_count}/{total_slots}")
        
        return ok(data={"results": all_results})
    
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"API Error detect_multiple_slots failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


@router.post("/{job_id}/component-review", summary="保存元件审核结果", response_description="返回保存后的状态和路径", responses={404: {"description": "任务不存在"}, 500: {"description": "服务器内部错误"}})
async def save_component_review(request: Request, job_id: str):
    """Save component review data (user-edited component information)."""
    import json
    
    payload = await request.json()
    rois = payload.get("rois", [])
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT job_id, employee_id, component_summary_path, slot_summary_path, created_at, page_count FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise NotFoundError(message="任务不存在")
            
            employee_id = row["employee_id"]
            component_path = row["component_summary_path"]
            slot_path = row["slot_summary_path"]
            created_at = row["created_at"]
            storage_root = _get_storage_root(request)
            if isinstance(created_at, str):
                date_str = created_at.split("T")[0]
            else:
                date_str = created_at.strftime("%Y-%m-%d")
        
        job_root = ctx.job_root(employee_id, created_at, job_id)
        component_summary_dir = job_root / "component_yolo"
        
        if component_path:
            comp_path = Path(component_path)
            if not comp_path.is_absolute():
                comp_path = component_summary_dir / "component_summary.json"
        else:
            comp_path = component_summary_dir / "component_summary.json"
        
        if comp_path.exists():
            with open(comp_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)
        else:
            component_summary = {}
        
        component_summary["roi_results"] = []
        
        for roi_entry in rois:
            roi_id = roi_entry.get("roi_id", "")
            roi_index = roi_entry.get("roi_index", 0)
            roi_png_path = roi_entry.get("roi_png_path", "")
            
            slot_results = []
            for slot in roi_entry.get("slots", []):
                slot_id = slot.get("slot_id", "")
                slot_index = slot.get("slot_index", 0)
                
                detections = []
                for comp in slot.get("components", []):
                    detections.append({
                    "detection_id": comp.get("detection_id", f"{slot_id}_det_{len(detections):03d}"),
                    "bbox_2d": comp.get("bbox_2d", [0.0, 0.0, 0.0, 0.0]),
                    "bbox_px": comp.get("bbox_px", [0, 0, 0, 0]),
                    "score": comp.get("score", 1.0),
                        "id_text": comp.get("id_text", ""),
                        "line_name": comp.get("line_name", ""),
                        "description": comp.get("description", ""),
                        "specification": comp.get("specification", ""),
                        "line1": comp.get("line1", ""),
                        "line2": comp.get("line2", ""),
                        "line3": comp.get("line3", ""),
                        "line4": comp.get("line4", ""),
                        "top_left_corner": comp.get("top_left_corner", ""),
                        "top_right_corner": comp.get("top_right_corner", ""),
                        "review_reason": comp.get("review_reason", ""),
                    })
                
                slot_results.append({
                    "slot_id": slot_id,
                    "slot_index": slot_index,
                    "component_count": len(detections),
                    "detections": detections,
                })
            
            component_summary["roi_results"].append({
                "roi_id": roi_id,
                "roi_index": roi_index,
                "roi_png_path": roi_png_path,
                "slot_results": slot_results,
            })
        
        component_summary_dir.mkdir(parents=True, exist_ok=True)
        corrected_path = component_summary_dir / "corrected_component_summary.json"
        with open(corrected_path, "w", encoding="utf-8") as f:
            json.dump(component_summary, f, ensure_ascii=False, indent=2)
        
        slot_summary = {}
        slot_summary_dir = job_root / "slot_yolo"
        if slot_path:
            slot_summary_path = Path(slot_path)
            if not slot_summary_path.is_absolute():
                slot_summary_path = slot_summary_dir / "slot_summary.json"
        else:
            slot_summary_path = slot_summary_dir / "slot_summary.json"
        
        if slot_summary_path.exists():
            with open(slot_summary_path, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        else:
            corrected_slot_path = slot_summary_dir / "corrected_slot_summary.json"
            if corrected_slot_path.exists():
                with open(corrected_slot_path, "r", encoding="utf-8") as f:
                    slot_summary = json.load(f)
        
        from ..services.pipeline_service import generate_excel
        generate_excel(ctx, row, job_root / "manifest.json", slot_summary, component_summary)
        
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                UPDATE cabinet_extra.jobs 
                SET status = %s, component_summary_path = %s, updated_at = %s
                WHERE job_id = %s
            """, ("completed", str(corrected_path), datetime.now().isoformat(), job_id))
            conn.commit()
        
        return ok(data={
            "status": "ok",
            "job_id": job_id,
            "corrected_path": str(corrected_path),
        })
    except Exception as db_exc:
        logger.error(f"API Database error: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")
