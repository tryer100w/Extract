from __future__ import annotations


CONTEXT_LABELS = {"ID", "LineName"}
BREAKER_LABELS = {"ACB", "MCCB", "F_SW", "SW", "A_T_S", "ATS"}
OCR_RULE_LABELS = CONTEXT_LABELS | BREAKER_LABELS
RETRIEVAL_LABELS = {"Components"}
DIRECT_NAME_LABELS = {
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
    "CDG11",
    "CDG31",
    "CONTROL_COMPARTMENT",
    "DPA",
    "DUMMY",
    "CABLE_COMPARTMENT",
    "M_A",
    "BUSDUCT_COMPARTMENT",
    "PFC",
}
RETRIEVAL_PENDING_REASON = "標準元件檢索分支暫未接入"


def normalize_label(label: str) -> str:
    return str(label or "").strip().upper().replace(".", "_").replace("-", "_").replace(" ", "_")


def canonical_label(raw_label: str) -> str:
    label = str(raw_label or "").strip()
    upper = normalize_label(label)
    if upper == "ID":
        return "ID"
    if upper in {"LINENAME", "LINE_NAME", "LINE_NAME_LABEL", "LINE"}:
        return "LineName"
    if upper in {"F/SW", "F_SW"}:
        return "F_SW"
    if upper == "ATS":
        return "ATS"
    if upper == "A_T_S":
        return "A_T_S"
    if upper == "COMPONENTS":
        return "Components"
    if upper == "30V_DC":
        return "30V_DC"
    return label


def label_for_binding(label: str) -> str:
    canonical = canonical_label(label)
    return "A_T_S" if canonical == "ATS" else canonical


def route_label(label: str) -> tuple[str, str, bool]:
    canonical = canonical_label(label)
    if canonical == "ID":
        return "ocr_context", "compartment_id", True
    if canonical == "LineName":
        return "ocr_context", "line_name", True
    if canonical in BREAKER_LABELS:
        return "ocr_rule_name", "breaker_rule_name", True
    if canonical in RETRIEVAL_LABELS:
        return "retrieval_pending", RETRIEVAL_PENDING_REASON, False
    if canonical in DIRECT_NAME_LABELS:
        return "direct_name", "standard_direct_name", False
    return "ignored", "label_not_routed", False
