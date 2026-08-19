"""Service layer - business logic（2026-08 重构后）.

按业务子领域分组的子包（参考 ``docs/REFACTORING_PLAN.md``）:
- doubao/:     豆包 API 客户端（client / prompts / post_process / service）
- detection/:  仓位 + 元件检测（pipeline / single_slot / batch_async / slot_dedup / yolo_runners）
- component/:  元件相关（text / style / mapping_fill / io / api_factory / mapping_service）
- roi/:        ROI 服务（query / save / preview / export）
- jobs/:       任务相关（log / pipeline / service / tasks / excel_export / slot_common_code_cache）
- mq/:         消息队列（consumer / producer）

顶层 __init__ 仅保留少量 re-export 以兼容直接 ``from app.services import X`` 的旧调用方；
新代码请直接 import 子包::

    from app.services.doubao import create_doubao_service
    from app.services.detection import detect_single_slot
    from app.services.component import fill_mapping_details
    from app.services.roi import get_page_rois
    from app.services.jobs import Step, process_job_pipeline
    from app.services.mq import ComponentDetectConsumer, publish_component_detect

所有调用必须显式迁移到子包——不要在 __init__ 里 re-export 全部符号。
"""
from __future__ import annotations

# 仅暴露 README 与最常用入口（保持顶层 API 极简，避免"业务代码乱 import services.X"）
from .jobs.pipeline import process_job_pipeline, run_real_pipeline
from .roi import (
    get_job_result,
    get_page_rois,
    get_slot_review_payload,
    render_preview_for_page,
    save_page_rois,
    save_slot_review,
)

__all__ = [
    "process_job_pipeline",
    "run_real_pipeline",
    "get_job_result",
    "get_page_rois",
    "get_slot_review_payload",
    "render_preview_for_page",
    "save_page_rois",
    "save_slot_review",
]