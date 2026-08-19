"""Pydantic schemas for API request/response models.

按业务子域拆分为独立文件,routers / services 通过 ``app.schemas`` 顶层
``__init__`` 统一 import。

子模块:
- mapping_schema:   元件映射表 CRUD（已有）
- job_schema:       任务列表/详情/审核状态/确认
- roi_schema:       ROI/旋转/仓位审核 payload
- review_schema:    元件审核保存请求/响应
- detection_schema: 单仓/批量检测请求/MQ 任务状态

公开用法::

    from app.schemas import (
        # mapping
        MappingItem, MappingItemCreate, MappingItemUpdate,
        # job
        SlotReviewStatusItem, ReviewStatusResponse,
        ConfirmSlotReviewResponse, ConfirmComponentReviewResponse,
        # roi
        SaveRoisRequest, SaveRotationRequest, SaveSlotReviewRequest,
        SaveRoisResponse, SaveRotationResponse, SaveSlotReviewResponse,
        # review
        SaveComponentReviewRequest, SaveComponentReviewResponse,
        # detection
        DetectSlotRequest, DetectSlotsRequest, SlotDetectTarget,
        DetectSlotsResponse, DetectTaskStatus,
    )
"""
from .mapping_schema import MappingItem, MappingItemCreate, MappingItemUpdate
from .job_schema import (
    ConfirmComponentReviewResponse,
    ConfirmSlotReviewResponse,
    JobListResponse,
    JobView,
    ProcessJobResponse,
    ReviewStatusResponse,
    SlotReviewStatusItem,
    UploadPdfResponse,
)
from .roi_schema import (
    GetRotationResponse,
    SaveRoisRequest,
    SaveRoisResponse,
    SaveRotationRequest,
    SaveRotationResponse,
    SaveSlotReviewRequest,
    SaveSlotReviewResponse,
)
from .review_schema import (
    SaveComponentReviewRequest,
    SaveComponentReviewResponse,
)
from .detection_schema import (
    DetectSlotData,
    DetectSlotRequest,
    DetectSlotsQueuedTask,
    DetectSlotsRequest,
    DetectSlotsResponse,
    DetectTaskCancelResponse,
    DetectTaskStatus,
    SlotDetectTarget,
)

__all__ = [
    # mapping
    "MappingItem",
    "MappingItemCreate",
    "MappingItemUpdate",
    # job
    "JobView",
    "JobListResponse",
    "ProcessJobResponse",
    "UploadPdfResponse",
    "SlotReviewStatusItem",
    "ReviewStatusResponse",
    "ConfirmSlotReviewResponse",
    "ConfirmComponentReviewResponse",
    # roi
    "SaveRoisRequest",
    "SaveRoisResponse",
    "SaveRotationRequest",
    "GetRotationResponse",
    "SaveRotationResponse",
    "SaveSlotReviewRequest",
    "SaveSlotReviewResponse",
    # review
    "SaveComponentReviewRequest",
    "SaveComponentReviewResponse",
    # detection
    "DetectSlotRequest",
    "DetectSlotsRequest",
    "SlotDetectTarget",
    "DetectSlotData",
    "DetectSlotsQueuedTask",
    "DetectSlotsResponse",
    "DetectTaskStatus",
    "DetectTaskCancelResponse",
]