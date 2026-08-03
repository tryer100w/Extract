from __future__ import annotations

from .context_binding import bind_compartment
from .dedup import DedupResult, deduplicate_components, deduplicate_slots
from .direct_name import direct_name_excel_row, load_direct_name_mapping
from .excel_writer import EXCEL_HEADERS, write_result_xlsx
from .hard_case_exporter import export_id_hard_case, should_export_id_hard_case
from .ocr_runner import build_ocr, run_ocr
from .router import (
    BREAKER_LABELS,
    CONTEXT_LABELS,
    DIRECT_NAME_LABELS,
    OCR_RULE_LABELS,
    RETRIEVAL_LABELS,
    canonical_label,
    label_for_binding,
    route_label,
)

__all__ = [
    "BREAKER_LABELS",
    "CONTEXT_LABELS",
    "DIRECT_NAME_LABELS",
    "DedupResult",
    "EXCEL_HEADERS",
    "OCR_RULE_LABELS",
    "RETRIEVAL_LABELS",
    "bind_compartment",
    "build_ocr",
    "canonical_label",
    "deduplicate_components",
    "deduplicate_slots",
    "direct_name_excel_row",
    "export_id_hard_case",
    "label_for_binding",
    "load_direct_name_mapping",
    "route_label",
    "run_ocr",
    "should_export_id_hard_case",
    "write_result_xlsx",
]
