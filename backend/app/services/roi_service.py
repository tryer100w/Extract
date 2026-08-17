"""向后兼容 shim（2026-08 services 层重构）.

历史背景：本文件原为 ~719 行的"5 类功能混在一起"模块：query / save / preview / export
全在一个文件。重构后已拆到 ``app.services.roi`` 子包：
  - query:    读操作（get_page_rois / get_job_result / get_slot_review_payload / ...）
  - save:     写操作（save_page_rois / save_slot_review / save_annotate_rotation / ...）
  - preview:  PDF → PNG 预览渲染
  - export:   ROI PNG 序列 + manifest.json 导出

为保证存量调用方 ``from app.services.roi_service import ...`` 继续工作，
本 shim 重新导出全部公开符号。**新代码请直接 import ``app.services.roi`` 子包**。
"""
from __future__ import annotations

from app.services.roi import (
    build_corrected_slot_summary,
    build_page_groups,
    export_rois_and_manifest,
    get_annotate_rotation,
    get_annotate_rotation_async,
    get_job_result,
    get_job_result_async,
    get_page_rois,
    get_page_rois_async,
    get_slot_review_payload,
    get_slot_review_payload_async,
    map_roi_to_pdf,
    normalize_slot_review_rois,
    render_preview_for_page,
    render_preview_for_page_async,
    save_annotate_rotation,
    save_annotate_rotation_async,
    save_page_rois,
    save_page_rois_async,
    save_slot_review,
    save_slot_review_async,
)

__all__ = [
    # query
    "get_page_rois", "get_page_rois_async",
    "get_job_result", "get_job_result_async",
    "build_page_groups",
    "get_slot_review_payload", "get_slot_review_payload_async",
    "get_annotate_rotation", "get_annotate_rotation_async",
    # save
    "save_page_rois", "save_page_rois_async",
    "save_slot_review", "save_slot_review_async",
    "save_annotate_rotation", "save_annotate_rotation_async",
    "normalize_slot_review_rois",
    "build_corrected_slot_summary",
    # preview
    "render_preview_for_page", "render_preview_for_page_async",
    "map_roi_to_pdf",
    # export
    "export_rois_and_manifest",
]