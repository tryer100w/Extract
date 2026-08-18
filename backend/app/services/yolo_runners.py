"""Shim for backward compat — real impl moved to app.services.detection.yolo_runners."""
from app.services.detection.yolo_runners import (  # noqa: F401
    _resolve_inference_device,
    build_real_slot_summary,
    load_component_yolo_model,
    load_slot_yolo_model,
    run_real_slot_pipeline,
    sort_detections_reading_order,
)
__all__ = [  # type: ignore
    "_resolve_inference_device",
    "run_real_slot_pipeline",
    "build_real_slot_summary",
    "load_slot_yolo_model",
    "load_component_yolo_model",
    "sort_detections_reading_order",
]
