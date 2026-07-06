"""Jobs router."""
import os
import json
from pathlib import Path
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Request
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
async def list_jobs():
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT job_id, employee_id, source_pdf_name, status,
                   created_at, updated_at, page_count, project_number, cabinet_name
            FROM cabinet_extra.jobs
            ORDER BY created_at DESC
        """)
        rows = cur.fetchall()
        jobs = []
        for row in rows:
            jobs.append({
                "job_id": row[0],
                "employee_id": row[1],
                "source_pdf_name": row[2],
                "status": row[3],
                "created_at": row[4] or "",
                "updated_at": row[5] or "",
                "page_count": row[6] or 0,
                "project_number": row[7] or "",
                "cabinet_name": row[8] or ""
            })
        return jobs
    finally:
        conn.close()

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
    conn = get_db()
    try:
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
        created_at, updated_at = cur.fetchone()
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
    finally:
        conn.close()

@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: str):
    conn = get_db()
    try:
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
            "job_id": row[0],
            "employee_id": row[1],
            "source_pdf_name": row[2],
            "status": row[3],
            "created_at": row[4] or "",
            "updated_at": row[5] or "",
            "page_count": row[6] or 0,
            "project_number": row[7] or "",
            "cabinet_name": row[8] or ""
        }
    finally:
        conn.close()

@router.post("/{job_id}/upload")
async def upload_pdf(request: Request, job_id: str, file: UploadFile = File(...)):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        employee_id = row[0]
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
    finally:
        conn.close()

@router.get("/{job_id}/artifacts/{artifact_type}/{filename}")
async def get_artifact(request: Request, job_id: str, artifact_type: str, filename: str):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT employee_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        employee_id = row[0]
        storage_root = _get_storage_root(request)
        file_path = storage_root / employee_id / datetime.now().strftime("%Y-%m-%d") / job_id / artifact_type / filename
        
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Artifact not found")
        
        return FileResponse(file_path)
    finally:
        conn.close()
