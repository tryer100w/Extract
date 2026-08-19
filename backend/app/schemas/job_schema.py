"""任务相关 Pydantic 模型.

对应 routers/jobs.py 中的接口请求/响应结构。
注意：POST /api/jobs 是 multipart/form-data 表单上传(包含 PDF 二进制),
FastAPI 对 Form(...) 字段不会自动用 Pydantic 校验,这里只对 JSON 体接口建模。

公开用法::

    from app.schemas.job_schema import (
        SlotReviewStatusItem,
        ReviewStatusResponse,
        ConfirmSlotReviewResponse,
        ConfirmComponentReviewResponse,
    )
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# 列表 / 详情响应
# ---------------------------------------------------------------------------


class JobView(BaseModel):
    """任务视图(单条记录).

    服务端 jobs.service.get_job_view 返回的 dict 结构,供 /api/jobs/{job_id}
    与 /api/jobs (列表) 复用。前端目前按 dict 消费,这里仅作为契约说明。
    """
    job_id: str
    employee_id: str
    project_number: str = ""
    cabinet_name: str = ""
    filename: str = ""
    status: str = ""
    style: str = ""
    component_reviewed: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class JobListResponse(BaseModel):
    """任务列表响应."""
    jobs: list[dict[str, Any]] = Field(default_factory=list)
    total: int = 0


# ---------------------------------------------------------------------------
# 启动处理 / 上传 PDF
# ---------------------------------------------------------------------------


class ProcessJobResponse(BaseModel):
    """POST /api/jobs/{job_id}/process 启动管道响应."""
    status: str
    job_id: str


class UploadPdfResponse(BaseModel):
    """POST /api/jobs/{job_id}/upload 上传 PDF 响应(具体字段由 service 决定)."""
    status: str = "ok"
    job_id: str


# ---------------------------------------------------------------------------
# 审核状态
# ---------------------------------------------------------------------------


class SlotReviewStatusItem(BaseModel):
    """单仓位审核状态."""
    slot_id: str
    reviewed: bool = False
    version: str = "corrected"


class ReviewStatusResponse(BaseModel):
    """GET /api/jobs/{job_id}/review-status 响应."""
    job_id: str
    job_status: str = ""
    component_reviewed: bool = False
    slots: list[SlotReviewStatusItem] = Field(default_factory=list)
    unreviewed_count: int = 0
    total_slot_count: int = 0


class ConfirmSlotReviewResponse(BaseModel):
    """POST /api/jobs/{job_id}/slot-review/confirm 一键确认仓位审核响应."""
    job_id: str
    updated_rows: int = 0


class ConfirmComponentReviewResponse(BaseModel):
    """POST /api/jobs/{job_id}/component-review/confirm 一键确认元件审核响应."""
    job_id: str
    component_reviewed: bool = False


__all__ = [
    "JobView",
    "JobListResponse",
    "ProcessJobResponse",
    "UploadPdfResponse",
    "SlotReviewStatusItem",
    "ReviewStatusResponse",
    "ConfirmSlotReviewResponse",
    "ConfirmComponentReviewResponse",
]