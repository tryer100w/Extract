"""ROI 服务（2026-08 重构后子包）.

子模块:
- query:    get_page_rois / get_job_result / build_page_groups / get_slot_review_payload /
            get_annotate_rotation + 异步包装（*_async）
- save:     save_page_rois / save_slot_review / save_annotate_rotation /
            normalize_slot_review_rois / build_corrected_slot_summary + 异步包装
- preview:  render_preview_for_page + map_roi_to_pdf + render_preview_for_page_async
- export:   export_rois_and_manifest

外部推荐用法（仅 ``__all__`` 内的 9 个高频符号可直接 import，剩余符号走显式子模块路径）::

    from app.services.roi import (
        get_page_rois, get_page_rois_async,
        save_page_rois, save_page_rois_async,
        save_slot_review, save_slot_review_async,
        get_slot_review_payload, render_preview_for_page, export_rois_and_manifest,
    )
    from app.services.roi.query import get_job_result, get_annotate_rotation
    from app.services.roi.save import save_annotate_rotation
    from app.services.roi.preview import render_preview_for_page_async

旧路径 ``from app.services.roi_service import ...`` 已移除，请直接 import 本子包。
"""
from __future__ import annotations

# query: KEEP 中的 get_page_rois / get_page_rois_async / get_slot_review_payload
# 其余 (get_job_result / get_job_result_async / build_page_groups /
#        get_slot_review_payload_async / get_annotate_rotation / get_annotate_rotation_async)
# 也通过 rebind 提供，因 roi_service.py shim 与 services/__init__.py 依赖它们，
# 调用方推荐改用 from app.services.roi.query import X 显式路径。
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
# save: KEEP 中的 save_page_rois / save_page_rois_async / save_slot_review / save_slot_review_async
# 其余 (save_annotate_rotation / save_annotate_rotation_async / normalize_slot_review_rois /
#        build_corrected_slot_summary) 同样 rebind 兼容 shim。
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
# preview: KEEP 中的 render_preview_for_page，其余 (map_roi_to_pdf / render_preview_for_page_async)
# rebind 兼容 shim。
from .preview import (
    map_roi_to_pdf,
    render_preview_for_page,
    render_preview_for_page_async,
)
# export: KEEP 中的 export_rois_and_manifest
from .export import export_rois_and_manifest

__all__ = [
    # query
    "get_page_rois",
    "get_page_rois_async",
    "get_slot_review_payload",
    # save
    "save_page_rois",
    "save_page_rois_async",
    "save_slot_review",
    "save_slot_review_async",
    # preview
    "render_preview_for_page",
    # export
    "export_rois_and_manifest",
]
