"""Jobs router."""
import os
import json
from pathlib import Path
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _get_storage_root(request: Request) -> Path:
    """Resolve storage root from the AppContext (single source of truth).

    Using request.app.state.ctx.storage_root guarantees the same absolute
    path used at startup (main.py:48) instead of re-deriving it via
    Path(__file__).parent.parent... which is one level too shallow when
    the caller is in backend/app/routers/.
    """
    return Path(request.app.state.ctx.storage_root)

def get_db():
    import psycopg2
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        sslmode=os.getenv("DB_SSLMODE", "disable")
    )
    return conn

class JobCreate(BaseModel):
    employee_id: str
    source_pdf_name: str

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

@router.get("", response_model=List[JobResponse])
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
                    "created_at": row["created_at"] or "",
                    "updated_at": row["updated_at"] or "",
                    "page_count": row["page_count"] or 0,
                    "project_number": row["project_number"] or "",
                    "cabinet_name": row["cabinet_name"] or ""
                })
            return jobs
    except Exception as db_exc:
        print(f"[API] Database query failed: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")

@router.post("")
async def create_job(
    request: Request,
    employee_id: str = Form(...),
    project_number: str = Form(""),
    cabinet_name: str = Form(""),
    pdf_file: UploadFile = File(...)
):
    payload = await pdf_file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")

    try:
        import fitz
        with fitz.open(stream=payload, filetype="pdf") as doc:
            page_count = doc.page_count
            if page_count < 1:
                raise HTTPException(status_code=400, detail="PDF has no pages.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid PDF file: {exc}")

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
    pipeline_mode = os.getenv("PIPELINE_MODE", "real")
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO cabinet_extra.jobs
                (job_id, employee_id, source_pdf_name, status, created_at, updated_at,
                 page_count, project_number, cabinet_name, source_pdf_path,
                 pipeline_mode, preview_dpi, export_dpi)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING created_at, updated_at
            """, (job_id, employee_id, pdf_file.filename, "uploaded",
                  now_str, now_str, page_count,
                  project_number, cabinet_name, str(file_path),
                  pipeline_mode, 120, 450))
            row = cur.fetchone()
            created_at = row["created_at"]
            updated_at = row["updated_at"]
            conn.commit()
            return {
                "job_id": job_id,
                "employee_id": employee_id,
                "source_pdf_name": pdf_file.filename,
                "status": "uploaded",
                "created_at": created_at,
                "updated_at": updated_at,
                "page_count": page_count,
                "project_number": project_number,
                "cabinet_name": cabinet_name
            }
    except Exception as db_exc:
        print(f"[API] Database insert failed: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")

@router.get("/{job_id}", response_model=JobResponse)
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
                raise HTTPException(status_code=404, detail="Job not found")
            return {
                "job_id": row["job_id"],
                "employee_id": row["employee_id"],
                "source_pdf_name": row["source_pdf_name"],
                "status": row["status"],
                "created_at": row["created_at"] or "",
                "updated_at": row["updated_at"] or "",
                "page_count": row["page_count"] or 0,
                "project_number": row["project_number"] or "",
                "cabinet_name": row["cabinet_name"] or ""
            }
    except HTTPException:
        raise
    except Exception as db_exc:
        print(f"[API] Database query failed: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")

@router.post("/{job_id}/upload")
async def upload_pdf(request: Request, job_id: str, file: UploadFile = File(...)):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Job not found")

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
            
            return {"job_id": job_id, "status": "uploaded", "file_path": str(file_path)}
    except HTTPException:
        raise
    except Exception as db_exc:
        print(f"[API] Database error: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")


@router.post("/{job_id}/process")
async def process_job(request: Request, job_id: str, background_tasks: BackgroundTasks):
    """Process a job through the pipeline (slot detection, OCR, component detection, fusion)."""
    from ..services.pipeline_service import process_job_pipeline
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Job not found")
    except HTTPException:
        raise
    except Exception as db_exc:
        print(f"[API] Database error: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")
    
    ctx = request.app.state.ctx
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    return {"status": "processing", "job_id": job_id}


@router.get("/{job_id}/artifacts/{artifact_type}/{filename}")
async def get_artifact(request: Request, job_id: str, artifact_type: str, filename: str):
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT employee_id, created_at FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Job not found")

            employee_id = row["employee_id"]
            created_at = row["created_at"]
            storage_root = _get_storage_root(request)
            
            if isinstance(created_at, str):
                date_str = created_at.split("T")[0]
            else:
                date_str = created_at.strftime("%Y-%m-%d")
            file_path = storage_root / employee_id / date_str / job_id / artifact_type / filename
            
            if not file_path.exists():
                raise HTTPException(status_code=404, detail="Artifact not found")
            
            return FileResponse(file_path)
    except Exception as db_exc:
        print(f"[API] Database error: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")


@router.get("/{job_id}/component-review")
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
            print(f"[API] Database query failed, trying filesystem fallback: {db_exc}", flush=True)
        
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
                    print(f"[API] Resolved employee_id={employee_id}, date_str={date_str} from filesystem", flush=True)
                else:
                    raise HTTPException(status_code=404, detail="Job not found")
            else:
                raise HTTPException(status_code=404, detail="Job not found")
        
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
        for roi_entry in component_summary.get("roi_results", []):
            roi_id = roi_entry["roi_id"]
            roi_index = roi_entry.get("roi_index", 1)
            roi_png_path = roi_entry.get("roi_png_path", "")
            
            image_url = f"/api/jobs/{job_id}/artifacts/{roi_png_path}"
            
            slots = []
            for slot_result in roi_entry.get("slot_results", []):
                slot_id = slot_result["slot_id"]
                slot_index = slot_result["slot_index"]
                
                slot_key = f"{roi_id}_{slot_index}"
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
        
        return {"rois": rois}
    except Exception as exc:
        print(f"[API Error] get_component_review failed: {exc}", flush=True)
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{job_id}/slot-result")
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
            print(f"[API] Database query failed, trying filesystem fallback: {db_exc}", flush=True)
        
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
                    raise HTTPException(status_code=404, detail="Job not found")
            else:
                raise HTTPException(status_code=404, detail="Job not found")
        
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
        
        return slot_summary
    except Exception as exc:
        print(f"[API Error] get_slot_result failed: {exc}", flush=True)
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{job_id}/component-result")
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
            print(f"[API] Database query failed, trying filesystem fallback: {db_exc}", flush=True)
        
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
                    raise HTTPException(status_code=404, detail="Job not found")
            else:
                raise HTTPException(status_code=404, detail="Job not found")
        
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
        
        return component_summary
    except Exception as exc:
        print(f"[API Error] get_component_result failed: {exc}", flush=True)
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{job_id}/detect-slot")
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
            print(f"[API] Database query failed, trying filesystem fallback: {db_exc}", flush=True)
        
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
                    print(f"[API] Resolved employee_id={employee_id}, date_str={date_str} from filesystem", flush=True)
                else:
                    raise HTTPException(status_code=404, detail="Job not found")
            else:
                raise HTTPException(status_code=404, detail="Job not found")
        
        job_dir = storage_root / employee_id / date_str / job_id
        
        slot_summary_path = job_dir / "slot_yolo" / "slot_summary.json"
        if not slot_summary_path.exists():
            slot_summary_path = job_dir / "slot_yolo" / "corrected_slot_summary.json"
            if not slot_summary_path.exists():
                raise HTTPException(status_code=404, detail="Slot summary not found")
        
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
            raise HTTPException(status_code=404, detail="Slot crop not found")
        
        crop_abs_path = job_dir / slot_crop_path
        if not crop_abs_path.exists():
            raise HTTPException(status_code=404, detail="Slot crop image not found")
        
        from ..services.minimax_api_service import create_minimax_service, load_component_mapping
        import os
        
        try:
            minimax_service = create_minimax_service(ctx.config)
        except Exception as exc:
            return {"error": f"MiniMax service initialization failed: {exc}", "components": []}
        
        mapping_path = Path(os.getenv("COMPONENT_MAPPING_PATH", "./config/元件映射表.md"))
        component_mapping = load_component_mapping(mapping_path)
        
        result = minimax_service.extract_components_from_image(crop_abs_path, component_mapping)
        
        if "error" in result:
            return {"error": result["error"], "components": []}
        
        components = result.get("components", [])
        
        processed_components = []
        for idx, comp in enumerate(components):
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
            
            matched_key = None
            best_score = 0
            if component_mapping:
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
                
                for mapping_key in component_mapping:
                    normalized_key = normalize_text(mapping_key)
                    key_words = set(normalized_key.split())
                    
                    score = 0
                    for text in all_texts:
                        normalized_text = normalize_text(text)
                        text_words = set(normalized_text.split())
                        
                        common_words = key_words & text_words
                        if common_words:
                            score += len(common_words) * 2
                        
                        if normalized_text in normalized_key:
                            score += 5
                        if normalized_key in normalized_text:
                            key_len = len(normalized_key)
                            text_len = len(normalized_text)
                            if key_len >= 3 or key_len == text_len:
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
                                if normalized_text in field_value or field_value in normalized_text:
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
        
        return {
            "status": "ok",
            "roi_index": roi_index,
            "slot_index": slot_index,
            "components": processed_components,
        }
    
    except HTTPException:
        raise
    except Exception as exc:
        print(f"[API Error] detect_single_slot failed: {exc}", flush=True)
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{job_id}/component-review")
async def save_component_review(request: Request, job_id: str):
    """Save component review data (user-edited component information)."""
    import json
    
    payload = await request.json()
    rois = payload.get("rois", [])
    
    try:
        ctx = request.app.state.ctx
        with ctx.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT job_id, employee_id, component_summary_path, slot_summary_path, created_at, pipeline_mode, page_count FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Job not found")
            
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
                SET component_summary_path = %s, updated_at = %s
                WHERE job_id = %s
            """, (str(corrected_path), datetime.now().isoformat(), job_id))
            conn.commit()
        
        return {
            "status": "ok",
            "job_id": job_id,
            "corrected_path": str(corrected_path),
        }
    except Exception as db_exc:
        print(f"[API] Database error: {db_exc}", flush=True)
        raise HTTPException(status_code=500, detail=f"Database error: {db_exc}")
