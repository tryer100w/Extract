from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable


CURRENT_RE = re.compile(r"(?<![A-Z0-9-])(\d{2,5})\s*A\b", re.IGNORECASE)
CURRENT_TOKEN_RE = re.compile(r"^(\d{2,5})\s*A$", re.IGNORECASE)

POLE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b4\s*P(?:O|0)LE\b", re.IGNORECASE), "4 POLE"),
    (re.compile(r"\bTPN\b", re.IGNORECASE), "TPN"),
    (re.compile(r"\bDP\b", re.IGNORECASE), "DP"),
]

FUNCTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bINCOMING\b", re.IGNORECASE), "INCOMING"),
    (re.compile(r"\bSECTION\b", re.IGNORECASE), "SECTION"),
    (re.compile(r"\bSUB\s*[- ]\s*MAIN\b", re.IGNORECASE), "SUB-MAIN"),
    (re.compile(r"\bBYPASS\b", re.IGNORECASE), "BYPASS"),
]

BREAKER_TERMS = {
    "MCCB": "MCCB",
    "A_T_S": "MCCB",
    "ACB": "ACB",
    "F_SW": "F/SW",
    "SW": "SW",
}

POLE_ZH = {
    "TPN": "三相",
    "4 POLE": "四極",
    "DP": "雙極",
}

DEVICE_ZH = {
    "MCCB": "模殼斷路器",
    "ACB": "空氣斷路器",
    "F/SW": "熔絲開關",
    "SW": "刀掣開關",
}

FUNCTION_ZH = {
    "INCOMING": "來電總掣",
    "SECTION": "中間",
    "SUB-MAIN": "分段",
    "BYPASS": "旁路",
}

OBJECT_ZH = {
    "NORMAL SUPPLY": "正常供電",
    "CLP SMART METERING": "中華電力智能電錶",
}


@dataclass
class ComponentNameResult:
    yolo_label: str
    normalized_label: str
    routed_to_ocr: bool
    rec_texts: list[str]
    current: str | None = None
    pole: str | None = None
    function: str | None = None
    object_text: str = ""
    english_name: str = ""
    chinese_name: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass
class ComponentExcelRow:
    sequence_number: str = ""
    line1: str = ""
    line2: str = ""
    line3: str = ""
    line4: str = ""
    top_left_corner: str = ""
    top_right_corner: str = ""
    review_reason: str = ""


def normalize_text(text: Any) -> str:
    value = str(text).strip().upper()
    value = value.replace("／", "/").replace("_", " ")
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\b4\s*(?:P(?:O|0)LE)\b", "4 POLE", value)
    value = re.sub(r"\bSUB\s*[- ]\s*MAIN\b", "SUB-MAIN", value)
    value = value.replace("F SW", "F/SW")
    return value.strip()


def route_by_yolo_label(label: str) -> tuple[bool, str | None]:
    if label in BREAKER_TERMS:
        return True, label
    return False, None


def extract_rec_texts(ocr_payload: dict[str, Any] | list[str]) -> list[str]:
    if isinstance(ocr_payload, list):
        return [str(item) for item in ocr_payload]
    if "rec_texts" in ocr_payload:
        return [str(item) for item in ocr_payload.get("rec_texts") or []]
    if "ocr_result" in ocr_payload:
        return extract_rec_texts(ocr_payload["ocr_result"])
    return []


def first_match(patterns: Iterable[tuple[re.Pattern[str], str]], texts: list[str]) -> str | None:
    for text in texts:
        for pattern, normalized in patterns:
            if pattern.search(text):
                return normalized
    return None


def extract_current(texts: list[str]) -> str | None:
    for text in texts:
        match = CURRENT_TOKEN_RE.match(text)
        if match:
            return f"{match.group(1)}A"
    for text in texts:
        match = CURRENT_RE.search(text)
        if match:
            return f"{match.group(1)}A"
    return None


def strip_object_prefix_noise(text: str) -> str:
    cleaned = CURRENT_RE.sub(" ", text)
    for pattern, _ in POLE_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = re.sub(r"\b(?:MCCB|ACB|F_SW|SW)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_/")
    return cleaned


def extract_object(texts: list[str]) -> str:
    for text in texts:
        match = re.search(r"\b(?:FOR|FROM)\b\s*[:\-]?\s*(.+)$", text, re.IGNORECASE)
        if match:
            return strip_object_prefix_noise(match.group(1))
    return ""


def build_english_name(
    device: str,
    current: str | None,
    pole: str | None,
    function: str | None,
    object_text: str,
) -> str:
    parts: list[str] = []
    if current:
        parts.append(current)
    if pole:
        parts.append(pole)
    if function and device == "ACB":
        parts.append(function)
    parts.append(device)

    relation = "FROM" if device == "ACB" and function == "INCOMING" else "FOR"
    parts.append(relation)
    if object_text:
        parts.append(object_text)
    return " ".join(parts)


def translate_object(object_text: str) -> str:
    if not object_text:
        return ""
    normalized = normalize_text(object_text)
    if normalized in OBJECT_ZH:
        return OBJECT_ZH[normalized]
    words = normalized.split()
    translated_words = [OBJECT_ZH.get(word, word) for word in words]
    return " ".join(translated_words)


def build_chinese_name(
    device: str,
    current: str | None,
    pole: str | None,
    function: str | None,
    object_text: str,
) -> str:
    parts: list[str] = []
    if current:
        parts.append(current)
    if pole:
        parts.append(POLE_ZH.get(pole, pole))
    if function and device == "ACB":
        parts.append(FUNCTION_ZH.get(function, function))
    parts.append(DEVICE_ZH.get(device, device))

    relation = "由" if device == "ACB" and function == "INCOMING" else "供"
    name = "".join(parts) + relation
    translated_object = translate_object(object_text)
    if translated_object:
        name += translated_object
    return name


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


def name_from_ocr(yolo_label: str, ocr_payload: dict[str, Any] | list[str]) -> ComponentNameResult:
    routed, normalized_label = route_by_yolo_label(yolo_label)
    rec_texts = extract_rec_texts(ocr_payload)
    normalized_texts = [normalize_text(text) for text in rec_texts if str(text).strip()]

    result = ComponentNameResult(
        yolo_label=yolo_label,
        normalized_label=normalized_label or "",
        routed_to_ocr=routed,
        rec_texts=normalized_texts,
    )
    if not routed or normalized_label is None:
        result.warnings.append(f"Label {yolo_label!r} is not routed to the OCR naming chain.")
        return result

    device = BREAKER_TERMS[normalized_label]
    result.normalized_label = device
    result.current = extract_current(normalized_texts)
    result.pole = first_match(POLE_PATTERNS, normalized_texts)
    result.function = first_match(FUNCTION_PATTERNS, normalized_texts) if device == "ACB" else None
    result.object_text = extract_object(normalized_texts)

    if result.current is None:
        result.warnings.append("Current was not found.")
    if result.pole is None:
        result.warnings.append("Pole was not found.")
    if device == "ACB" and result.function is None:
        result.warnings.append("ACB function was not found.")

    result.english_name = build_english_name(
        device=device,
        current=result.current,
        pole=result.pole,
        function=result.function,
        object_text=result.object_text,
    )
    result.chinese_name = build_chinese_name(
        device=device,
        current=result.current,
        pole=result.pole,
        function=result.function,
        object_text=result.object_text,
    )
    return result
