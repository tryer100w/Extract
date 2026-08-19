"""元件检测相关 Pydantic 模型.

对应 routers/jobs.py 中的检测接口:

- POST /api/jobs/{job_id}/detect-slot
- POST /api/jobs/{job_id}/detect-slots
- GET  /api/jobs/{job_id}/detect-tasks/{task_id}
- POST /api/jobs/{job_id}/detect-tasks/{task_id}/cancel

公开用法::

    from app.schemas.detection_schema import (
        DetectSlotRequest,
        DetectSlotsRequest,
        SlotDetectTarget,
       ,
        DetectTaskStatus,
    )
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# 检测请求
# ---------------------------------------------------------------------------


class DetectSlotRequest(BaseModel):
    """POST /api/jobs/{job_id}/detect-slot 请求体.

    单仓位检测,固定走同步路径。
    """
    roi_index: int = Field(default=0, ge=0)
    slot_index: int = Field(default=0, ge=0)


class SlotDetectTarget(BaseModel):
    """detect-slots 中单个要检测的 slot."""
    roi_index: int = Field(ge=0)
    slot_index: int = Field(ge=0)


class DetectSlotsRequest(BaseModel):
    """POST /api/jobs/{job_id}/detect-slots 请求体.

    字段:
      - slots: 待检测仓位列表,每个含 roi_index / slot_index
      - batch_size: LLM 并行批大小,默认 4,范围 [1, 32]
    """
    slots: list[SlotDetectTarget] = Field(default_factory=list)
    batch_size: int = Field(default=4, ge=1, le=32)

    @field_validator("slots", mode="before")
    @classmethod
    def _coerce_slots(cls, v: Any) -> list[dict[str, Any]]:
        """允许前端传 list[dict] 或 list[对象],统一为 dict."""
        if v is None:
            return []
        if not isinstance(v, list):
            return []
        out: list[dict[str, Any]] = []
        for item in v:
            if isinstance(item, dict):
                out.append({"roi_index": int(item.get("roi_index", 0)),
                            "slot_index": int(item.get("slot_index", 0))})
            else:
                # 兼容对象(只要 .roi_index / .slot_index)
                ri = getattr(item, "roi_index", 0)
                si = getattr(item, "slot_index", 0)
                out.append({"roi_index": int(ri), "slot_index": int(si)})
        return out


# ---------------------------------------------------------------------------
# 响应模型
# ---------------------------------------------------------------------------


class DetectSlotData(BaseModel):
    """detect-slot 的 data 字段.

    由 detection.single_slot.detect_single_slot 实际返回,
    字段含义见 single_slot.py docstring。
    """
    status: str = "ok"
    roi_index: int = 0
    slot_index: int = 0
    slot_id: str = ""
    components: list[dict[str, Any]] = Field(default_factory=list)
    slot_annotation: str = ""
    slot_common_code: str = ""
    error: Optional[str] = None
    elapsed_sec: Optional[float] = None


class DetectSlotsQueuedTask(BaseModel):
    """detect-slots MQ 路径下返回的单个 task 信息."""
    task_id: str
    roi_index: int = 0
    slot_index: int = 0
    status: str = "pending"


class DetectSlotsResponse(BaseModel):
    """detect-slots 响应.

    MQ 路径::

        {"mode": "queued", "tasks": [<task>, ...]}

    同步路径::

        {"mode": "sync", "data": {...}}
    """
    mode: str = "sync"
    tasks: Optional[list[DetectSlotsQueuedTask]] = None
    data: Optional[dict[str, Any]] = None


# ---------------------------------------------------------------------------
# MQ 任务状态 / 取消
# ---------------------------------------------------------------------------


class DetectTaskStatus(BaseModel):
    """GET /detect-tasks/{task_id} 响应."""
    task_id: str
    job_id: str = ""
    roi_index: int = 0
    slot_index: int = 0
    status: str = "pending"  # pending / running / succeeded / failed / cancelled
    detection_count: int = 0
    error_message: str = ""
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    payload: Optional[dict[str, Any]] = None


class DetectTaskCancelResponse(BaseModel):
    """POST /detect-tasks/{task_id}/cancel 响应."""
    task_id: str
    status: str
    detail: str = ""


__all__ = [
    "DetectSlotRequest",
    "DetectSlotsRequest",
    "SlotDetectTarget",
    "DetectSlotData",
    "DetectSlotsQueuedTask",
    "DetectSlotsResponse",
    "DetectTaskStatus",
    "DetectTaskCancelResponse",
]