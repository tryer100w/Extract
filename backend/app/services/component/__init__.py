"""元件相关子包（2026-08 services 层重构）.

子模块:
- text:          元件文本规范化（normalize_component_text / simplify_specification / correct_slot_code）
- style:         元件风格(白底/黑底) 公共逻辑（STYLE_VALUES / normalize_jobs_style / style_matches_base /
                 resolve_final_style / is_meter_detection）
- mapping_fill:  元件映射后填充（fill_mapping_details / find_mapping_key / apply_mapping_entry /
                 filter_chinese_chars）
- io:            任务产物读取（resolve_job_dir / resolve_job_dir_by_id / read_*）
- api_factory:  ``_get_component_api_service``（私有 API 服务工厂）
- mapping_service: 元件映射表 CRUD + 缓存

外部推荐用法::

    from app.services.component import (
        fill_mapping_details, is_meter_detection,
        normalize_jobs_style, resolve_final_style,
        resolve_job_dir, resolve_job_dir_by_id,
        read_component_summary, read_component_detections,
    )
    from app.services.component.io import read_slot_summary
    from app.services.component.text import normalize_component_text

旧路径 ``from app.services.component_match import ...`` 通过 shim 继续工作，
**新代码请直接 import ``app.services.component`` 子包**。
"""
from __future__ import annotations

# style（提供 KEEP 中的 normalize_jobs_style / resolve_final_style / is_meter_detection）
from .style import (
    is_meter_detection,
    normalize_jobs_style,
    resolve_final_style,
)
# io（提供 KEEP 中的 resolve_job_dir / resolve_job_dir_by_id / read_component_summary / read_component_detections）
from .io import (
    read_component_detections,
    read_component_summary,
    resolve_job_dir,
    resolve_job_dir_by_id,
)
# mapping_fill（提供 KEEP 中的 fill_mapping_details）
from .mapping_fill import fill_mapping_details
# mapping_service（元件映射表 CRUD + 缓存，2026-08 重构从顶层迁入）
from . import mapping_service

__all__ = [
    # style
    "fill_mapping_details",
    "is_meter_detection",
    "normalize_jobs_style",
    "resolve_final_style",
    # io
    "resolve_job_dir",
    "resolve_job_dir_by_id",
    "read_component_summary",
    "read_component_detections",
]
