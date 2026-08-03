from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .component_name import ComponentExcelRow
from .router import canonical_label


LABEL_RE = re.compile(r"^\s*工牌(?:标签|名称)\s*[:：]\s*(.+?)\s*$")
FIELD_RE = re.compile(r"^\s*(第一行|第二行|第三行|第四行|左上角|右上角|线路名)\s*[:：]\s*(.*?)\s*$")
FIELD_TO_ATTR = {
    "第一行": "line1",
    "第二行": "line2",
    "第三行": "line3",
    "第四行": "line4",
    "左上角": "top_left_corner",
    "右上角": "top_right_corner",
    "线路名": "top_right_corner",
}


@dataclass(frozen=True)
class DirectNameTemplate:
    label: str
    line1: str = ""
    line2: str = ""
    line3: str = ""
    line4: str = ""
    top_left_corner: str = ""
    top_right_corner: str = ""


def _clean_value(value: str) -> str:
    cleaned = str(value or "").strip()
    return "" if cleaned.upper() == "NULL" else cleaned


def _store_template(mapping: dict[str, DirectNameTemplate], label: str, fields: dict[str, str]) -> None:
    if not label:
        return
    canonical = canonical_label(label)
    mapping[canonical] = DirectNameTemplate(
        label=canonical,
        line1=fields.get("line1", ""),
        line2=fields.get("line2", ""),
        line3=fields.get("line3", ""),
        line4=fields.get("line4", ""),
        top_left_corner=fields.get("top_left_corner", ""),
        top_right_corner=fields.get("top_right_corner", ""),
    )


def load_direct_name_mapping(path: Path | str) -> dict[str, DirectNameTemplate]:
    mapping_path = Path(path)
    text = mapping_path.read_text(encoding="utf-8")
    mapping: dict[str, DirectNameTemplate] = {}
    current_label = ""
    fields: dict[str, str] = {}

    for line in text.splitlines():
        label_match = LABEL_RE.match(line)
        if label_match:
            _store_template(mapping, current_label, fields)
            current_label = label_match.group(1).strip()
            fields = {}
            continue
        field_match = FIELD_RE.match(line)
        if field_match:
            fields[FIELD_TO_ATTR[field_match.group(1)]] = _clean_value(field_match.group(2))
    _store_template(mapping, current_label, fields)
    return mapping


def direct_name_excel_row(
    label: str,
    mapping: dict[str, DirectNameTemplate],
    nearest_slot_id: str = "",
) -> tuple[dict[str, Any], str]:
    canonical = canonical_label(label)
    template = mapping.get(canonical)
    if template is None:
        row = ComponentExcelRow(
            sequence_number=nearest_slot_id,
            top_left_corner="",
            review_reason=f"標準元件映射缺失:{canonical}",
        )
        return row.__dict__, "missing_mapping"

    row = ComponentExcelRow(
        sequence_number=nearest_slot_id,
        line1=template.line1,
        line2=template.line2,
        line3=template.line3,
        line4=template.line4,
        top_left_corner="",
        top_right_corner=template.top_right_corner,
        review_reason="" if nearest_slot_id else "仓位缺失/识别不清楚",
    )
    return row.__dict__, "mapped"
