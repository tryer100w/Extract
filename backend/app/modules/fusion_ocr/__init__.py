from __future__ import annotations

from .context_binding import bind_compartment
from .dedup import DedupResult, deduplicate_slots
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
    "OCR_RULE_LABELS",
    "RETRIEVAL_LABELS",
    "bind_compartment",
    "build_ocr",
    "canonical_label",
    "deduplicate_slots",
    "label_for_binding",
    "route_label",
    "run_ocr",
]
