"""ROI 服务（2026-08 重构后子包）.

子模块:
- query:    get_page_rois / get_job_result / build_page_groups / get_slot_review_payload /
            get_annotate_rotation + 异步包装（*_async）
- save:     save_page_rois / save_slot_review / save_annotate_rotation /
            normalize_slot_review_rois / build_corrected_slot_summary + 异步包装
- preview:  render_preview_for_page + map_roi_to_pdf + render_preview_for_page_async
- export:   export_rois_and_manifest

外部推荐用法::

    from app.services.roi import (
        get_page_rois, get_job_result, get_slot_review_payload,
        save_page_rois, save_slot_review,
        render_preview_for_page, export_rois_and_manifest,
    )

旧路径 ``from app.services.roi_service import ...`` 通过 shim 继续工作。
"""
from __future__ import annotations

from .export import export_rois_and_manifest
from .preview import (
    map_roi_to_pdf,
    render_preview_for_page,
    render_preview_for_page_async,
)
from .query import (
    build_page_groups,
    get_annotate_rotation,
    get_annotate_rotation_async,
    get_job_result,
    get_job_result_async,
    get_page_rois,
    get_page_rois_async,
    get_slot_review_payload,
    get_slot_review_payload_async,
)
from .save import (
    build_corrected_slot_summary,
    normalize_slot_review_rois,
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