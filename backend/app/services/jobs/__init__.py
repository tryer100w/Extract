"""任务相关子包（2026-08 重构后）.

子模块:
- log:        Step 枚举 + add_job_log 函数 + LEVEL 常量
- pipeline:   process_job_pipeline / run_real_pipeline / _sync_slot_summary_to_db / _build_slot_summary_from_db
- service:    job 业务核心（CRUD / 视图 / 审核数据 / 工具函数 / 异步包装）
- tasks:      MQ 任务编排（enqueue_component_detect_* / get_component_detect_task / cancel_component_detect_task）
- excel_export:     Excel 报告生成
- slot_common_code_cache: 仓位公共仓号缓存

外部推荐用法::

    from app.services.jobs import (
        Step, add_job_log,
        process_job_pipeline, run_real_pipeline,
        create_job, save_component_review, get_component_review_data,
        enqueue_component_detect_single, enqueue_component_detect_batch,
    )
    from app.services.jobs.service import upload_pdf, validate_pdf, ...

旧路径 ``from app.services.job_service / job_log / pipeline_service import ...``
已移除（2026-08 重构完成），请直接 import 本子包。
"""
from __future__ import annotations

# log（提供 KEEP 中的 Step / add_job_log）
from .log import Step, add_job_log
# pipeline（提供 KEEP 中的 process_job_pipeline / run_real_pipeline）
from .pipeline import process_job_pipeline, run_real_pipeline
# tasks（提供 KEEP 中的 enqueue_component_detect_single / enqueue_component_detect_batch）
from .tasks import (
    enqueue_component_detect_batch,
    enqueue_component_detect_single,
)
# service（提供 KEEP 中的 create_job / save_component_review / get_component_review_data）
from .service import (
    create_job,
    get_component_review_data,
    save_component_review,
)

__all__ = [
    # log
    "Step",
    "add_job_log",
    # pipeline
    "process_job_pipeline",
    "run_real_pipeline",
    # tasks
    "enqueue_component_detect_single",
    "enqueue_component_detect_batch",
    # service
    "create_job",
    "save_component_review",
    "get_component_review_data",
]
