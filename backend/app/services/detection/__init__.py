"""仓位 + 元件检测（2026-08 重构后子包）.

子模块:
- pipeline:       run_real_component_pipeline + get_slot_result_data / get_component_result_data
- single_slot:    detect_single_slot（同步）+ detect_one_slot（MQ consumer 友好同步入口）
- batch_async:    detect_multiple_slots（async 入口）

外部推荐用法::

    from app.services.detection import (
        detect_single_slot, detect_one_slot,
        detect_multiple_slots, run_real_component_pipeline,
        get_slot_result_data, get_component_result_data,
    )

旧路径 ``from app.services.slot_detection import ...`` 仍可通过
``app/services/slot_detection.py`` shim 工作。
"""
from __future__ import annotations

from .batch_async import detect_multiple_slots
from .pipeline import (
    get_component_result_data,
    get_slot_result_data,
    run_real_component_pipeline,
)
from .single_slot import detect_one_slot, detect_single_slot

__all__ = [
    # 流水线 / 历史读取
    "run_real_component_pipeline",
    "get_slot_result_data",
    "get_component_result_data",
    # 单仓位同步
    "detect_single_slot",
    "detect_one_slot",
    # 多仓位异步
    "detect_multiple_slots",
]