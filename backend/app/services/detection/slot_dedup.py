"""仓位检测结果去重.

按 bbox IoU / containment 剔除 YOLO 模型对同一仓位的重复检测框。

被 services/yolo_runners.py 调用,用于 YOLO 仓位检测后的去重步骤。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


DEFAULT_SLOT_IOU_THRESHOLD = 0.6
DEFAULT_SLOT_CONTAINMENT_THRESHOLD = 0.85


@dataclass
class DedupResult:
    kept: list[dict[str, Any]]
    removed: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)


def bbox_area(bbox: list[int] | tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = [float(value) for value in bbox]
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def bbox_iou(a: list[int] | tuple[int, int, int, int], b: list[int] | tuple[int, int, int, int]) -> float:
    ax0, ay0, ax1, ay1 = [float(value) for value in a]
    bx0, by0, bx1, by1 = [float(value) for value in b]
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    inter = bbox_area([ix0, iy0, ix1, iy1])
    if inter <= 0:
        return 0.0
    union = bbox_area(a) + bbox_area(b) - inter
    return inter / union if union > 0 else 0.0


def containment_ratio(outer: list[int] | tuple[int, int, int, int], inner: list[int] | tuple[int, int, int, int]) -> float:
    ox0, oy0, ox1, oy1 = [float(value) for value in outer]
    ix0, iy0, ix1, iy1 = [float(value) for value in inner]
    inter = bbox_area([max(ox0, ix0), max(oy0, iy0), min(ox1, ix1), min(oy1, iy1)])
    inner_area = bbox_area(inner)
    return inter / inner_area if inner_area > 0 else 0.0


def _bbox(item: dict[str, Any]) -> list[int]:
    bbox = item.get("bbox_2d") or item.get("bbox_px") or []
    if not bbox:
        raise ValueError(f"missing bbox in item: {item}")
    return [int(round(float(value))) for value in bbox]


def _score(item: dict[str, Any]) -> float:
    return float(item.get("score") or 0.0)


def deduplicate_slots(
    detections: list[dict[str, Any]],
    iou_threshold: float = DEFAULT_SLOT_IOU_THRESHOLD,
    containment_threshold: float = DEFAULT_SLOT_CONTAINMENT_THRESHOLD,
) -> DedupResult:
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    for original in sorted(detections, key=lambda item: _score(item), reverse=True):
        candidate = dict(original)
        candidate_bbox = _bbox(candidate)
        discard: dict[str, Any] | None = None
        replace_index: int | None = None

        for index, current in enumerate(kept):
            current_bbox = _bbox(current)
            iou = bbox_iou(candidate_bbox, current_bbox)
            candidate_contains_current = containment_ratio(candidate_bbox, current_bbox)
            current_contains_candidate = containment_ratio(current_bbox, candidate_bbox)
            if iou >= iou_threshold:
                discard = {
                    "removed": candidate,
                    "kept": current,
                    "reason": "slot_iou_duplicate",
                    "iou": round(iou, 4),
                }
                break
            if candidate_contains_current >= containment_threshold and bbox_area(candidate_bbox) > bbox_area(current_bbox):
                replace_index = index
                removed.append(
                    {
                        "removed": current,
                        "kept": candidate,
                        "reason": "slot_contained_by_larger",
                        "containment": round(candidate_contains_current, 4),
                    }
                )
                break
            if current_contains_candidate >= containment_threshold:
                discard = {
                    "removed": candidate,
                    "kept": current,
                    "reason": "slot_contained_by_kept",
                    "containment": round(current_contains_candidate, 4),
                }
                break

        if discard:
            removed.append(discard)
            continue
        if replace_index is not None:
            kept[replace_index] = candidate
        else:
            kept.append(candidate)

    return DedupResult(kept=kept, removed=removed)
