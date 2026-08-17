"""向后兼容 shim（2026-08 services 层重构）.

历史背景：本文件原为 ~1170 行的"元件相关公共契约"模块，承载 5 类职责：
  1. 文本处理（normalize_component_text / simplify_specification / correct_slot_code）
  2. 元件风格(style) 公共逻辑（STYLE_VALUES / normalize_jobs_style / style_matches_base /
     resolve_final_style / is_meter_detection）
  3. 元件检测 API 服务工厂（_get_component_api_service）
  4. 任务产物读取公共辅助（resolve_job_dir / read_*_summary / read_*_detections /
     read_slot_crop/bbox_map）
  5. 元件映射后填充（fill_mapping_details / find_mapping_key / apply_mapping_entry /
     filter_chinese_chars）——2026-08 重构从 DoubaoAPIService 迁入

重构后已拆分到 ``app.services.component`` 子包：
  - text:          文本处理
  - style:         元件风格
  - mapping_fill:  元件映射后填充
  - io:            任务产物读取
  - api_factory:   API 服务工厂

为保证存量调用方 ``from app.services.component_match import ...`` 继续工作，
本 shim 重新导出全部公开符号 + 私有符号（保持完全向后兼容）。
**新代码请直接 import ``app.services.component`` 子包**。
"""
from __future__ import annotations

# 文本处理
from app.services.component.text import (
    correct_slot_code,
    normalize_component_text,
    simplify_specification,
)

# 元件风格
from app.services.component.style import (
    STYLE_VALUES,
    is_meter_detection,
    normalize_jobs_style,
    resolve_final_style,
    style_matches_base,
)

# 元件映射后填充（含 2026-08 从 DoubaoAPIService 迁入的 fill_mapping_details 等）
from app.services.component.mapping_fill import (
    apply_mapping_entry,
    fill_mapping_details,
    filter_chinese_chars,
    find_mapping_key,
)

# 任务产物读取
from app.services.component.io import (
    read_component_detections,
    read_component_summary,
    read_slot_bbox_map,
    read_slot_crop_map,
    read_slot_detections,
    read_slot_summary,
    resolve_job_dir,
    resolve_job_dir_by_id,
)

# API 服务工厂（私有；旧路径仍可 import）
from app.services.component.api_factory import _get_component_api_service


__all__ = [
    # 文本处理
    "normalize_component_text",
    "simplify_specification",
    "correct_slot_code",
    # 元件风格
    "STYLE_VALUES",
    "normalize_jobs_style",
    "style_matches_base",
    "resolve_final_style",
    "is_meter_detection",
    # API 服务工厂（私有）
    "_get_component_api_service",
    # 任务产物读取
    "resolve_job_dir",
    "resolve_job_dir_by_id",
    "read_component_summary",
    "read_component_detections",
    "read_slot_summary",
    "read_slot_detections",
    "read_slot_crop_map",
    "read_slot_bbox_map",
    # 元件映射后填充
    "fill_mapping_details",
    "find_mapping_key",
    "apply_mapping_entry",
    "filter_chinese_chars",
]