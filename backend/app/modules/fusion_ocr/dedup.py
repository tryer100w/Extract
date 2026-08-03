from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .router import canonical_label


DEFAULT_COMPONENT_IOU_THRESHOLD = 0.5
DEFAULT_SLOT_IOU_THRESHOLD = 0.6
DEFAULT_SLOT_CONTAINMENT_THRESHOLD = 0.85
MCCB_EQUIVALENT_LABELS = {"MCCB", "A_T_S", "ATS"}
SWITCH_CONFLICT_LABELS = {"F_SW", "SW"}
DEFAULT_UNIQUE_PER_SLOT_COMPONENT_LABELS = {
    "B_B_C",
    "30V_DC",
    "1_ON",
    "2_OFF",
    "3_TRIP",
    "4_RESET",
    "L_T",
    "SPACE",
    "L1_B",
    "L2_B",
    "L3_B",
    "CLP",
    "SUPPLY",
    "H",
    "T",
    "L3_A",
    "L2_A",
    "L1_A",
    "CONTROL_COMPARTMENT",
    "DPA",
    "DUMMY",
    "CABLE_COMPARTMENT",
    "M_A",
    "BUSDUCT_COMPARTMENT",
    "PFC",
    "ACB",
    "MCCB",
    "SW",
    "F_SW",
    "A_T_S",
}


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
    bbox = item.get("bbox_px") or item.get("bbox") or []
    return [int(round(float(value))) for value in bbox[:4]]


def _score(item: dict[str, Any]) -> float:
    try:
        return float(item.get("score") or item.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _label_key(label: str) -> str:
    canonical = canonical_label(label)
    if canonical in MCCB_EQUIVALENT_LABELS:
        return "MCCB"
    return canonical


def _semantic_label_key(label: str) -> str:
    canonical = canonical_label(label)
    return "A_T_S" if canonical == "ATS" else canonical


def _component_conflicts(kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    switch_labels = {
        canonical_label(str(item.get("label") or ""))
        for item in kept
        if canonical_label(str(item.get("label") or "")) in SWITCH_CONFLICT_LABELS
    }
    if len(switch_labels) <= 1:
        return []
    return [
        {
            "reason": "switch_type_conflict",
            "labels": sorted(switch_labels),
            "review_reason": "同时识别到F_SW和SW，请审核",
        }
    ]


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


def deduplicate_components_by_iou(
    detections: list[dict[str, Any]],
    iou_threshold: float = DEFAULT_COMPONENT_IOU_THRESHOLD,
) -> DedupResult:
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for original in sorted(detections, key=lambda item: _score(item), reverse=True):
        candidate = dict(original)
        candidate_label = canonical_label(str(candidate.get("label") or ""))
        candidate_key = _label_key(candidate_label)
        if candidate_label == "Components":
            kept.append(candidate)
            continue

        duplicate_of: dict[str, Any] | None = None
        for current in kept:
            current_label = canonical_label(str(current.get("label") or ""))
            if _label_key(current_label) != candidate_key:
                continue
            iou = bbox_iou(_bbox(candidate), _bbox(current))
            if iou >= iou_threshold:
                duplicate_of = {
                    "removed": candidate,
                    "kept": current,
                    "reason": "component_iou_duplicate",
                    "iou": round(iou, 4),
                    "dedup_key": candidate_key,
                }
                break

        if duplicate_of:
            removed.append(duplicate_of)
        else:
            kept.append(candidate)

    conflicts.extend(_component_conflicts(kept))

    return DedupResult(kept=kept, removed=removed, conflicts=conflicts)


def deduplicate_components_by_semantic_unique(
    detections: list[dict[str, Any]],
    unique_labels: list[str] | set[str] | tuple[str, ...] | None = None,
) -> DedupResult:
    configured_labels = unique_labels or DEFAULT_UNIQUE_PER_SLOT_COMPONENT_LABELS
    unique_keys = {_semantic_label_key(label) for label in configured_labels}
    items = [dict(item) for item in detections]
    grouped: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        key = _semantic_label_key(str(item.get("label") or ""))
        if key in unique_keys:
            grouped.setdefault(key, []).append(index)

    removed_indices: set[int] = set()
    removed: list[dict[str, Any]] = []
    for key, indices in grouped.items():
        if len(indices) <= 1:
            continue

        best_index = max(
            indices,
            key=lambda idx: (
                _score(items[idx]),
                bbox_area(_bbox(items[idx])),
                -idx,
            ),
        )
        best_item = items[best_index]
        for index in indices:
            if index == best_index:
                continue
            removed_indices.add(index)
            removed.append(
                {
                    "removed": items[index],
                    "kept": best_item,
                    "reason": "component_semantic_duplicate",
                    "dedup_key": key,
                    "rule": "unique_per_slot_keep_highest_score_then_larger_area",
                }
            )

    kept = [item for index, item in enumerate(items) if index not in removed_indices]
    return DedupResult(kept=kept, removed=removed, conflicts=_component_conflicts(kept))


def deduplicate_components(
    detections: list[dict[str, Any]],
    iou_threshold: float = DEFAULT_COMPONENT_IOU_THRESHOLD,
    mode: str = "iou",
    unique_labels: list[str] | set[str] | tuple[str, ...] | None = None,
) -> DedupResult:
    if str(mode or "").strip().lower() in {"semantic", "semantic_unique", "unique"}:
        return deduplicate_components_by_semantic_unique(detections, unique_labels=unique_labels)
    return deduplicate_components_by_iou(detections, iou_threshold=iou_threshold)
