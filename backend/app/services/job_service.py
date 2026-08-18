"""向后兼容 shim（2026-08 services 层重构）.

历史背景：原 520 行的 ``job_service.py`` 承载 CRUD / 视图 / 流程编排 / MQ 任务编排 / 异步包装。
重构后已拆到 ``app.services.jobs`` 子包：
  - service: 业务核心（CRUD / 视图 / 审核数据 / 工具 / 异步包装）
  - tasks:   MQ 任务编排（enqueue_component_detect_* / get_component_detect_task / cancel_component_detect_task）

为保证存量调用方 ``from app.services.job_service import ...`` 继续工作，
本 shim 重新导出全部公开符号（包括已迁到 jobs/tasks 的 MQ 任务函数）。
**新代码请直接 import ``app.services.jobs`` 子包**。
"""
from __future__ import annotations

from app.services.jobs.service import (
    confirm_component_review,
    confirm_component_review_async,
    confirm_single_slot_review,
    confirm_single_slot_review_async,
    confirm_slot_review,
    confirm_slot_review_async,
    create_job,
    create_job_async,
    detect_single_slot,
    ensure_job_exists,
    get_artifact_path,
    get_artifact_path_async,
    get_component_review_data,
    get_component_review_data_async,
    get_job_row,
    get_job_row_async,
    get_job_view,
    get_job_view_async,
    get_review_status,
    get_review_status_async,
    get_slot_result_data,
    get_slot_result_data_async,
    get_component_result_data,
    get_component_result_data_async,
    get_slot_review_view,
    get_slot_review_view_async,
    list_jobs_view,
    list_jobs_view_async,
    save_component_review,
    save_component_review_async,
    save_slot_review_view,
    save_slot_review_view_async,
    start_pipeline,
    upload_pdf,
    upload_pdf_async,
    validate_pdf,
)
from app.services.jobs.tasks import (
    _check_job_exists,
    _is_mq_enabled,
    cancel_component_detect_task,
    cancel_component_detect_task_async,
    enqueue_component_detect_batch,
    enqueue_component_detect_single,
    get_component_detect_task,
    get_component_detect_task_async,
)

__all__ = [
    # service
    "create_job", "create_job_async",
    "upload_pdf", "upload_pdf_async",
    "get_artifact_path", "get_artifact_path_async",
    "ensure_job_exists",
    "start_pipeline",
    "get_job_row", "get_job_row_async",
    "list_jobs_view", "list_jobs_view_async",
    "get_job_view", "get_job_view_async",
    "get_slot_review_view", "get_slot_review_view_async",
    "save_slot_review_view", "save_slot_review_view_async",
    "get_component_review_data", "get_component_review_data_async",
    "save_component_review", "save_component_review_async",
    "get_slot_result_data", "get_slot_result_data_async",
    "get_component_result_data", "get_component_result_data_async",
    "validate_pdf",
    # detection
    "detect_single_slot",
    # review status (2026-08 review-confirmed-state)
    "get_review_status", "get_review_status_async",
    "confirm_slot_review", "confirm_slot_review_async",
    "confirm_single_slot_review", "confirm_single_slot_review_async",
    "confirm_component_review", "confirm_component_review_async",
    # tasks
    "enqueue_component_detect_single", "enqueue_component_detect_batch",
    "get_component_detect_task", "get_component_detect_task_async",
    "cancel_component_detect_task", "cancel_component_detect_task_async",
    # tasks 私有（按需 re-export，保持旧 import 路径）
    "_is_mq_enabled",
    "_check_job_exists",
]