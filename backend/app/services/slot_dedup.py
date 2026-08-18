"""Shim for backward compat — real impl moved to app.services.detection.slot_dedup."""
from app.services.detection.slot_dedup import (  # noqa: F401
    DEFAULT_SLOT_CONTAINMENT_THRESHOLD,
    DEFAULT_SLOT_IOU_THRESHOLD,
    DedupResult,
    _bbox,
    _score,
    bbox_area,
    bbox_iou,
    containment_ratio,
    deduplicate_slots,
)
__all__ = [  # type: ignore
    "DedupResult",
    "bbox_area",
    "bbox_iou",
    "containment_ratio",
    "_bbox",
    "_score",
    "deduplicate_slots",
    "DEFAULT_SLOT_IOU_THRESHOLD",
    "DEFAULT_SLOT_CONTAINMENT_THRESHOLD",
]
