"""任务相关的 Pydantic 模型."""
from typing import Optional

from pydantic import BaseModel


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
