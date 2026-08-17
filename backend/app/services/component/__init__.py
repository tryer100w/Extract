"""元件相关子包（2026-08 services 层重构）.

子模块:
- text:          元件文本规范化（normalize_component_text / simplify_specification / correct_slot_code）
- style:         元件风格(白底/黑底) 公共逻辑（STYLE_VALUES / normalize_jobs_style / style_matches_base /
                 resolve_final_style / is_meter_detection）
- mapping_fill:  元件映射后填充（fill_mapping_details / find_mapping_key / apply_mapping_entry /
                 filter_chinese_chars）。fill_mapping_details 业务上属元件匹配领域，
                 2026-08 重构从 ``DoubaoAPIService`` 越界代码迁回此处。
- io:            任务产物读取（resolve_job_dir / resolve_job_dir_by_id / read_*_summary /
                 read_*_detections / read_slot_crop_map / read_slot_bbox_map）
- api_factory:  ``_get_component_api_service``（私有 API 服务工厂）

外部推荐用法::

    from app.services.component import (
        normalize_component_text, simplify_specification, correct_slot_code,
        STYLE_VALUES, normalize_jobs_style, style_matches_base,
        resolve_final_style, is_meter_detection,
        fill_mapping_details, find_mapping_key, apply_mapping_entry,
        filter_chinese_chars,
        resolve_job_dir, resolve_job_dir_by_id,
        read_component_summary, read_component_detections,
        read_slot_summary, read_slot_detections,
        read_slot_crop_map, read_slot_bbox_map,
    )

旧路径 ``from app.services.component_match import ...`` 通过 shim 继续工作，
**新代码请直接 import ``app.services.component`` 子包**。
"""
from __future__ import annotations

# text
from .text import (
    correct_slot_code,
    normalize_component_text,
    simplify_specification,
)
# style
from .style import (
    STYLE_VALUES,
    is_meter_detection,
    normalize_jobs_style,
    resolve_final_style,
    style_matches_base,
)
# mapping_fill
from .mapping_fill import (
    apply_mapping_entry,
    fill_mapping_details,
    filter_chinese_chars,
    find_mapping_key,
)
# io
from .io import (
    read_component_detections,
    read_component_summary,
    read_slot_bbox_map,
    read_slot_crop_map,
    read_slot_detections,
    read_slot_summary,
    resolve_job_dir,
    resolve_job_dir_by_id,
)
# api_factory（私有；保留旧 import 路径兼容）
from .api_factory import _get_component_api_service

__all__ = [
    # text
    "normalize_component_text",
    "simplify_specification",
    "correct_slot_code",
    # style
    "STYLE_VALUES",
    "normalize_jobs_style",
    "style_matches_base",
    "resolve_final_style",
    "is_meter_detection",
    # mapping_fill
    "fill_mapping_details",
    "find_mapping_key",
    "apply_mapping_entry",
    "filter_chinese_chars",
    # io
    "resolve_job_dir",
    "resolve_job_dir_by_id",
    "read_component_summary",
    "read_component_detections",
    "read_slot_summary",
    "read_slot_detections",
    "read_slot_crop_map",
    "read_slot_bbox_map",
    # api_factory
    "_get_component_api_service",
]