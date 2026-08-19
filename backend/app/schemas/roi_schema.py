"""ROI / 标注旋转 / 仓位审核 payload Pydantic 模型.

对应 routers/rois.py 中的 JSON 体接口:

- POST /api/jobs/{job_id}/pages/{page_index}/rois   (save_rois)
- PUT  /api/jobs/{job_id}/rotation                  (save_rotation)
- POST /api/jobs/{job_id}/slot-review               (save_slot_review_route)

ROI 数据本身目前是任意 dict(前端标注框架自定),这里只对**请求体顶层字段**
做轻量校验,避免引入过度耦合。具体 ROI 形状仍交给 service 层处理。

公开用法::

    from app.schemas.roi_schema import (
        SaveRoisRequest,
        SaveRotationRequest,
        SaveSlotReviewRequest,
        SaveRoisResponse,
        SaveRotationResponse,
        SaveSlotReviewResponse,
    )
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# 单页面 ROI 保存
# ---------------------------------------------------------------------------


class SaveRoisRequest(BaseModel):
    """POST /api/jobs/{job_id}/pages/{page_index}/rois 请求体.

    前端发送 ``{"rois": [...]}``,ROI 字典的具体结构由前端标注框架决定,
    这里只校验顶层字段。
    """
    rois: list[dict[str, Any]] = Field(default_factory=list)


class SaveRoisResponse(BaseModel):
    """save_rois 响应."""
    status: str = "ok"
    job_id: str
    page_index: int
    saved_count: int = 0


# ---------------------------------------------------------------------------
# 标注旋转角度
# ---------------------------------------------------------------------------


class SaveRotationRequest(BaseModel):
    """PUT /api/jobs/{job_id}/rotation 请求体."""
    rotation: int = Field(default=3, ge=0, le=3, description="0=0°, 1=90°, 2=180°, 3=270°")


class GetRotationResponse(BaseModel):
    """GET /api/jobs/{job_id}/rotation 响应."""
    job_id: str
    rotation: int


class SaveRotationResponse(BaseModel):
    """save_rotation 响应."""
    job_id: str
    rotation: int


# ---------------------------------------------------------------------------
# 仓位审核保存
# ---------------------------------------------------------------------------


class SaveSlotReviewRequest(BaseModel):
    """POST /api/jobs/{job_id}/slot-review 请求体.

    字段:
      - rois: 用户编辑后的 rois/slots 列表(具体结构由前端决定)
      - decision: "corrected" / "original" 之类审核决定,默认 corrected
    """
    rois: list[dict[str, Any]] = Field(default_factory=list)
    decision: str = "corrected"

    @field_validator("decision")
    @classmethod
    def _normalize_decision(cls, v: str) -> str:
        """空值兜底为 corrected;其它原样透传."""
        if not v:
            return "corrected"
        return v


class SaveSlotReviewResponse(BaseModel):
    """save_slot_review 响应."""
    status: str = "ok"
    job_id: str
    corrected_path: str


__all__ = [
    "SaveRoisRequest",
    "SaveRoisResponse",
    "SaveRotationRequest",
    "GetRotationResponse",
    "SaveRotationResponse",
    "SaveSlotReviewRequest",
    "SaveSlotReviewResponse",
]