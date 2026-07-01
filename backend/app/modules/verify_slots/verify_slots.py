#仓位识别验证
import argparse
import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np


CODE_RE = re.compile(r"^#\d{1,2}[A-Z]$")
DIGITS = "0123456789"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
CHARSET = "#" + DIGITS + LETTERS
LINE_EXTRACTION_SCALES: Tuple[Tuple[float, float], ...] = (
    (0.018, 0.055),
    (0.028, 0.085),
)
THICK_LINE_KERNEL_THICKNESS = 3
MORPH_CLOSE_KERNEL = (5, 5)
MORPH_DILATE_KERNEL = (3, 3)
PROJECTION_SMOOTH_RATIO = 0.020
PROJECTION_MIN_THRESHOLD = 0.12
PROJECTION_SEPARATOR_THRESHOLD = 0.58
PROJECTION_RUN_MAX_GAP = 2
PROJECTION_SEPARATOR_EDGE_MARGIN_RATIO = 0.08
PROJECTION_SEPARATOR_MIN_SIDE_DENSITY = 0.010
PROJECTION_VALLEY_EDGE_MARGIN_RATIO = 0.18
PROJECTION_VALLEY_MAX_RATIO = 0.55
PROJECTION_VALLEY_MIN_SIDE_DENSITY = 0.035
SPLIT_MIN_CHILD_RATIO = 0.18
SPLIT_SEPARATOR_PAD = 2
LABEL_PATCH_SCALE = 6.0
LABEL_PATCH_WINDOWS: Tuple[Tuple[str, Tuple[float, float, float, float]], ...] = (
    ("right_bottom", (0.60, 0.72, 0.99, 0.995)),
    ("bottom_center", (0.28, 0.72, 0.78, 0.995)),
    ("bottom_band", (0.18, 0.70, 0.99, 0.995)),
)
LABEL_CLUSTER_SEARCH_WINDOW = (0.20, 0.62, 0.99, 0.995)
LABEL_WINDOW_PRIORITY = {name: idx for idx, (name, _) in enumerate(LABEL_PATCH_WINDOWS)}
LABEL_RESULT_PRIORITY = {"cluster_bottom": 0, **{name: idx + 1 for idx, (name, _) in enumerate(LABEL_PATCH_WINDOWS)}}
FIXED_LABEL_RESCUE_WINDOWS: Tuple[Tuple[str, Tuple[int, int, int, int]], ...] = (
    ("fixed_72x44_r8_b6", (72, 44, 8, 6)),
    ("fixed_80x50_r8_b6", (80, 50, 8, 6)),
    ("fixed_88x56_r8_b6", (88, 56, 8, 6)),
)
FIXED_LABEL_RESCUE_FAILURES = {"too_few_components", "component_count_out_of_range", "classification_failed"}
FIXED_LABEL_RESCUE_MIN_CONFIDENCE = 0.60
FIXED_LABEL_RESCUE_ALLOWED_TOUCHES = 1


@dataclass
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def w(self) -> int:
        return max(0, self.x1 - self.x0)

    @property
    def h(self) -> int:
        return max(0, self.y1 - self.y0)

    @property
    def area(self) -> int:
        return self.w * self.h

    def clip(self, width: int, height: int) -> "Box":
        return Box(
            max(0, self.x0),
            max(0, self.y0),
            min(width, self.x1),
            min(height, self.y1),
        )

    def iou(self, other: "Box") -> float:
        ix0 = max(self.x0, other.x0)
        iy0 = max(self.y0, other.y0)
        ix1 = min(self.x1, other.x1)
        iy1 = min(self.y1, other.y1)
        iw = max(0, ix1 - ix0)
        ih = max(0, iy1 - iy0)
        inter = iw * ih
        if inter <= 0:
            return 0.0
        union = self.area + other.area - inter
        return inter / max(1, union)

    def contains_ratio(self, other: "Box") -> float:
        ix0 = max(self.x0, other.x0)
        iy0 = max(self.y0, other.y0)
        ix1 = min(self.x1, other.x1)
        iy1 = min(self.y1, other.y1)
        iw = max(0, ix1 - ix0)
        ih = max(0, iy1 - iy0)
        inter = iw * ih
        return inter / max(1, other.area)


@dataclass
class CharComponent:
    box: Box
    mask: np.ndarray


@dataclass
class SlotRecord:
    image_name: str
    slot_index: int
    bbox: Box
    slot_category: str
    ocr_status: str
    recognized_code: str
    confidence: float
    status: str
    failure_reason: str
    component_count: int
    label_position: str
    classification_reasons: str
    area_ratio: float
    aspect: float
    fill_ratio: float
    border_ratio: float
    width_ratio: float
    height_ratio: float
    slot_crop_path: str
    label_crop_path: str


@dataclass
class CandidateBox:
    box: Box
    area_ratio: float
    aspect: float
    fill_ratio: float
    border_ratio: float
    width_ratio: float
    height_ratio: float
    x_ratio: float
    y_ratio: float
    filter_reasons: List[str]
    thin_ratio: float = 0.0
    thick_ratio: float = 0.0
    horizontal_line_count: int = 0
    vertical_line_count: int = 0
    horizontal_length_sum: float = 0.0
    vertical_length_sum: float = 0.0
    best_separator_axis: str = ""
    best_separator_score: float = 0.0
    best_separator_pos: int = -1
    best_valley_axis: str = ""
    best_valley_score: float = 0.0
    best_valley_pos: int = -1
    split_source: str = ""


@dataclass
class LabelReadResult:
    position: str
    patch_box: Box
    label_patch: np.ndarray
    label_binary: np.ndarray
    components: List[CharComponent]
    recognized_code: str
    confidence: float
    failure_reason: str

    @property
    def component_count(self) -> int:
        return len(self.components)


@dataclass
class LineLayers:
    bw: np.ndarray
    h_map: np.ndarray
    v_map: np.ndarray
    thin_map: np.ndarray
    thick_map: np.ndarray
    line_map_raw: np.ndarray
    line_map: np.ndarray


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def normalize_mask(mask: np.ndarray, size: int = 40) -> np.ndarray:
    ys, xs = np.where(mask > 0)
    canvas = np.zeros((size, size), dtype=np.uint8)
    if ys.size == 0 or xs.size == 0:
        return canvas
    crop = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    h, w = crop.shape
    scale = min((size - 6) / max(1, w), (size - 6) / max(1, h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_NEAREST)
    x0 = (size - nw) // 2
    y0 = (size - nh) // 2
    canvas[y0 : y0 + nh, x0 : x0 + nw] = resized
    return canvas


def render_char_templates(size: int = 40) -> Dict[str, List[np.ndarray]]:
    templates: Dict[str, List[np.ndarray]] = {}
    font_faces = [
        cv2.FONT_HERSHEY_SIMPLEX,
        cv2.FONT_HERSHEY_DUPLEX,
        cv2.FONT_HERSHEY_PLAIN,
    ]
    scales = [1.5, 1.8, 2.0, 2.2]
    thicknesses = [1, 2]
    for char in CHARSET:
        variants: List[np.ndarray] = []
        for font_face in font_faces:
            for scale in scales:
                for thickness in thicknesses:
                    canvas = np.zeros((96, 96), dtype=np.uint8)
                    text = char
                    text_size, baseline = cv2.getTextSize(text, font_face, scale, thickness)
                    x = max(2, (canvas.shape[1] - text_size[0]) // 2)
                    y = max(text_size[1] + 2, (canvas.shape[0] + text_size[1]) // 2)
                    cv2.putText(canvas, text, (x, y), font_face, scale, 255, thickness, lineType=cv2.LINE_AA)
                    binary = cv2.threshold(canvas, 16, 255, cv2.THRESH_BINARY)[1]
                    variants.append(normalize_mask(binary, size=size))
        templates[char] = variants
    return templates


def build_line_map(gray: np.ndarray) -> np.ndarray:
    height, width = gray.shape
    bw = cv2.threshold(gray, 215, 255, cv2.THRESH_BINARY_INV)[1]

    maps: List[np.ndarray] = []
    for h_ratio, v_ratio in ((0.018, 0.055), (0.028, 0.085)):
        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, int(round(width * h_ratio))), 1))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, int(round(height * v_ratio)))))
        h_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, h_kernel)
        v_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, v_kernel)
        maps.append(cv2.bitwise_or(h_lines, v_lines))

    line_map = maps[0]
    for extra in maps[1:]:
        line_map = cv2.bitwise_or(line_map, extra)
    line_map = cv2.morphologyEx(
        line_map,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
        iterations=1,
    )
    line_map = cv2.dilate(line_map, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    return line_map


def compute_border_ratio(line_crop: np.ndarray) -> float:
    if line_crop.size == 0:
        return 0.0
    height, width = line_crop.shape
    band = max(1, int(round(min(height, width) * 0.04)))
    border_pixels = np.concatenate(
        [
            line_crop[:band, :].ravel(),
            line_crop[-band:, :].ravel(),
            line_crop[:, :band].ravel(),
            line_crop[:, -band:].ravel(),
        ]
    )
    if border_pixels.size == 0:
        return 0.0
    return float((border_pixels > 0).mean())


def collect_candidate_reasons(
    box: Box,
    roi_width: int,
    roi_height: int,
    fill_ratio: float,
    border_ratio: float,
    include_position_rules: bool = True,
) -> List[str]:
    reasons: List[str] = []
    aspect = box.w / max(1, box.h)
    area_ratio = box.area / max(1, roi_width * roi_height)
    x_ratio = box.x0 / max(1, roi_width)
    y_ratio = box.y0 / max(1, roi_height)

    if box.w < roi_width * 0.03:
        reasons.append("w_too_small")
    if box.h < roi_height * 0.06:
        reasons.append("h_too_small")
    if box.w > roi_width * 0.30:
        reasons.append("w_too_large")
    if box.h > roi_height * 0.48:
        reasons.append("h_too_large")
    if include_position_rules and y_ratio < 0.10:
        reasons.append("y_too_high")
    if include_position_rules and y_ratio > 0.92:
        reasons.append("y_too_low")
    if area_ratio < 0.0010:
        reasons.append("area_ratio_small")
    if aspect < 0.25:
        reasons.append("aspect_too_narrow")
    if aspect > 6.0:
        reasons.append("aspect_too_wide")
    if fill_ratio < 0.035:
        reasons.append("fill_too_sparse")
    if fill_ratio > 0.38:
        reasons.append("fill_too_dense")
    if border_ratio > 0.45:
        reasons.append("border_too_dense")
    return reasons


def build_crop_candidate(
    slot_gray: np.ndarray,
    roi_width: int,
    roi_height: int,
) -> CandidateBox:
    line_map = build_line_map(slot_gray)
    height, width = slot_gray.shape
    box = Box(0, 0, width, height)
    fill_ratio = float((line_map > 0).mean()) if line_map.size else 0.0
    border_ratio = compute_border_ratio(line_map)
    return CandidateBox(
        box=box,
        area_ratio=box.area / max(1, roi_width * roi_height),
        aspect=box.w / max(1, box.h),
        fill_ratio=fill_ratio,
        border_ratio=border_ratio,
        width_ratio=box.w / max(1, roi_width),
        height_ratio=box.h / max(1, roi_height),
        x_ratio=0.0,
        y_ratio=0.0,
        filter_reasons=collect_candidate_reasons(
            box=box,
            roi_width=roi_width,
            roi_height=roi_height,
            fill_ratio=fill_ratio,
            border_ratio=border_ratio,
            include_position_rules=False,
        ),
    )


def detect_candidate_boxes(gray: np.ndarray) -> Tuple[np.ndarray, List[CandidateBox]]:
    line_map = build_line_map(gray)
    contours, _ = cv2.findContours(line_map, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    height, width = gray.shape

    candidates: List[CandidateBox] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        box = Box(x, y, x + w, y + h)
        area_ratio = box.area / max(1, width * height)
        aspect = box.w / max(1, box.h)
        line_crop = line_map[y : y + h, x : x + w]
        fill_ratio = float((line_crop > 0).mean())
        border_ratio = compute_border_ratio(line_crop)
        width_ratio = box.w / max(1, width)
        height_ratio = box.h / max(1, height)
        x_ratio = box.x0 / max(1, width)
        y_ratio = box.y0 / max(1, height)

        candidates.append(
            CandidateBox(
                box=box,
                area_ratio=area_ratio,
                aspect=aspect,
                fill_ratio=fill_ratio,
                border_ratio=border_ratio,
                width_ratio=width_ratio,
                height_ratio=height_ratio,
                x_ratio=x_ratio,
                y_ratio=y_ratio,
                filter_reasons=collect_candidate_reasons(
                    box=box,
                    roi_width=width,
                    roi_height=height,
                    fill_ratio=fill_ratio,
                    border_ratio=border_ratio,
                    include_position_rules=True,
                ),
            )
        )

    candidates.sort(key=lambda item: (item.box.y0, item.box.x0, item.box.area))
    return line_map, candidates


def extract_label_patch(
    slot_gray: np.ndarray,
    window: Tuple[float, float, float, float],
) -> Tuple[np.ndarray, Box]:
    height, width = slot_gray.shape
    x0 = int(round(width * window[0]))
    y0 = int(round(height * window[1]))
    x1 = int(round(width * window[2]))
    y1 = int(round(height * window[3]))
    return extract_label_patch_from_box(slot_gray, Box(x0, y0, x1, y1))


def extract_label_patch_from_box(
    slot_gray: np.ndarray,
    patch_box: Box,
) -> Tuple[np.ndarray, Box]:
    height, width = slot_gray.shape
    patch_box = patch_box.clip(width, height)
    if patch_box.x1 <= patch_box.x0 or patch_box.y1 <= patch_box.y0:
        return np.zeros((1, 1), dtype=slot_gray.dtype), Box(
            patch_box.x0,
            patch_box.y0,
            max(patch_box.x0 + 1, patch_box.x1),
            max(patch_box.y0 + 1, patch_box.y1),
        )
    patch = slot_gray[patch_box.y0 : patch_box.y1, patch_box.x0 : patch_box.x1]
    if patch.size == 0:
        return np.zeros((1, 1), dtype=slot_gray.dtype), Box(
            patch_box.x0,
            patch_box.y0,
            max(patch_box.x0 + 1, patch_box.x1),
            max(patch_box.y0 + 1, patch_box.y1),
        )
    patch = cv2.resize(patch, None, fx=LABEL_PATCH_SCALE, fy=LABEL_PATCH_SCALE, interpolation=cv2.INTER_CUBIC)
    return patch, patch_box


def read_slot_label(
    slot_gray: np.ndarray,
    templates: Dict[str, List[np.ndarray]],
) -> LabelReadResult:
    best_result: Optional[LabelReadResult] = None
    best_rank: Optional[Tuple[int, float, int, int, int]] = None

    localized = localize_code_like_label_patch(slot_gray=slot_gray, templates=templates)
    candidate_results: List[LabelReadResult] = []
    if localized is not None:
        candidate_results.append(localized)

    for name, window in LABEL_PATCH_WINDOWS:
        label_patch, patch_box = extract_label_patch(slot_gray, window)
        label_binary = build_label_binary(label_patch)
        components = extract_char_components(label_binary)
        recognized_code, confidence, failure_reason = decode_slot_code(components, templates)
        valid_code = bool(recognized_code and not failure_reason)
        candidate_results.append(
            LabelReadResult(
                position=name,
                patch_box=patch_box,
                label_patch=label_patch,
                label_binary=label_binary,
                components=components,
                recognized_code=recognized_code if valid_code else "",
                confidence=confidence if valid_code else 0.0,
                failure_reason="" if valid_code else failure_reason,
            )
        )

    for result in candidate_results:
        rank = score_label_result(result)
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_result = result

    if best_result is None:
        return LabelReadResult(
            position="none",
            patch_box=Box(0, 0, 1, 1),
            label_patch=np.zeros((1, 1), dtype=slot_gray.dtype),
            label_binary=np.zeros((1, 1), dtype=np.uint8),
            components=[],
            recognized_code="",
            confidence=0.0,
            failure_reason="no_label_patch",
        )
    return best_result


def score_label_result(result: LabelReadResult) -> Tuple[int, float, int, int, int]:
    valid_code = bool(result.recognized_code and not result.failure_reason)
    return (
        2 if valid_code else 1 if len(result.components) >= 2 else 0,
        result.confidence,
        len(result.components),
        -LABEL_RESULT_PRIORITY.get(result.position, 99),
        -result.patch_box.area,
    )


def extract_fixed_label_patch(
    slot_gray: np.ndarray,
    spec: Tuple[int, int, int, int],
) -> Tuple[np.ndarray, Box]:
    patch_w, patch_h, margin_right, margin_bottom = spec
    height, width = slot_gray.shape
    x1 = max(1, width - margin_right)
    y1 = max(1, height - margin_bottom)
    x0 = max(0, x1 - patch_w)
    y0 = max(0, y1 - patch_h)
    return extract_label_patch_from_box(slot_gray, Box(x0, y0, x1, y1))


def count_component_edge_touches(
    components: Sequence[CharComponent],
    image_shape: Tuple[int, int],
    margin: int = 2,
) -> int:
    height, width = image_shape[:2]
    touch_count = 0
    for component in components:
        if (
            component.box.x0 <= margin
            or component.box.y0 <= margin
            or component.box.x1 >= width - margin
            or component.box.y1 >= height - margin
        ):
            touch_count += 1
    return touch_count


def is_strong_single_slot_candidate(candidate: CandidateBox) -> bool:
    return (
        0.018 <= candidate.width_ratio <= 0.12
        and 0.018 <= candidate.height_ratio <= 0.20
        and 0.00045 <= candidate.area_ratio <= 0.020
        and 0.32 <= candidate.aspect <= 4.9
        and candidate.fill_ratio <= 0.24
        and candidate.border_ratio <= 0.22
        and "aspect_too_wide" not in candidate.filter_reasons
        and "aspect_too_narrow" not in candidate.filter_reasons
        and "border_too_dense" not in candidate.filter_reasons
        and "merged_like" not in candidate.filter_reasons
    )


def should_try_fixed_label_rescue(candidate: CandidateBox, label_result: LabelReadResult) -> bool:
    if label_result.recognized_code:
        return False
    if label_result.failure_reason not in FIXED_LABEL_RESCUE_FAILURES:
        return False
    if label_result.component_count < 2:
        return False
    if label_result.position not in {"right_bottom", "cluster_bottom"}:
        return False
    return is_strong_single_slot_candidate(candidate)


def read_fixed_label_rescue(
    slot_gray: np.ndarray,
    templates: Dict[str, List[np.ndarray]],
) -> Optional[LabelReadResult]:
    best_result: Optional[LabelReadResult] = None
    best_rank: Optional[Tuple[int, float, int, int]] = None

    for name, spec in FIXED_LABEL_RESCUE_WINDOWS:
        label_patch, patch_box = extract_fixed_label_patch(slot_gray, spec)
        label_binary = build_label_binary(label_patch)
        components = extract_char_components(label_binary)
        recognized_code, confidence, failure_reason = decode_slot_code(components, templates)
        if failure_reason or not recognized_code:
            continue
        if len(components) not in (3, 4):
            continue
        if confidence < FIXED_LABEL_RESCUE_MIN_CONFIDENCE:
            continue
        edge_touches = count_component_edge_touches(components, label_binary.shape)
        if edge_touches > FIXED_LABEL_RESCUE_ALLOWED_TOUCHES:
            continue

        result = LabelReadResult(
            position=f"fixed_rescue_{name}",
            patch_box=patch_box,
            label_patch=label_patch,
            label_binary=label_binary,
            components=components,
            recognized_code=recognized_code,
            confidence=confidence,
            failure_reason="",
        )
        rank = (
            1 if len(components) == 3 else 0,
            confidence,
            -edge_touches,
            -patch_box.area,
        )
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_result = result
    return best_result


def build_label_binary(label_patch: np.ndarray) -> np.ndarray:
    if label_patch.size == 0 or min(label_patch.shape[:2]) < 2:
        return np.zeros((1, 1), dtype=np.uint8)
    label_patch = np.ascontiguousarray(label_patch.astype(np.uint8, copy=False))
    try:
        enhanced = cv2.GaussianBlur(label_patch, (3, 3), 0)
    except cv2.error:
        return np.zeros((1, 1), dtype=np.uint8)
    enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(enhanced)
    block_size = 31 if min(label_patch.shape[:2]) >= 31 else max(15, min(label_patch.shape[:2]) | 1)
    binary = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block_size,
        6,
    )
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)))
    binary = cv2.dilate(binary, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
    return binary


def extract_char_components(binary: np.ndarray) -> List[CharComponent]:
    height, width = binary.shape
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    components: List[CharComponent] = []

    for label_idx in range(1, num_labels):
        x, y, w, h, area = stats[label_idx]
        if area < max(12, int(width * height * 0.0005)):
            continue
        if w < width * 0.02 or h < height * 0.09:
            continue
        if w > width * 0.42 or h > height * 0.88:
            continue
        mask = (labels[y : y + h, x : x + w] == label_idx).astype(np.uint8) * 255
        components.append(CharComponent(box=Box(x, y, x + w, y + h), mask=mask))

    if not components:
        return []

    max_bottom = max(component.box.y1 for component in components)
    bottom_band = max_bottom - int(round(height * 0.24))
    filtered = [
        component
        for component in components
        if component.box.y1 >= bottom_band and component.box.x0 >= width * 0.30
    ]
    if not filtered:
        filtered = components

    filtered.sort(key=lambda component: (component.box.x0, component.box.y0))
    if len(filtered) > 5:
        filtered = filtered[-5:]
    return filtered


def extract_zone_components(binary: np.ndarray) -> List[CharComponent]:
    height, width = binary.shape
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    components: List[CharComponent] = []
    for label_idx in range(1, num_labels):
        x, y, w, h, area = stats[label_idx]
        if area < max(10, int(width * height * 0.0003)):
            continue
        if w < max(8, int(round(width * 0.010))) or h < max(10, int(round(height * 0.07))):
            continue
        if w > width * 0.25 or h > height * 0.75:
            continue
        mask = (labels[y : y + h, x : x + w] == label_idx).astype(np.uint8) * 255
        components.append(CharComponent(box=Box(x, y, x + w, y + h), mask=mask))
    components.sort(key=lambda component: (component.box.x0, component.box.y0))
    return components


def rough_decode_components(
    components: Sequence[CharComponent],
    templates: Dict[str, List[np.ndarray]],
) -> Tuple[str, float]:
    if len(components) < 2 or len(components) > 5:
        return "", 0.0

    first_char, first_score = classify_component(components[0].mask, "#", templates)
    decode_start = 1
    hash_penalty = 1.0
    if first_char != "#" or first_score < 0.10:
        decode_start = 0
        hash_penalty = 0.72

    remain = components[decode_start:]
    if len(remain) < 2 or len(remain) > 3:
        return "", 0.0

    digit_count = len(remain) - 1
    chars: List[str] = ["#"]
    scores: List[float] = [first_score if decode_start == 1 else 0.20]
    for idx, component in enumerate(remain):
        allowed_chars = DIGITS if idx < digit_count else LETTERS
        char, score = classify_component(component.mask, allowed_chars, templates)
        chars.append(char)
        scores.append(score)
        if score < 0.08:
            return "", 0.0
    return "".join(chars), float(sum(scores) / len(scores)) * hash_penalty


def localize_code_like_label_patch(
    slot_gray: np.ndarray,
    templates: Dict[str, List[np.ndarray]],
) -> Optional[LabelReadResult]:
    zone_patch, zone_box = extract_label_patch(slot_gray, LABEL_CLUSTER_SEARCH_WINDOW)
    zone_binary = build_label_binary(zone_patch)
    zone_components = extract_zone_components(zone_binary)
    if len(zone_components) < 2:
        return None

    zone_height, zone_width = zone_binary.shape
    best_cluster: Optional[Tuple[Tuple[int, int, float, int, int], Box]] = None
    max_cluster_size = min(5, len(zone_components))
    for start_idx in range(len(zone_components)):
        for end_idx in range(start_idx + 1, min(len(zone_components), start_idx + max_cluster_size)):
            cluster = zone_components[start_idx : end_idx + 1]
            max_gap = 0
            for left_component, right_component in zip(cluster, cluster[1:]):
                max_gap = max(max_gap, right_component.box.x0 - left_component.box.x1)
            if max_gap > int(round(zone_width * 0.18)):
                continue

            left = min(component.box.x0 for component in cluster)
            top = min(component.box.y0 for component in cluster)
            right = max(component.box.x1 for component in cluster)
            bottom = max(component.box.y1 for component in cluster)
            cluster_box = Box(left, top, right, bottom)
            cluster_width = cluster_box.w
            cluster_height = cluster_box.h
            if cluster_width < max(24, int(round(zone_width * 0.06))):
                continue
            if cluster_width > int(round(zone_width * 0.65)):
                continue
            if cluster_height > int(round(zone_height * 0.80)):
                continue

            bottoms = [component.box.y1 for component in cluster]
            baseline_spread = max(bottoms) - min(bottoms)
            touch_count = sum(
                int(component.box.x0 <= 1)
                + int(component.box.y0 <= 1)
                + int(component.box.x1 >= zone_width - 1)
                + int(component.box.y1 >= zone_height - 1)
                for component in cluster
            )
            rough_code, rough_score = rough_decode_components(cluster, templates)
            count = len(cluster)
            rank = (
                1 if count in (3, 4) else 0,
                1 if rough_code else 0,
                rough_score,
                -touch_count,
                -baseline_spread,
            )
            if best_cluster is None or rank > best_cluster[0]:
                best_cluster = (rank, cluster_box)

    if best_cluster is None:
        return None

    cluster_box = best_cluster[1]
    cluster_box = Box(
        max(0, cluster_box.x0 - 12),
        max(0, cluster_box.y0 - 12),
        min(zone_width, cluster_box.x1 + 12),
        min(zone_height, cluster_box.y1 + 12),
    )
    abs_box = Box(
        zone_box.x0 + int(np.floor(cluster_box.x0 / LABEL_PATCH_SCALE)),
        zone_box.y0 + int(np.floor(cluster_box.y0 / LABEL_PATCH_SCALE)),
        zone_box.x0 + int(np.ceil(cluster_box.x1 / LABEL_PATCH_SCALE)),
        zone_box.y0 + int(np.ceil(cluster_box.y1 / LABEL_PATCH_SCALE)),
    ).clip(slot_gray.shape[1], slot_gray.shape[0])
    label_patch, patch_box = extract_label_patch_from_box(slot_gray, abs_box)
    label_binary = build_label_binary(label_patch)
    components = extract_char_components(label_binary)
    recognized_code, confidence, failure_reason = decode_slot_code(components, templates)
    valid_code = bool(recognized_code and not failure_reason)
    return LabelReadResult(
        position="cluster_bottom",
        patch_box=patch_box,
        label_patch=label_patch,
        label_binary=label_binary,
        components=components,
        recognized_code=recognized_code if valid_code else "",
        confidence=confidence if valid_code else 0.0,
        failure_reason="" if valid_code else failure_reason,
    )


def mask_similarity(query_mask: np.ndarray, template_mask: np.ndarray) -> float:
    q = query_mask > 0
    t = template_mask > 0
    union = np.logical_or(q, t).sum()
    if union == 0:
        return 0.0
    inter = np.logical_and(q, t).sum()
    q_d = cv2.dilate(query_mask, np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
    t_d = cv2.dilate(template_mask, np.ones((3, 3), dtype=np.uint8), iterations=1) > 0
    union_d = np.logical_or(q_d, t_d).sum()
    inter_d = np.logical_and(q_d, t_d).sum()
    soft_score = inter_d / max(1, union_d)
    return 0.65 * (inter / union) + 0.35 * soft_score


def classify_component(mask: np.ndarray, allowed_chars: str, templates: Dict[str, List[np.ndarray]]) -> Tuple[str, float]:
    normalized = normalize_mask(mask, size=40)
    best_char = ""
    best_score = -1.0
    for char in allowed_chars:
        for template in templates[char]:
            score = mask_similarity(normalized, template)
            if score > best_score:
                best_score = score
                best_char = char
    return best_char, best_score


def decode_slot_code(components: Sequence[CharComponent], templates: Dict[str, List[np.ndarray]]) -> Tuple[str, float, str]:
    if not components:
        return "", 0.0, "no_label_components"

    if len(components) < 3:
        return "", 0.0, "too_few_components"
    if len(components) > 5:
        return "", 0.0, "too_many_components"

    first_char, first_score = classify_component(components[0].mask, "#", templates)
    decode_start = 1
    hash_penalty = 1.0
    if first_char != "#" or first_score < 0.18:
        decode_start = 0
        hash_penalty = 0.78

    remain = components[decode_start:]
    if len(remain) < 2 or len(remain) > 3:
        return "", 0.0, "component_count_out_of_range"

    best_code = ""
    best_score = -1.0
    for digit_count in (1, 2):
        letter_count = len(remain) - digit_count
        if letter_count != 1:
            continue

        chars: List[str] = ["#"]
        scores: List[float] = [first_score if decode_start == 1 else 0.20]
        valid = True

        for idx, component in enumerate(remain):
            if idx < digit_count:
                char, score = classify_component(component.mask, DIGITS, templates)
            else:
                char, score = classify_component(component.mask, LETTERS, templates)
            chars.append(char)
            scores.append(score)
            if score < 0.14:
                valid = False
                break

        if not valid:
            continue

        code = "".join(chars)
        avg_score = float(sum(scores) / len(scores)) * hash_penalty
        if avg_score > best_score:
            best_code = code
            best_score = avg_score

    if not best_code:
        return "", 0.0, "classification_failed"
    if not CODE_RE.fullmatch(best_code):
        return best_code, best_score, "regex_mismatch"
    if best_score < 0.22:
        return best_code, best_score, "low_confidence"
    return best_code, best_score, ""


def classify_slot_candidate(
    candidate: CandidateBox,
    label_result: LabelReadResult,
) -> Tuple[str, str, List[str]]:
    reasons: List[str] = list(candidate.filter_reasons)
    fixed_rescue = label_result.position.startswith("fixed_rescue_")

    if label_result.component_count == 0:
        reasons.append("no_label_components")
    elif label_result.component_count < 2:
        reasons.append("label_components_weak")
    elif label_result.component_count >= 3:
        reasons.append("label_signal_present")

    if label_result.position:
        reasons.append(f"label_{label_result.position}")
    if label_result.failure_reason:
        reasons.append(f"ocr_{label_result.failure_reason}")

    has_code = bool(label_result.recognized_code)
    label_signal = has_code or label_result.component_count >= 2
    merged_like = (
        candidate.area_ratio >= 0.14
        or candidate.width_ratio >= 0.32
        or candidate.height_ratio >= 0.42
    )
    single_slot_geom = (
        candidate.width_ratio >= 0.018
        and candidate.height_ratio >= 0.018
        and candidate.area_ratio >= 0.00045
        and 0.32 <= candidate.aspect <= 4.9
        and candidate.fill_ratio <= 0.34
    )
    severe_error = (
        candidate.width_ratio < 0.012
        or candidate.height_ratio < 0.012
        or candidate.area_ratio < 0.00025
        or candidate.aspect > 6.5
        or candidate.aspect < 0.18
        or candidate.fill_ratio > 0.42
        or (candidate.height_ratio < 0.025 and candidate.aspect > 4.5)
        or (candidate.border_ratio > 0.45 and not label_signal)
    )

    if merged_like:
        reasons.append("merged_like")
    if severe_error:
        reasons.append("non_slot_geometry")

    if has_code and not merged_like and single_slot_geom:
        if fixed_rescue:
            reasons.append("fixed_rescue_code")
            return "cantake", "review", reasons
        return "correct", "ok", reasons

    if merged_like and (
        label_result.component_count >= 3
        or has_code
        or (0.06 <= candidate.fill_ratio <= 0.22 and candidate.border_ratio >= 0.05)
    ):
        return "cantake", "review", reasons

    if severe_error:
        return "error", "rejected", reasons

    if (
        single_slot_geom
        and label_result.component_count >= 2
        and candidate.fill_ratio <= 0.20
        and candidate.border_ratio <= 0.20
    ):
        return "cantake", "review", reasons

    reasons.append("slot_geom_not_confirmed")
    return "error", "rejected", reasons


def classify_slot_crop(
    slot_gray: np.ndarray,
    roi_width: int,
    roi_height: int,
    templates: Dict[str, List[np.ndarray]],
) -> Tuple[CandidateBox, LabelReadResult, str, str, List[str]]:
    candidate = build_crop_candidate(slot_gray=slot_gray, roi_width=roi_width, roi_height=roi_height)
    label_result = read_slot_label(slot_gray=slot_gray, templates=templates)
    if should_try_fixed_label_rescue(candidate=candidate, label_result=label_result):
        fixed_rescue_result = read_fixed_label_rescue(slot_gray=slot_gray, templates=templates)
        if fixed_rescue_result is not None:
            label_result = fixed_rescue_result
    slot_category, ocr_status, class_reasons = classify_slot_candidate(candidate=candidate, label_result=label_result)
    return candidate, label_result, slot_category, ocr_status, class_reasons


def deduplicate_records(records: Sequence[SlotRecord]) -> List[SlotRecord]:
    priority = {"correct": 0, "cantake": 1, "error": 2}
    ordered = sorted(
        records,
        key=lambda item: (
            priority.get(item.slot_category, 9),
            -dedup_label_quality(item)[0],
            -dedup_label_quality(item)[1],
            -dedup_label_quality(item)[2],
            -dedup_label_quality(item)[3],
            -item.confidence,
            item.bbox.area,
            item.bbox.y0,
            item.bbox.x0,
        ),
    )
    kept: List[SlotRecord] = []
    for record in ordered:
        duplicate = False
        for existing in kept:
            if record.bbox.iou(existing.bbox) >= 0.90:
                duplicate = True
                break
            if record.bbox.contains_ratio(existing.bbox) >= 0.985 or existing.bbox.contains_ratio(record.bbox) >= 0.985:
                duplicate = True
                break
        if not duplicate:
            kept.append(record)

    kept.sort(key=lambda item: (item.bbox.y0, item.bbox.x0))
    return kept


def dedup_label_quality(record: SlotRecord) -> Tuple[int, int, int, int]:
    component_rank = {
        3: 5,
        4: 4,
        2: 3,
        5: 2,
        1: 1,
        0: 0,
    }.get(record.component_count, 0)
    failure_rank = {
        "": 5,
        "low_confidence": 4,
        "classification_failed": 3,
        "component_count_out_of_range": 2,
        "too_few_components": 1,
        "no_label_components": 0,
    }.get(record.failure_reason, 0)
    reasons = set(filter(None, record.classification_reasons.split("|")))
    return (
        1 if record.recognized_code else 0,
        component_rank,
        failure_rank,
        0 if "border_too_dense" in reasons else 1,
    )


def save_label_debug(label_patch: np.ndarray, binary: np.ndarray, components: Sequence[CharComponent], out_path: Path) -> None:
    label_patch = np.ascontiguousarray(label_patch.astype(np.uint8, copy=False))
    binary = np.ascontiguousarray(binary.astype(np.uint8, copy=False))
    if label_patch.ndim != 2:
        label_patch = cv2.cvtColor(label_patch, cv2.COLOR_BGR2GRAY)
    if binary.ndim != 2:
        binary = cv2.cvtColor(binary, cv2.COLOR_BGR2GRAY)
    if label_patch.shape != binary.shape:
        binary = cv2.resize(binary, (label_patch.shape[1], label_patch.shape[0]), interpolation=cv2.INTER_NEAREST)

    debug = cv2.cvtColor(label_patch, cv2.COLOR_GRAY2BGR)
    overlay = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
    overlay[:, :, 1] = np.maximum(overlay[:, :, 1], binary)
    try:
        debug = cv2.addWeighted(debug, 0.85, overlay, 0.25, 0.0)
    except cv2.error:
        debug = cv2.cvtColor(label_patch, cv2.COLOR_GRAY2BGR)
    for idx, component in enumerate(components, start=1):
        cv2.rectangle(
            debug,
            (component.box.x0, component.box.y0),
            (component.box.x1, component.box.y1),
            (0, 0, 255),
            2,
        )
        cv2.putText(
            debug,
            str(idx),
            (component.box.x0, max(18, component.box.y0 - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 0, 0),
            1,
        )
    cv2.imwrite(str(out_path), debug)


def process_image(
    image_path: Path,
    output_dir: Path,
    templates: Dict[str, List[np.ndarray]],
) -> Tuple[dict, List[SlotRecord]]:
    image = cv2.imread(str(image_path))
    if image is None:
        raise RuntimeError(f"Failed to read image: {image_path}")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    roi_height, roi_width = gray.shape
    _, candidates = detect_candidate_boxes(gray)

    slot_crops_dir = output_dir / "slot_crops" / image_path.stem
    label_crops_dir = output_dir / "label_crops" / image_path.stem
    grouped_dir = output_dir / "grouped"
    ensure_dir(slot_crops_dir)
    ensure_dir(label_crops_dir)
    ensure_dir(grouped_dir / "correct" / image_path.stem)
    ensure_dir(grouped_dir / "cantake" / image_path.stem)
    ensure_dir(grouped_dir / "error" / image_path.stem)

    raw_records: List[SlotRecord] = []
    for candidate_idx, candidate in enumerate(candidates, start=1):
        box = candidate.box
        slot_crop = image[box.y0 : box.y1, box.x0 : box.x1]
        slot_gray = gray[box.y0 : box.y1, box.x0 : box.x1]
        label_result = read_slot_label(slot_gray=slot_gray, templates=templates)
        if should_try_fixed_label_rescue(candidate=candidate, label_result=label_result):
            fixed_rescue_result = read_fixed_label_rescue(slot_gray=slot_gray, templates=templates)
            if fixed_rescue_result is not None:
                label_result = fixed_rescue_result
        slot_category, ocr_status, class_reasons = classify_slot_candidate(
            candidate=candidate,
            label_result=label_result,
        )
        status = slot_category

        slot_crop_path = slot_crops_dir / f"{candidate_idx:03d}.png"
        label_crop_path = label_crops_dir / f"{candidate_idx:03d}.png"
        cv2.imwrite(str(slot_crop_path), slot_crop)
        save_label_debug(label_result.label_patch, label_result.label_binary, label_result.components, label_crop_path)
        category_slot_path = grouped_dir / slot_category / image_path.stem / f"{candidate_idx:03d}.png"
        cv2.imwrite(str(category_slot_path), slot_crop)

        raw_records.append(
            SlotRecord(
                image_name=image_path.name,
                slot_index=candidate_idx,
                bbox=box,
                slot_category=slot_category,
                ocr_status=ocr_status,
                recognized_code=label_result.recognized_code,
                confidence=label_result.confidence,
                status=status,
                failure_reason=label_result.failure_reason,
                component_count=label_result.component_count,
                label_position=label_result.position,
                classification_reasons="|".join(class_reasons),
                area_ratio=candidate.area_ratio,
                aspect=candidate.aspect,
                fill_ratio=candidate.fill_ratio,
                border_ratio=candidate.border_ratio,
                width_ratio=candidate.width_ratio,
                height_ratio=candidate.height_ratio,
                slot_crop_path=str(slot_crop_path),
                label_crop_path=str(label_crop_path),
            )
        )

    deduped = deduplicate_records(raw_records)
    for idx, record in enumerate(deduped, start=1):
        record.slot_index = idx

    debug_image = image.copy()
    for record in deduped:
        color = {
            "correct": (0, 180, 0),
            "cantake": (0, 165, 255),
            "error": (0, 0, 255),
        }.get(record.slot_category, (255, 255, 0))
        cv2.rectangle(
            debug_image,
            (record.bbox.x0, record.bbox.y0),
            (record.bbox.x1, record.bbox.y1),
            color,
            3 if record.slot_category == "correct" else 2,
        )
        caption = record.recognized_code if record.recognized_code else record.slot_category.upper()
        cv2.putText(
            debug_image,
            f"{record.slot_index}:{record.slot_category[:1].upper()}:{caption}",
            (record.bbox.x0 + 4, max(22, record.bbox.y0 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.60,
            color,
            2,
        )

    ensure_dir(output_dir / "debug")
    debug_path = output_dir / "debug" / f"{image_path.stem}_debug.png"
    cv2.imwrite(str(debug_path), debug_image)

    correct_count = sum(1 for record in deduped if record.slot_category == "correct")
    cantake_count = sum(1 for record in deduped if record.slot_category == "cantake")
    error_count = sum(1 for record in deduped if record.slot_category == "error")
    slot_like_count = correct_count + cantake_count
    image_meta = {
        "image_name": image_path.name,
        "image_path": str(image_path),
        "candidate_count_raw": len(candidates),
        "candidate_count_final": len(deduped),
        "slot_like_count": slot_like_count,
        "correct_count": correct_count,
        "cantake_count": cantake_count,
        "error_count": error_count,
        "recognized_count": correct_count,
        "failed_count": cantake_count + error_count,
        "debug_path": str(debug_path),
    }
    return image_meta, deduped


def resolve_input_images(input_dir: Path, glob_pattern: str, sample_list: Optional[Path], limit: int) -> List[Path]:
    if sample_list is not None:
        lines = [line.strip() for line in sample_list.read_text(encoding="utf-8").splitlines()]
        paths = [Path(line) for line in lines if line and not line.startswith("#")]
        images = [path for path in paths if path.exists()]
    else:
        images = sorted(input_dir.glob(glob_pattern))

    if limit > 0:
        images = images[:limit]
    return images


def write_summary(
    output_dir: Path,
    image_summaries: Sequence[dict],
    records: Sequence[SlotRecord],
    args: argparse.Namespace,
) -> None:
    summary_csv = output_dir / "summary.csv"
    with summary_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "image_name",
                "slot_index",
                "bbox_x0",
                "bbox_y0",
                "bbox_x1",
                "bbox_y1",
                "slot_category",
                "ocr_status",
                "recognized_code",
                "confidence",
                "status",
                "failure_reason",
                "component_count",
                "label_position",
                "classification_reasons",
                "area_ratio",
                "aspect",
                "fill_ratio",
                "border_ratio",
                "width_ratio",
                "height_ratio",
                "slot_crop_path",
                "label_crop_path",
            ]
        )
        for record in records:
            writer.writerow(
                [
                    record.image_name,
                    record.slot_index,
                    record.bbox.x0,
                    record.bbox.y0,
                    record.bbox.x1,
                    record.bbox.y1,
                    record.slot_category,
                    record.ocr_status,
                    record.recognized_code,
                    f"{record.confidence:.4f}",
                    record.status,
                    record.failure_reason,
                    record.component_count,
                    record.label_position,
                    record.classification_reasons,
                    f"{record.area_ratio:.6f}",
                    f"{record.aspect:.4f}",
                    f"{record.fill_ratio:.4f}",
                    f"{record.border_ratio:.4f}",
                    f"{record.width_ratio:.4f}",
                    f"{record.height_ratio:.4f}",
                    record.slot_crop_path,
                    record.label_crop_path,
                ]
            )

    payload = {
        "config": {
            "input_dir": str(args.input_dir),
            "glob": args.glob,
            "sample_list": str(args.sample_list) if args.sample_list else None,
            "limit": args.limit,
            "output_dir": str(args.output_dir),
        },
        "images": list(image_summaries),
        "records": [
            {
                "image_name": record.image_name,
                "slot_index": record.slot_index,
                "bbox": asdict(record.bbox),
                "slot_category": record.slot_category,
                "ocr_status": record.ocr_status,
                "recognized_code": record.recognized_code,
                "confidence": record.confidence,
                "status": record.status,
                "failure_reason": record.failure_reason,
                "component_count": record.component_count,
                "label_position": record.label_position,
                "classification_reasons": record.classification_reasons,
                "area_ratio": record.area_ratio,
                "aspect": record.aspect,
                "fill_ratio": record.fill_ratio,
                "border_ratio": record.border_ratio,
                "width_ratio": record.width_ratio,
                "height_ratio": record.height_ratio,
                "slot_crop_path": record.slot_crop_path,
                "label_crop_path": record.label_crop_path,
            }
            for record in records
        ],
    }
    (output_dir / "summary.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    run_log = {
        "decision": "geometry_first_then_local_ocr",
        "notes": [
            "先高召回保留所有矩形候选，再做仓位后分类，不再用前置硬筛选直接丢弃候选。",
            "当前输出分为 correct / cantake / error 三类，便于人工复核和后续规则学习。",
            "仓号读取优先看右下角，必要时回退到正下方，再用严格格式 ^#\\d{1,2}[A-Z]$ 收敛 correct。",
            "当前环境没有在项目 Python 中集成 OCR 引擎，因此仍使用受限字符集模板匹配 + 局部字符切分做 MVP。",
            "如果后续在更多 ROI 上发现低对比度仓号读不稳，优先回到 PDF 做更高 DPI ROI 渲染，而不是先上超分。",
        ],
    }
    (output_dir / "run_log.json").write_text(json.dumps(run_log, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify slot segmentation and slot-code reading on ROI images.")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(r"D:\Projects\001yolo\datasets\cad_components_det\roi_pages_all"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(r"D:\Projects\001yolo\tests\test_pics\slot_mvp"),
    )
    parser.add_argument("--glob", default="*.png")
    parser.add_argument("--sample-list", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ensure_dir(args.output_dir)
    images = resolve_input_images(args.input_dir, args.glob, args.sample_list, args.limit)
    if not images:
        raise SystemExit("No ROI images found for verification.")

    templates = render_char_templates()
    image_summaries: List[dict] = []
    all_records: List[SlotRecord] = []
    for image_path in images:
        image_summary, records = process_image(image_path=image_path, output_dir=args.output_dir, templates=templates)
        image_summaries.append(image_summary)
        all_records.extend(records)
        print(
            f"[OK] {image_path.name}: final={image_summary['candidate_count_final']} "
            f"slot_like={image_summary['slot_like_count']} "
            f"correct={image_summary['correct_count']} cantake={image_summary['cantake_count']} "
            f"error={image_summary['error_count']}"
        )

    write_summary(args.output_dir, image_summaries, all_records, args)


if __name__ == "__main__":
    main()
