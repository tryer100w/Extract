from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .component_name import (
    BREAKER_TERMS,
    ComponentExcelRow,
    build_chinese_name,
    build_english_name,
    extract_rec_texts,
    name_from_ocr,
    normalize_text,
    translate_object,
)


BREAKER_LABELS = set(BREAKER_TERMS)
CONTEXT_LABELS = {"ID", "LineName"}

WARNING_ZH = {
    "Current was not found.": "缺少电流",
    "Pole was not found.": "缺少极数",
    "ACB function was not found.": "缺少AACB功能描述（如INCOMING）",
}


@dataclass(frozen=True)
class Detection:
    detection_id: str
    label: str
    bbox: tuple[int, int, int, int]
    score: float = 0.0
    crop_path: str = ""


@dataclass
class OcrCleanResult:
    detection_id: str
    label: str
    raw_texts: list[str]
    cleaned_text: str
    fields: dict[str, str] = field(default_factory=dict)
    confidence: float | None = None


@dataclass
class CompartmentContext:
    compartment_image_path: str
    id_text: str
    line_name: str
    for_candidates: list[OcrCleanResult]
    detections: list[Detection]
    ocr_results: dict[str, OcrCleanResult]
    review_notes: list[str] = field(default_factory=list)


@dataclass
class BoundBreakerRow:
    detection_id: str
    label: str
    bbox: tuple[int, int, int, int]
    object_source: str
    excel_row: ComponentExcelRow
    name_result: dict[str, Any]


def clean_joined_text(raw_texts: list[str]) -> str:
    texts = [normalize_text(text) for text in raw_texts if str(text).strip()]
    return " ".join(texts).strip()


def clean_for_object(raw_texts: list[str]) -> str:
    cleaned_text = clean_joined_text(raw_texts)
    if not cleaned_text:
        return ""
    cleaned_text = re.sub(r"^\s*(?:FOR|FROM)\b\s*[:\-]?\s*", "", cleaned_text, flags=re.IGNORECASE)
    return cleaned_text.strip(" -_/:")


def normalize_id_text(raw_texts: list[str]) -> tuple[str, dict[str, str]]:
    joined = clean_joined_text(raw_texts)
    compact = re.sub(r"[^A-Z0-9#]", "", joined.upper())
    if compact in {"IH", "#IH"}:
        return "#1H", {"id_text": "#1H", "id_ocr_raw": joined, "id_normalized_rule": "ih_to_1h"}
    compact = compact.lstrip("#")
    match = re.search(r"(\d{1,2})([A-Z])", compact)
    if match:
        number = int(match.group(1))
        if 0 <= number <= 99:
            value = f"#{number}{match.group(2)}"
            return value, {"id_text": value, "id_ocr_raw": joined}
    return joined, {"id_text": joined, "id_ocr_raw": joined}


def clean_context_text(label: str, raw_texts: list[str]) -> tuple[str, dict[str, str]]:
    cleaned_text = clean_joined_text(raw_texts)
    if label == "ID":
        return normalize_id_text(raw_texts)
    if label == "LineName":
        return cleaned_text, {"line_name": cleaned_text}
    return cleaned_text, {}


def parse_detection(payload: dict[str, Any]) -> Detection:
    bbox = payload.get("bbox") or payload.get("bbox_px")
    if not isinstance(bbox, list | tuple) or len(bbox) != 4:
        raise ValueError(f"Detection {payload.get('detection_id')!r} must contain bbox with 4 numbers.")
    detection_id = str(payload.get("detection_id") or payload.get("id") or "")
    if not detection_id:
        raise ValueError("Detection must contain detection_id or id.")
    return Detection(
        detection_id=detection_id,
        label=str(payload.get("label") or ""),
        bbox=tuple(int(round(float(value))) for value in bbox),
        score=float(payload.get("score") or 0.0),
        crop_path=str(payload.get("crop_path") or ""),
    )


def extract_ocr_payload(input_payload: dict[str, Any], detection_id: str) -> dict[str, Any] | list[str]:
    ocr_results = input_payload.get("ocr_results") or {}
    if isinstance(ocr_results, dict) and detection_id in ocr_results:
        return ocr_results[detection_id]
    return []


def build_context(input_payload: dict[str, Any]) -> CompartmentContext:
    detections = [parse_detection(item) for item in input_payload.get("detections") or []]
    ocr_results: dict[str, OcrCleanResult] = {}
    review_notes: list[str] = []

    for detection in detections:
        raw_texts = extract_rec_texts(extract_ocr_payload(input_payload, detection.detection_id))
        if detection.label in CONTEXT_LABELS:
            cleaned_text, fields = clean_context_text(detection.label, raw_texts)
        else:
            cleaned_text, fields = clean_joined_text(raw_texts), {}
        ocr_results[detection.detection_id] = OcrCleanResult(
            detection_id=detection.detection_id,
            label=detection.label,
            raw_texts=raw_texts,
            cleaned_text=cleaned_text,
            fields=fields,
        )

    id_results = [ocr_results[d.detection_id] for d in detections if d.label == "ID"]
    line_results = [ocr_results[d.detection_id] for d in detections if d.label == "LineName"]
    for_candidates: list[OcrCleanResult] = []
    breaker_count = sum(1 for detection in detections if detection.label in BREAKER_LABELS)

    if len(id_results) > 1:
        review_notes.append("提醒：检测到多个仓号")
    if len(line_results) > 1:
        review_notes.append("报错：检测到多个线路名")
    if breaker_count > 1:
        review_notes.append("报错：检测到多个断路器，请审核")
    id_results = sorted(id_results, key=lambda item: next((d.bbox[3], d.bbox[2]) for d in detections if d.detection_id == item.detection_id), reverse=True)
    id_text = id_results[0].fields.get("id_text", id_results[0].cleaned_text) if id_results else ""
    line_name = line_results[0].fields.get("line_name", line_results[0].cleaned_text) if line_results else ""

    if not id_text:
        review_notes.append("仓位缺失/识别不清楚")
    elif not re.fullmatch(r"#[0-9]{1,2}[A-Z]", id_text):
        review_notes.append("仓号格式需人工确认")

    return CompartmentContext(
        compartment_image_path=str(input_payload.get("compartment_image_path") or ""),
        id_text=id_text,
        line_name=line_name,
        for_candidates=for_candidates,
        detections=detections,
        ocr_results=ocr_results,
        review_notes=review_notes,
    )


def join_for_candidates(context: CompartmentContext) -> str:
    objects = [
        candidate.fields.get("object_text", candidate.cleaned_text).strip()
        for candidate in context.for_candidates
        if candidate.fields.get("object_text", candidate.cleaned_text).strip()
    ]
    return " / ".join(objects)


def warnings_to_chinese(warnings: list[str]) -> list[str]:
    return [WARNING_ZH.get(warning, warning) for warning in warnings]


def split_excel_name_fields(
    device: str,
    current: str | None,
    pole: str | None,
    function: str | None,
    object_text: str,
) -> tuple[str, str, str, str]:
    english_prefix = build_english_name(
        device=device,
        current=current,
        pole=pole,
        function=function,
        object_text="",
    )
    chinese_prefix = build_chinese_name(
        device=device,
        current=current,
        pole=pole,
        function=function,
        object_text="",
    )
    if not object_text:
        return english_prefix, "", chinese_prefix, ""

    object_parts = [part.strip() for part in object_text.split(" / ") if part.strip()]
    translated_parts = [translate_object(part) for part in object_parts]
    return english_prefix, object_text, chinese_prefix, " / ".join(translated_parts)


def bind_breaker(context: CompartmentContext, breaker: Detection, sequence_number: str) -> BoundBreakerRow:
    ocr_payload = {"rec_texts": context.ocr_results[breaker.detection_id].raw_texts}
    result = name_from_ocr(breaker.label, ocr_payload)
    object_source = "local"

    if not result.object_text:
        if len(context.for_candidates) == 1:
            for_candidate = context.for_candidates[0]
            result.object_text = for_candidate.fields.get("object_text", for_candidate.cleaned_text)
            object_source = f"context:{for_candidate.detection_id}"
        elif len(context.for_candidates) > 1:
            result.object_text = join_for_candidates(context)
            object_source = "context:multiple_for"
        else:
            object_source = "missing"

    if result.object_text:
        result.english_name = build_english_name(
            device=result.normalized_label,
            current=result.current,
            pole=result.pole,
            function=result.function,
            object_text=result.object_text,
        )
        result.chinese_name = build_chinese_name(
            device=result.normalized_label,
            current=result.current,
            pole=result.pole,
            function=result.function,
            object_text=result.object_text,
        )

    review_reasons = list(context.review_notes)
    review_reasons.extend(warnings_to_chinese(result.warnings))
    line1, line2, line3, line4 = split_excel_name_fields(
        device=result.normalized_label,
        current=result.current,
        pole=result.pole,
        function=result.function,
        object_text=result.object_text,
    )

    excel_row = ComponentExcelRow(
        sequence_number=sequence_number,
        line1=line1,
        line2=line2,
        line3=line3,
        line4=line4,
        top_left_corner=context.id_text,
        top_right_corner=context.line_name,
        review_reason="；".join(dict.fromkeys(reason for reason in review_reasons if reason)),
    )
    return BoundBreakerRow(
        detection_id=breaker.detection_id,
        label=breaker.label,
        bbox=breaker.bbox,
        object_source=object_source,
        excel_row=excel_row,
        name_result=asdict(result),
    )


def bind_compartment(input_payload: dict[str, Any]) -> dict[str, Any]:
    context = build_context(input_payload)
    breaker_detections = [detection for detection in context.detections if detection.label in BREAKER_LABELS]
    rows = [bind_breaker(context, breaker, sequence_number=context.id_text) for breaker in breaker_detections]
    return {
        "compartment_image_path": context.compartment_image_path,
        "context": {
            "id_text": context.id_text,
            "line_name": context.line_name,
            "review_notes": context.review_notes,
        },
        "rows": [asdict(row) for row in rows],
    }
