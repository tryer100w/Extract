"""向后兼容 shim（2026-08 services 层重构）.

历史背景：原 382 行的 ``pipeline_service.py`` 承载 ``process_job_pipeline`` /
``run_real_pipeline`` 等流水线编排函数。
重构后已搬到 ``app.services.jobs.pipeline``，本 shim 重新导出。
"""
from __future__ import annotations

from app.services.jobs.pipeline import (
    _build_slot_summary_from_db,
    _sync_slot_summary_to_db,
    process_job_pipeline,
    run_real_pipeline,
)

__all__ = [
    "process_job_pipeline",
    "run_real_pipeline",
    "_sync_slot_summary_to_db",
    "_build_slot_summary_from_db",
]