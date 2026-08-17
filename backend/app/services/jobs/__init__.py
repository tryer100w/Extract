"""任务相关子包（2026-08 重构后）.

子模块:
- log:        Step 枚举 + add_job_log 函数 + LEVEL 常量
- pipeline:   process_job_pipeline / run_real_pipeline / _sync_slot_summary_to_db / _build_slot_summary_from_db
- service:    job 业务核心（CRUD / 视图 / 审核数据 / 工具函数 / 异步包装）
- tasks:      MQ 任务编排（enqueue_component_detect_* / get_component_detect_task / cancel_component_detect_task）

外部推荐用法::

    from app.services.jobs import (
        Step, add_job_log,
        process_job_pipeline, run_real_pipeline,
        create_job, upload_pdf, list_jobs_view, ...
    )

旧路径 ``from app.services.job_service / job_log / pipeline_service import ...``
通过 shim 继续工作。
"""
from __future__ import annotations

# log
from .log import (
    LEVEL_ERROR,
    LEVEL_INFO,
    LEVEL_WARNING,
    Step,
    add_job_log,
)
# pipeline
from .pipeline import (
    _build_slot_summary_from_db,
    _sync_slot_summary_to_db,
    process_job_pipeline,
    run_real_pipeline,
)
# tasks
from .tasks import (
    cancel_component_detect_task,
    cancel_component_detect_task_async,
    enqueue_component_detect_batch,
    enqueue_component_detect_single,
    get_component_detect_task,
    get_component_detect_task_async,
)
# service（业务核心，符号最多；放最后避免循环）
from .service import (
    create_job,
    create_job_async,
    ensure_job_exists,
    get_artifact_path,
    get_artifact_path_async,
    get_component_review_data,
    get_component_review_data_async,
    get_job_row,
    get_job_row_async,
    get_job_view,
    get_job_view_async,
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

__all__ = [
    # log
    "Step", "add_job_log", "LEVEL_INFO", "LEVEL_WARNING", "LEVEL_ERROR",
    # pipeline
    "process_job_pipeline", "run_real_pipeline",
    "_sync_slot_summary_to_db", "_build_slot_summary_from_db",
    # tasks
    "enqueue_component_detect_single",
    "enqueue_component_detect_batch",
    "get_component_detect_task", "get_component_detect_task_async",
    "cancel_component_detect_task", "cancel_component_detect_task_async",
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
]