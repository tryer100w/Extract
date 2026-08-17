"""向后兼容 shim（2026-08 services 层重构）.

历史背景：本文件原为 ~1230 行的"职位混合"模块，承载 3 个检测入口 + 2 个
历史读取函数 + 1 个全任务流水线，与"仓位/元件检测"职责关联但实现各自独立。

重构后已拆分到 ``app.services.detection`` 子包：
  - pipeline:    run_real_component_pipeline / get_slot_result_data / get_component_result_data
  - single_slot: detect_single_slot / detect_one_slot
  - batch_async: detect_multiple_slots

为保证存量调用方 ``from app.services.slot_detection import ...`` 继续工作，
本 shim 重新导出全部公开符号。新代码请直接 ``from app.services.detection import ...``。
"""
from __future__ import annotations

from app.services.detection import (
    detect_multiple_slots,
    detect_one_slot,
    detect_single_slot,
    get_component_result_data,
    get_slot_result_data,
    run_real_component_pipeline,
)

__all__ = [
    "detect_single_slot",
    "detect_one_slot",
    "detect_multiple_slots",
    "run_real_component_pipeline",
    "get_slot_result_data",
    "get_component_result_data",
]