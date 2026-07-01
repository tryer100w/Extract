"""Mock data generator for OCR and pipeline testing."""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..models.schemas import PIPELINE_SCHEMA_VERSION, contract_artifact_paths, contract_job_meta, artifact_relpath
from ..modules.fusion_ocr.router import BREAKER_LABELS, DIRECT_NAME_LABELS, CONTEXT_LABELS, canonical_label
from ..modules.fusion_ocr.component_name import name_from_ocr, ComponentNameResult
from ..modules.fusion_ocr.context_binding import bind_compartment


ALL_LABELS = BREAKER_LABELS | DIRECT_NAME_LABELS | CONTEXT_LABELS


@dataclass
class MockOcrResult:
    detection_id: str
    label: str
    bbox_px: tuple[int, int, int, int]
    rec_texts: list[str]
    rec_scores: list[float]
    status: str = "success"
    confidence: float = 0.0

    @property
    def cleaned_text(self) -> str:
        return " ".join(self.rec_texts).strip()


@dataclass
class MockDetection:
    detection_id: str
    label: str
    bbox_px: tuple[int, int, int, int]
    score: float = 0.0
    crop_path: str = ""


@dataclass
class MockSlotResult:
    slot_id: str
    slot_index: int
    bbox: dict[str, int]
    slot_category: str
    detections: list[MockDetection]
    ocr_results: dict[str, MockOcrResult]
    recognized_code: str = ""
    confidence: float = 0.0
    failure_reason: str = ""


@dataclass
class MockExcelRow:
    sequence_number: str
    line1: str = ""
    line2: str = ""
    line3: str = ""
    line4: str = ""
    top_left_corner: str = ""
    top_right_corner: str = ""
    review_reason: str = ""


class MockOcrGenerator:
    def __init__(self, random_seed: int = 42):
        self.rng = random.Random(random_seed)

    def generate_id_text(self, page_index: int, roi_index: int, slot_index: int) -> str:
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        num = page_index * 10 + roi_index + slot_index
        letter = letters[(slot_index - 1) % len(letters)]
        return f"#{num}{letter}"

    def generate_line_name(self, page_index: int, roi_index: int) -> str:
        patterns = [
            f"LINE-{page_index}-{roi_index:02d}",
            f"FEEDER-{page_index + 1}",
            f"BUS-{chr(65 + roi_index)}",
            f"MAIN-LINE-{page_index}",
            f"BRANCH-{roi_index + 1}",
            f"SEC-{page_index}-{roi_index}",
            f"CTRL-{chr(65 + roi_index)}",
            f"SWITCH-{page_index}",
        ]
        return self.rng.choice(patterns)

    def generate_error_id_text(self, error_type: str) -> str:
        error_patterns = {
            "empty": "",
            "no_hash": "12A",
            "no_letter": "#12",
            "no_number": "#A",
            "multiple_hashes": "##12A",
            "invalid_char": "#12@",
            "too_long": "#12345ABCDE",
            "chinese_char": "#12中",
            "special_chars": "#12A!@#$%",
            "spaces": "# 12 A",
            "lowercase": "#12a",
            "mixed_case": "#12AbC",
            "only_symbols": "!@#$%",
            "whitespace_only": "   ",
            "null_string": "NULL",
            "nan_value": "NaN",
            "infinity": "INF",
            "ih_to_1h": "IH",
            "zero_number": "#0A",
            "double_letter": "#12AA",
            "no_content": "",
            "single_char": "#A",
            "three_digits": "#123A",
            "greek_chars": "#12α",
            "emoji": "#12A🎉",
            "control_chars": "#12A\x00\x01",
        }
        return error_patterns.get(error_type, self.rng.choice(list(error_patterns.values())))

    def generate_error_line_name(self, error_type: str) -> str:
        error_patterns = {
            "empty": "",
            "all_numbers": "12345",
            "all_symbols": "!@#$%",
            "chinese": "主线路一",
            "very_long": "LINE-" + "X" * 100,
            "whitespace_only": "   ",
            "null_string": "NULL",
            "single_char": "L",
            "special_chars": "LINE-1!@#",
            "mixed_chinese": "LINE-中文-01",
            "emoji": "LINE-1🎉",
            "greek": "ΛΙΝΕ-1",
            "control_chars": "LINE-1\x00",
            "leading_space": " LINE-1",
            "trailing_space": "LINE-1 ",
            "all_spaces": "     ",
            "punctuation_only": ".,;:!?\"'",
            "hex_values": "0x1234",
            "binary": "01010101",
        }
        return error_patterns.get(error_type, self.rng.choice(list(error_patterns.values())))

    def generate_component_text(self, label: str, include_object: bool = False) -> list[str]:
        base_texts = {
            "ACB": [
                ["ACB", "INCOMING", "4000A", "4P"],
                ["ACB", "FEEDER", "2000A", "3P"],
                ["AIR", "CIRCUIT", "BREAKER", "3200A"],
                ["ACB", "1600A", "4POLE", "D/O"],
                ["ACB", "800A", "3P", "MCC"],
                ["ACB", "SECTION", "1250A", "4P"],
                ["ACB", "SUB-MAIN", "630A", "3P"],
                ["ACB", "BYPASS", "400A", "4P"],
                ["ACB", "OUTGOING", "2500A", "4P"],
                ["ACB", "RESERVE", "1000A", "3P"],
                ["ACB", "MAIN", "4000A", "4POLE"],
                ["AIR", "CB", "INCOMING", "3200A", "4P"],
            ],
            "MCCB": [
                ["MCCB", "100A", "3P", "TM100"],
                ["MCCB", "250A", "4P", "NSX250"],
                ["MOLDED", "CASE", "CIRCUIT", "BREAKER"],
                ["MCCB", "63A", "3P", "EZD63"],
                ["MCCB", "160A", "4P", "NSX160"],
                ["MCCB", "40A", "3P", "GV3P40"],
                ["MCCB", "80A", "4P", "NSX100F"],
                ["MCCB", "200A", "3P", "NSX200"],
                ["MCCB", "32A", "2P", "EZC32"],
                ["MCCB", "50A", "3P", "NSX630"],
                ["MCCB", "125A", "4P", "NSX160F"],
                ["MCCB", "320A", "3P", "NSX400"],
            ],
            "SW": [
                ["SWITCH", "DISCONNECTOR", "630A"],
                ["ISOLATOR", "SWITCH"],
                ["SW", "400A", "3P"],
                ["LOAD", "BREAK", "SWITCH"],
                ["DISCONNECTOR", "630A", "3P"],
                ["SWITCH", "125A", "3P"],
                ["ISOLATOR", "200A", "3P"],
                ["LOAD", "BREAK", "400A"],
                ["SW", "1000A", "4P"],
                ["DISCONNECTOR", "160A", "3P"],
            ],
            "F_SW": [
                ["FUSE", "SWITCH", "100A"],
                ["FUSE", "DISCONNECTOR"],
                ["F-SW", "63A", "3P"],
                ["FUSE", "SWITCH", "200A", "3P"],
                ["FUSE", "DISCONNECTOR", "160A"],
                ["F-SW", "32A", "3P"],
                ["FUSE", "SWITCH", "50A", "2P"],
                ["F-SW", "400A", "3P"],
            ],
            "B_B_C": [
                ["BACK", "UP", "BREAKER", "CONTROL"],
                ["B.C.B", "CONTROL"],
                ["BACKUP", "CB", "CTRL"],
                ["BREAKER", "CONTROL", "UNIT"],
            ],
            "30V_DC": [
                ["30V", "DC", "CONTROL"],
                ["DC", "30V", "SUPPLY"],
                ["30VDC", "CONTROL"],
                ["DC", "SUPPLY", "30V"],
            ],
            "CLP": [
                ["CABLE", "LUG", "TERMINAL"],
                ["CLAMP", "CONNECTOR"],
                ["CABLE", "CONNECTOR"],
                ["LUG", "TERMINAL", "CONNECTOR"],
            ],
            "SUPPLY": [
                ["POWER", "SUPPLY", "UNIT"],
                ["SUPPLY", "MODULE"],
                ["POWER", "UNIT"],
                ["SUPPLY", "BOX"],
            ],
            "PFC": [
                ["POWER", "FACTOR", "CORRECTION"],
                ["PFC", "CAPACITOR", "BANK"],
                ["POWER", "FACTOR", "UNIT"],
                ["PFC", "MODULE"],
            ],
        }

        objects_for_acb = [
            "FOR NORMAL SUPPLY",
            "FROM CLP SMART METERING",
            "FOR EMERGENCY SUPPLY",
            "FROM UPS SYSTEM",
            "FOR GENERATOR SET",
            "FROM MAIN TRANSFORMER",
            "FOR DISTRIBUTION PANEL",
            "FROM BATTERY BANK",
            "FOR CRITICAL LOAD",
            "FROM SOLAR INVERTER",
        ]

        objects_for_mccb = [
            "FOR FEEDER-A",
            "FOR MOTOR CONTROL",
            "FOR LIGHTING",
            "FOR POWER OUTLET",
            "FOR HVAC SYSTEM",
            "FOR WATER PUMP",
            "FOR COMPRESSOR",
            "FOR FAN COIL",
            "FOR PANEL BOARD",
            "FOR LIFT",
        ]

        objects_for_sw = [
            "FOR MAIN BUS",
            "FOR FEEDER",
            "FOR TRANSFORMER",
            "FOR CAPACITOR BANK",
            "FOR GENERATOR",
            "FOR DISTRIBUTION",
            "FOR LOAD SHED",
            "FOR BYPASS",
        ]

        objects_for_f_sw = [
            "FOR PROTECTION",
            "FOR OVERLOAD",
            "FOR SHORT CIRCUIT",
            "FOR FEEDER",
            "FOR CONTROL CIRCUIT",
            "FOR SIGNAL CIRCUIT",
        ]

        texts = base_texts.get(label, [[label]])
        selected = self.rng.choice(texts)

        if include_object:
            object_map = {
                "ACB": objects_for_acb,
                "MCCB": objects_for_mccb,
                "SW": objects_for_sw,
                "F_SW": objects_for_f_sw,
            }
            if label in object_map and self.rng.random() < 0.7:
                selected.append(self.rng.choice(object_map[label]))

        return selected

    def generate_error_component_text(self, label: str) -> list[str]:
        error_texts = {
            "ACB": [
                ["", "", ""],
                ["ACB", "", ""],
                ["ACB", "INVALID", "XXXX"],
                ["ACB", "99999A", "5P"],
                ["中文", "断路器", "4000A"],
                ["ACB", "INCOMING", "-100A"],
                ["ACB", "INCOMING", "0A"],
                ["ACB", "INCOMING", "999999A"],
                ["ACB", "INCOMING", "4P", "EXTRA_FIELD"],
                ["ACB", "", "4P"],
                ["ACB", "INCOMING", "4000A"],
                ["", "INCOMING", "4000A", "4P"],
                ["ACB", "INCOMING", "", "4P"],
                ["ACB", "UNKNOWN", "4000A", "4P"],
                ["ACB", "INCOMING", "4000", "4P"],
                ["ACB", "INCOMING", "4000A", "5P"],
                ["ACB", "INCOMING", "4000A", "TPN"],
                ["ACB", "INCOMING", "4000A", "DP"],
                ["ACB", "INCOMING", "4000A", "1P"],
                ["ACB", "INCOMING", "4000A", "2P"],
                ["ACB", "INCOMING", "4000A", "3P"],
            ],
            "MCCB": [
                ["", "", ""],
                ["MCCB", "", ""],
                ["MCCB", "INVALID", "XXXX"],
                ["中文", "模壳", "100A"],
                ["MCCB", "-50A", "3P"],
                ["MCCB", "0A", "3P"],
                ["MCCB", "999999A", "3P"],
                ["MCCB", "100A", "", ""],
                ["", "100A", "3P"],
                ["MCCB", "", "3P"],
                ["MCCB", "100A", "", ""],
                ["MCCB", "INVALID", "3P"],
                ["MCCB", "100", "3P"],
                ["MCCB", "100A", "5P"],
            ],
            "SW": [
                ["", "", ""],
                ["SW", "", ""],
                ["中文", "开关", "630A"],
                ["SW", "-100A", "3P"],
                ["SW", "999999A", "3P"],
                ["SW", "630A", "", ""],
                ["", "630A", "3P"],
                ["SW", "", "3P"],
                ["SW", "630A", "", ""],
                ["SW", "INVALID", "3P"],
                ["SW", "630", "3P"],
            ],
            "F_SW": [
                ["", "", ""],
                ["F_SW", "", ""],
                ["中文", "熔丝", "100A"],
                ["F_SW", "-50A", "3P"],
                ["F_SW", "100A", "", ""],
                ["", "100A", "3P"],
                ["F_SW", "", "3P"],
                ["F_SW", "100A", "", ""],
                ["F_SW", "INVALID", "3P"],
                ["F_SW", "100", "3P"],
            ],
            "B_B_C": [
                ["", "", ""],
                ["中文", "备用", "控制"],
                ["B_B_C", "INVALID", "DATA"],
            ],
            "30V_DC": [
                ["", "", ""],
                ["中文", "直流", "控制"],
                ["30V", "AC", "CONTROL"],
                ["-30V", "DC", "CONTROL"],
                ["999V", "DC", "CONTROL"],
                ["30", "DC", "CONTROL"],
                ["30V", "", "CONTROL"],
                ["", "DC", "CONTROL"],
            ],
        }
        texts = error_texts.get(label, [[label], ["", "", ""], ["INVALID", "DATA"]])
        return self.rng.choice(texts)

    def generate_extreme_component_text(self, label: str) -> list[str]:
        extreme_texts = {
            "ACB": [
                ["ACB", "INCOMING", "10A", "1P"],
                ["ACB", "INCOMING", "6300A", "4POLE"],
                ["ACB", "FEEDER", "1A", "2P"],
                ["ACB", "SECTION", "5000A", "4P"],
                ["ACB", "BYPASS", "10000A", "4P"],
            ],
            "MCCB": [
                ["MCCB", "1A", "1P", "MINI"],
                ["MCCB", "1600A", "4P", "MAXI"],
                ["MCCB", "2A", "2P", "MICRO"],
                ["MCCB", "800A", "3P", "LARGE"],
            ],
            "SW": [
                ["SWITCH", "1A", "1P"],
                ["DISCONNECTOR", "2000A", "4P"],
                ["SW", "5A", "2P"],
                ["ISOLATOR", "1250A", "3P"],
            ],
            "F_SW": [
                ["FUSE", "SWITCH", "1A", "1P"],
                ["F-SW", "1000A", "4P"],
                ["FUSE", "DISCONNECTOR", "5A", "2P"],
            ],
        }
        texts = extreme_texts.get(label, [[label]])
        return self.rng.choice(texts)

    def generate_ocr_confidence(self, quality: str = "normal") -> list[float]:
        if quality == "high":
            return [round(self.rng.uniform(0.92, 0.99), 4) for _ in range(self.rng.randint(2, 5))]
        elif quality == "medium":
            return [round(self.rng.uniform(0.75, 0.90), 4) for _ in range(self.rng.randint(2, 4))]
        elif quality == "low":
            return [round(self.rng.uniform(0.50, 0.70), 4) for _ in range(self.rng.randint(1, 3))]
        elif quality == "very_low":
            return [round(self.rng.uniform(0.20, 0.45), 4) for _ in range(self.rng.randint(1, 2))]
        elif quality == "extreme_low":
            return [round(self.rng.uniform(0.01, 0.15), 4) for _ in range(self.rng.randint(1, 2))]
        elif quality == "perfect":
            return [1.0 for _ in range(self.rng.randint(2, 4))]
        elif quality == "zero":
            return [0.0 for _ in range(self.rng.randint(1, 3))]
        elif quality == "negative":
            return [round(self.rng.uniform(-1.0, -0.01), 4) for _ in range(self.rng.randint(1, 2))]
        elif quality == "over_one":
            return [round(self.rng.uniform(1.01, 2.0), 4) for _ in range(self.rng.randint(1, 2))]
        return [round(self.rng.uniform(0.80, 0.95), 4) for _ in range(self.rng.randint(2, 4))]

    def generate_misrecognized_text(self, correct_text: list[str]) -> list[str]:
        misrecognitions = {
            "A": ["4", "R", "H"],
            "B": ["8", "D", "E"],
            "C": ["G", "6"],
            "D": ["O", "B"],
            "E": ["F", "B"],
            "F": ["E", "P"],
            "G": ["C"],
            "H": ["N", "R"],
            "I": ["1", "L"],
            "J": ["1"],
            "K": ["R"],
            "L": ["1", "I"],
            "M": ["N", "W"],
            "N": ["M", "H"],
            "O": ["0", "D"],
            "P": ["F", "R"],
            "Q": ["O"],
            "R": ["A", "H"],
            "S": ["5"],
            "T": ["7"],
            "U": ["V"],
            "V": ["U", "Y"],
            "W": ["M"],
            "X": ["K"],
            "Y": ["V"],
            "Z": ["2"],
            "0": ["O"],
            "1": ["I", "L"],
            "2": ["Z"],
            "4": ["A"],
            "5": ["S"],
            "6": ["C"],
            "7": ["T"],
            "8": ["B"],
            "9": ["6"],
        }

        result = []
        for text in correct_text:
            chars = list(text)
            if self.rng.random() < 0.3:
                idx = self.rng.randint(0, len(chars) - 1)
                if chars[idx] in misrecognitions:
                    chars[idx] = self.rng.choice(misrecognitions[chars[idx]])
            result.append("".join(chars))
        return result

    def generate_detection(self, slot_id: str, label: str, index: int, slot_bbox: tuple[int, int, int, int]) -> MockDetection:
        sx0, sy0, sx1, sy1 = slot_bbox
        w, h = sx1 - sx0, sy1 - sy0

        if label == "ID":
            x0 = sx0 + int(w * 0.05)
            y0 = sy0 + int(h * 0.05)
            x1 = x0 + int(w * 0.25)
            y1 = y0 + int(h * 0.12)
        elif label == "LineName":
            x0 = sx0 + int(w * 0.60)
            y0 = sy0 + int(h * 0.05)
            x1 = x0 + int(w * 0.35)
            y1 = y0 + int(h * 0.12)
        else:
            x0 = sx0 + int(w * 0.20 + (index % 3) * 0.25)
            y0 = sy0 + int(h * 0.25 + ((index // 3) % 2) * 0.35)
            x1 = x0 + int(w * 0.22)
            y1 = y0 + int(h * 0.28)

        return MockDetection(
            detection_id=f"{slot_id}_det_{index:03d}",
            label=label,
            bbox_px=(x0, y0, x1, y1),
            score=round(self.rng.uniform(0.85, 0.98), 4),
        )

    def generate_ocr_for_detection(self, detection: MockDetection, quality: str = "normal", include_object: bool = False) -> MockOcrResult:
        if detection.label == "ID":
            parts = detection.detection_id.split("_")
            if len(parts) >= 6:
                roi_idx = int(parts[2]) if parts[2].isdigit() else 1
                slot_idx = int(parts[4]) if parts[4].isdigit() else 1
                page_idx = 1
            else:
                slot_idx, page_idx, roi_idx = 1, 1, 1
            correct_text = [self.generate_id_text(page_idx, roi_idx, slot_idx)]
        elif detection.label == "LineName":
            parts = detection.detection_id.split("_")
            if len(parts) >= 6:
                roi_idx = int(parts[2]) if parts[2].isdigit() else 1
                page_idx = 1
            else:
                roi_idx, page_idx = 1, 1
            correct_text = [self.generate_line_name(page_idx, roi_idx)]
        else:
            correct_text = self.generate_component_text(detection.label, include_object)

        if quality == "misrecognized":
            rec_texts = self.generate_misrecognized_text(correct_text)
            scores = self.generate_ocr_confidence("low")
        else:
            rec_texts = correct_text
            scores = self.generate_ocr_confidence(quality)

        while len(scores) < len(rec_texts):
            scores.append(scores[-1] if scores else 0.5)
        while len(scores) > len(rec_texts):
            scores.pop()

        avg_confidence = sum(scores) / max(1, len(scores))

        return MockOcrResult(
            detection_id=detection.detection_id,
            label=detection.label,
            bbox_px=detection.bbox_px,
            rec_texts=rec_texts,
            rec_scores=scores,
            status="success" if avg_confidence > 0.5 else "low_confidence",
            confidence=round(avg_confidence, 4),
        )

    def generate_slot_detections(self, slot_id: str, slot_bbox: tuple[int, int, int, int], slot_type: str = "normal") -> tuple[list[MockDetection], dict[str, MockOcrResult]]:
        detections = []
        ocr_results = {}

        sx0, sy0, sx1, sy1 = slot_bbox
        w, h = sx1 - sx0, sy1 - sy0

        if slot_type == "missing_detections":
            return detections, ocr_results

        id_detection = self.generate_detection(slot_id, "ID", 0, slot_bbox)
        detections.append(id_detection)

        if slot_type in {"missing_id", "empty_ocr_texts"}:
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[],
                rec_scores=[],
                status="empty",
                confidence=0.0,
            )
        elif slot_type == "invalid_id":
            ocr_results[id_detection.detection_id] = self.generate_ocr_for_detection(id_detection, "misrecognized")
        elif slot_type == "error_id_no_hash":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("no_hash")],
                rec_scores=[0.95],
                status="success",
                confidence=0.95,
            )
        elif slot_type == "error_id_no_letter":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("no_letter")],
                rec_scores=[0.95],
                status="success",
                confidence=0.95,
            )
        elif slot_type == "error_id_no_number":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("no_number")],
                rec_scores=[0.95],
                status="success",
                confidence=0.95,
            )
        elif slot_type == "error_id_chinese":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("chinese_char")],
                rec_scores=[0.90],
                status="success",
                confidence=0.90,
            )
        elif slot_type == "error_id_special_chars":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("special_chars")],
                rec_scores=[0.85],
                status="success",
                confidence=0.85,
            )
        elif slot_type == "error_id_ih_to_1h":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("ih_to_1h")],
                rec_scores=[0.88],
                status="success",
                confidence=0.88,
            )
        elif slot_type == "error_id_zero_number":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_error_id_text("zero_number")],
                rec_scores=[0.95],
                status="success",
                confidence=0.95,
            )
        elif slot_type == "negative_confidence":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_id_text(1, 1, 1)],
                rec_scores=[-0.5],
                status="success",
                confidence=-0.5,
            )
        elif slot_type == "confidence_over_1":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_id_text(1, 1, 1)],
                rec_scores=[1.5],
                status="success",
                confidence=1.5,
            )
        elif slot_type == "confidence_zero":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_id_text(1, 1, 1)],
                rec_scores=[0.0],
                status="success",
                confidence=0.0,
            )
        elif slot_type == "confidence_perfect":
            ocr_results[id_detection.detection_id] = MockOcrResult(
                detection_id=id_detection.detection_id,
                label="ID",
                bbox_px=id_detection.bbox_px,
                rec_texts=[self.generate_id_text(1, 1, 1)],
                rec_scores=[1.0],
                status="success",
                confidence=1.0,
            )
        else:
            ocr_results[id_detection.detection_id] = self.generate_ocr_for_detection(id_detection, "high")

        if slot_type == "missing_detections":
            return detections, ocr_results

        line_name_detection = self.generate_detection(slot_id, "LineName", 1, slot_bbox)
        detections.append(line_name_detection)

        if slot_type in {"missing_line_name", "error_line_name_empty", "empty_ocr_texts"}:
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=[],
                rec_scores=[],
                status="empty",
                confidence=0.0,
            )
        elif slot_type == "error_line_name_chinese":
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=[self.generate_error_line_name("chinese")],
                rec_scores=[0.88],
                status="success",
                confidence=0.88,
            )
        elif slot_type == "error_line_name_mixed":
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=[self.generate_error_line_name("mixed_chinese")],
                rec_scores=[0.85],
                status="success",
                confidence=0.85,
            )
        elif slot_type == "very_long_text":
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=[self.generate_error_line_name("very_long")],
                rec_scores=[0.90],
                status="success",
                confidence=0.90,
            )
        elif slot_type == "unicode_characters":
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=["LINE-1-01", "αβγδεζηθικλμνξπρστυφχψω", "特殊测试文本", "こんにちは", "안녕하세요"],
                rec_scores=[0.92, 0.75, 0.80, 0.70, 0.72],
                status="success",
                confidence=0.78,
            )
        elif slot_type == "emoji_characters":
            ocr_results[line_name_detection.detection_id] = MockOcrResult(
                detection_id=line_name_detection.detection_id,
                label="LineName",
                bbox_px=line_name_detection.bbox_px,
                rec_texts=["LINE-1-01", "🎉", "⚡", "🔌"],
                rec_scores=[0.95, 0.60, 0.55, 0.58],
                status="success",
                confidence=0.67,
            )
        else:
            ocr_results[line_name_detection.detection_id] = self.generate_ocr_for_detection(line_name_detection, "medium")

        if slot_type == "missing_detections":
            return detections, ocr_results

        component_labels = self.rng.sample(list(BREAKER_LABELS), k=self.rng.randint(1, min(3, len(BREAKER_LABELS))))
        if slot_type == "extra_detections":
            max_sample = min(8, len(BREAKER_LABELS))
            component_labels = self.rng.sample(list(BREAKER_LABELS), k=self.rng.randint(min(4, max_sample), max_sample))
        elif slot_type == "single_component":
            component_labels = self.rng.sample(list(BREAKER_LABELS), k=1)
        elif slot_type == "no_components":
            component_labels = []

        for i, label in enumerate(component_labels):
            if slot_type == "out_of_bounds_coords":
                det = MockDetection(
                    detection_id=f"{slot_id}_det_{i + 2:03d}",
                    label=label,
                    bbox_px=(-100, -200, 10000, 20000),
                    score=round(self.rng.uniform(0.85, 0.98), 4),
                )
            elif slot_type == "zero_size_bbox":
                det = MockDetection(
                    detection_id=f"{slot_id}_det_{i + 2:03d}",
                    label=label,
                    bbox_px=(0, 0, 0, 0),
                    score=round(self.rng.uniform(0.85, 0.98), 4),
                )
            elif slot_type == "duplicate_detection_ids":
                det = MockDetection(
                    detection_id=f"{slot_id}_det_000",
                    label=label,
                    bbox_px=(sx0 + int(w * 0.20), sy0 + int(h * 0.25), sx0 + int(w * 0.42), sy0 + int(h * 0.53)),
                    score=round(self.rng.uniform(0.85, 0.98), 4),
                )
            else:
                det = self.generate_detection(slot_id, label, i + 2, slot_bbox)
            detections.append(det)

            quality = "normal"
            if slot_type == "low_confidence_components":
                quality = "low"
            elif slot_type == "very_low_confidence":
                quality = "very_low"
            elif slot_type == "extreme_low_confidence":
                quality = "extreme_low"
            elif slot_type == "misrecognized_components":
                quality = "misrecognized"
            elif slot_type == "perfect_confidence":
                quality = "perfect"
            elif slot_type == "error_component_empty":
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=[],
                    rec_scores=[],
                    status="empty",
                    confidence=0.0,
                )
                continue
            elif slot_type == "error_component_chinese":
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=self.generate_error_component_text(label),
                    rec_scores=[0.85, 0.88, 0.90],
                    status="success",
                    confidence=0.88,
                )
                continue
            elif slot_type == "error_component_invalid_current":
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=self.generate_error_component_text(label),
                    rec_scores=[0.70, 0.75, 0.80],
                    status="success",
                    confidence=0.75,
                )
                continue
            elif slot_type == "error_component_extra_fields":
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=self.generate_error_component_text(label),
                    rec_scores=[0.80, 0.85, 0.90, 0.88, 0.92],
                    status="success",
                    confidence=0.87,
                )
                continue
            elif slot_type == "null_ocr_results":
                ocr_results[det.detection_id] = None
                continue
            elif slot_type == "partial_data":
                base_text = self.generate_component_text(label)
                partial_text = base_text[:self.rng.randint(0, len(base_text))]
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=partial_text,
                    rec_scores=[0.85] * len(partial_text),
                    status="success",
                    confidence=0.85,
                )
                continue
            elif slot_type == "mixed_valid_invalid":
                if i % 2 == 0:
                    ocr_results[det.detection_id] = self.generate_ocr_for_detection(det, "high")
                else:
                    ocr_results[det.detection_id] = MockOcrResult(
                        detection_id=det.detection_id,
                        label=label,
                        bbox_px=det.bbox_px,
                        rec_texts=self.generate_error_component_text(label),
                        rec_scores=[0.60, 0.65],
                        status="low_confidence",
                        confidence=0.62,
                    )
                continue
            elif slot_type == "extreme_current_values":
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=self.generate_extreme_component_text(label),
                    rec_scores=[0.95] * len(self.generate_extreme_component_text(label)),
                    status="success",
                    confidence=0.95,
                )
                continue
            elif slot_type == "with_object_text":
                ocr_results[det.detection_id] = self.generate_ocr_for_detection(det, "high", include_object=True)
                continue
            elif slot_type == "single_ocr_text":
                base_text = self.generate_component_text(label)
                single_text = [base_text[0]] if base_text else []
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=single_text,
                    rec_scores=[0.90],
                    status="success",
                    confidence=0.90,
                )
                continue
            elif slot_type == "long_ocr_text":
                long_text = []
                base_text = self.generate_component_text(label)
                long_text.extend(base_text)
                long_text.extend(["EXTRA", "INFO", "MORE", "DATA", "TEXT", "HERE", "FOR", "TESTING"])
                ocr_results[det.detection_id] = MockOcrResult(
                    detection_id=det.detection_id,
                    label=label,
                    bbox_px=det.bbox_px,
                    rec_texts=long_text,
                    rec_scores=[0.85] * len(long_text),
                    status="success",
                    confidence=0.85,
                )
                continue

            ocr_results[det.detection_id] = self.generate_ocr_for_detection(det, quality)

        return detections, ocr_results

    def generate_slot(self, roi_id: str, roi_index: int, page_index: int, slot_index: int, slot_type: str = "normal") -> MockSlotResult:
        slot_id = f"{roi_id}_slot_{slot_index:03d}"

        sx0 = 32 + (slot_index - 1) * 172
        sy0 = 28 + ((roi_index + page_index) % 3) * 250
        sx1 = sx0 + 132
        sy1 = sy0 + 198

        detections, ocr_results = self.generate_slot_detections(slot_id, (sx0, sy0, sx1, sy1), slot_type)

        id_ocr = ocr_results.get(f"{slot_id}_det_000")

        error_types = {
            "missing_id", "invalid_id", "empty_ocr_texts",
            "error_id_no_hash", "error_id_no_letter", "error_id_no_number",
            "error_id_chinese", "error_id_special_chars", "error_id_ih_to_1h",
            "error_id_zero_number", "missing_line_name",
            "error_line_name_empty", "error_line_name_chinese", "error_line_name_mixed",
            "error_component_empty", "error_component_chinese",
            "error_component_invalid_current", "null_ocr_results",
            "missing_detections", "duplicate_detection_ids",
        }

        cantake_types = {
            "very_low_confidence", "low_confidence_components", "extreme_low_confidence",
            "misrecognized_components", "negative_confidence",
            "confidence_over_1", "confidence_zero", "confidence_perfect",
            "error_component_extra_fields", "out_of_bounds_coords", "zero_size_bbox",
            "very_long_text", "unicode_characters", "emoji_characters",
            "extra_detections", "no_components", "single_component",
            "mixed_valid_invalid", "partial_data", "extreme_current_values",
            "with_object_text", "single_ocr_text", "long_ocr_text",
            "perfect_confidence",
        }

        if slot_type in error_types:
            slot_category = "error"
            recognized_code = id_ocr.cleaned_text if id_ocr else ""
            if slot_type in {"missing_id", "empty_ocr_texts"}:
                failure_reason = "ocr_no_valid_id"
            elif slot_type.startswith("error_id_"):
                failure_reason = "id_format_invalid"
            elif slot_type.startswith("error_line_name_") or slot_type == "missing_line_name":
                failure_reason = "line_name_missing_or_invalid"
            elif slot_type.startswith("error_component_"):
                failure_reason = "component_data_invalid"
            elif slot_type == "null_ocr_results":
                failure_reason = "ocr_results_null"
            elif slot_type == "missing_detections":
                failure_reason = "no_detections_found"
            elif slot_type == "duplicate_detection_ids":
                failure_reason = "duplicate_detection_ids"
            else:
                failure_reason = f"mock_error_{slot_type}"
        elif slot_type in cantake_types:
            slot_category = "cantake"
            recognized_code = id_ocr.cleaned_text if id_ocr else ""
            if slot_type in {"very_low_confidence", "low_confidence_components", "misrecognized_components", "extreme_low_confidence"}:
                failure_reason = "low_confidence"
            elif slot_type in {"negative_confidence", "confidence_over_1"}:
                failure_reason = "confidence_out_of_range"
            elif slot_type == "no_components":
                failure_reason = "no_components_detected"
            else:
                failure_reason = f"mock_warning_{slot_type}"
        else:
            slot_category = "correct"
            recognized_code = id_ocr.cleaned_text if id_ocr else ""
            failure_reason = ""

        valid_confidences = []
        for o in ocr_results.values():
            if o is not None:
                valid_confidences.append(o.confidence)

        avg_confidence = sum(valid_confidences) / max(1, len(valid_confidences)) if valid_confidences else 0.0

        return MockSlotResult(
            slot_id=slot_id,
            slot_index=slot_index,
            bbox={"x0": sx0, "y0": sy0, "x1": sx1, "y1": sy1},
            slot_category=slot_category,
            detections=detections,
            ocr_results=ocr_results,
            recognized_code=recognized_code,
            confidence=round(avg_confidence, 4),
            failure_reason=failure_reason,
        )


def build_enhanced_mock_pipeline_contract(ctx, job_row, manifest_path):
    generator = MockOcrGenerator(random_seed=hash(job_row["job_id"]) % 1000)
    manifest_payload = ctx.config.get("read_json", lambda x, y: {})()(manifest_path, {}) if hasattr(ctx.config, "read_json") else {}
    manifest_payload = manifest_payload or {}

    from ..core.utils import read_json
    manifest_payload = read_json(manifest_path, {}) or {}

    artifact_paths = contract_artifact_paths(ctx, job_row)
    job_meta = contract_job_meta(job_row)
    source_manifest_path = artifact_relpath(ctx, job_row, manifest_path)
    roi_entries = manifest_payload.get("rois") or []

    slot_roi_results = []
    component_roi_results = []
    ocr_roi_results = []
    pipeline_roi_results = []
    excel_rows = []

    slot_types = [
        "normal", "normal", "normal", "normal",
        "with_object_text", "with_object_text",
        "missing_id", "invalid_id",
        "low_confidence_components", "very_low_confidence", "extreme_low_confidence",
        "misrecognized_components", "missing_line_name",
        "error_id_no_hash", "error_id_no_letter", "error_id_no_number",
        "error_id_chinese", "error_id_special_chars", "error_id_ih_to_1h",
        "error_line_name_empty", "error_line_name_chinese", "error_line_name_mixed",
        "error_component_empty", "error_component_chinese",
        "error_component_invalid_current", "error_component_extra_fields",
        "duplicate_detection_ids", "out_of_bounds_coords", "zero_size_bbox",
        "negative_confidence", "confidence_over_1", "confidence_zero", "confidence_perfect",
        "empty_ocr_texts", "null_ocr_results",
        "very_long_text", "unicode_characters", "emoji_characters",
        "missing_detections", "extra_detections", "no_components", "single_component",
        "mixed_valid_invalid", "partial_data", "extreme_current_values",
        "single_ocr_text", "long_ocr_text", "perfect_confidence",
    ]

    for roi_position, roi in enumerate(roi_entries, start=1):
        page_index = int(roi["page_index"])
        roi_index = int(roi["roi_index"])
        roi_id = str(roi["roi_id"])
        roi_png_path = str(roi["roi_png_path"])
        image_name = Path(roi_png_path).name
        slot_count = 3 + ((roi_index + page_index) % 3)

        slot_records = []
        component_slot_results = []
        ocr_slot_results = []
        pipeline_slot_results = []

        for slot_index in range(1, slot_count + 1):
            slot_type = slot_types[(roi_position + slot_index) % len(slot_types)]
            mock_slot = generator.generate_slot(roi_id, roi_index, page_index, slot_index, slot_type)

            slot_records.append({
                "slot_index": mock_slot.slot_index,
                "bbox": mock_slot.bbox,
                "slot_category": mock_slot.slot_category,
                "ocr_status": "ok" if mock_slot.slot_category == "correct" else "rejected",
                "recognized_code": mock_slot.recognized_code,
                "confidence": mock_slot.confidence,
                "status": mock_slot.slot_category,
                "failure_reason": mock_slot.failure_reason,
                "component_count": len(mock_slot.detections),
                "classification_reasons": f"mock_slot_{slot_type}",
                "slot_id": mock_slot.slot_id,
            })

            component_detections = []
            for det in mock_slot.detections:
                component_detections.append({
                    "detection_id": det.detection_id,
                    "bbox_2d": [float(v) for v in det.bbox_px],
                    "bbox_px": list(det.bbox_px),
                    "label": det.label,
                    "score": det.score,
                })

            component_slot_results.append({
                "slot_id": mock_slot.slot_id,
                "slot_index": mock_slot.slot_index,
                "component_count": len(component_detections),
                "detections": component_detections,
            })

            ocr_detections = {}
            for det_id, ocr_result in mock_slot.ocr_results.items():
                ocr_detections[det_id] = {
                    "rec_texts": ocr_result.rec_texts,
                    "rec_scores": ocr_result.rec_scores,
                    "status": ocr_result.status,
                    "confidence": ocr_result.confidence,
                    "cleaned_text": ocr_result.cleaned_text,
                }

            ocr_slot_results.append({
                "slot_id": mock_slot.slot_id,
                "slot_index": mock_slot.slot_index,
                "ocr_status": "ok" if mock_slot.slot_category == "correct" else "rejected",
                "recognized_code": mock_slot.recognized_code,
                "matched_name": f"MOCK-{mock_slot.slot_category.upper()}-{page_index}-{roi_index}-{slot_index}",
                "confidence": mock_slot.confidence,
                "review_required": mock_slot.slot_category != "correct",
                "detections": component_detections,
                "ocr_results": ocr_detections,
            })

            pipeline_slot_results.append({
                "status": "success",
                "image_path": roi_png_path,
                "slot_id": mock_slot.slot_id,
                "total_components": len(mock_slot.detections),
                "results": [],
                "detections": component_detections,
                "ocr_results": ocr_detections,
            })

            if mock_slot.slot_category == "correct":
                line1 = f"{mock_slot.recognized_code} - COMPONENT"
                line3 = f"组件位置: {mock_slot.slot_category}"
                excel_rows.append({
                    "employee_id": job_row["employee_id"],
                    "job_id": job_row["job_id"],
                    "roi_id": roi_id,
                    "page_index": page_index + 1,
                    "slot_index": slot_index,
                    "recognized_code": mock_slot.recognized_code,
                    "matched_name": f"MOCK-COMP-{page_index}-{roi_index}-{slot_index}",
                    "confidence": mock_slot.confidence,
                    "status": "selected",
                    "component_count": len(mock_slot.detections),
                    "source_manifest": source_manifest_path,
                    "line1": line1,
                    "line3": line3,
                    "top_left_corner": mock_slot.recognized_code,
                    "top_right_corner": "",
                    "review_reason": "",
                })
            elif mock_slot.slot_category == "cantake":
                excel_rows.append({
                    "employee_id": job_row["employee_id"],
                    "job_id": job_row["job_id"],
                    "roi_id": roi_id,
                    "page_index": page_index + 1,
                    "slot_index": slot_index,
                    "recognized_code": mock_slot.recognized_code,
                    "matched_name": f"MOCK-REVIEW-{page_index}-{roi_index}-{slot_index}",
                    "confidence": mock_slot.confidence,
                    "status": "review",
                    "component_count": len(mock_slot.detections),
                    "source_manifest": source_manifest_path,
                    "line1": f"待审核: {mock_slot.recognized_code}",
                    "line3": "请人工确认",
                    "top_left_corner": mock_slot.recognized_code,
                    "top_right_corner": "",
                    "review_reason": mock_slot.failure_reason,
                })

        slot_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "image_name": image_name,
            "candidate_count_raw": slot_count + 1,
            "candidate_count_final": slot_count,
            "slot_like_count": slot_count,
            "correct_count": sum(1 for r in slot_records if r["slot_category"] == "correct"),
            "cantake_count": sum(1 for r in slot_records if r["slot_category"] == "cantake"),
            "error_count": sum(1 for r in slot_records if r["slot_category"] == "error"),
            "recognized_count": sum(1 for r in slot_records if r["slot_category"] == "correct"),
            "failed_count": sum(1 for r in slot_records if r["slot_category"] != "correct"),
            "debug_path": None,
            "records": slot_records,
        })

        component_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "slot_results": component_slot_results,
        })

        ocr_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "slot_results": ocr_slot_results,
        })

        pipeline_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "image_path": roi_png_path,
            "slot_results": pipeline_slot_results,
        })

    total_slots = sum(len(r["records"]) for r in slot_roi_results)
    recognized_slots = sum(r["recognized_count"] for r in slot_roi_results)
    review_slots = sum(r["cantake_count"] for r in slot_roi_results)
    error_slots = sum(r["error_count"] for r in slot_roi_results)

    return {
        "slot_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "slot_summary",
            "stage": "slot_yolo",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "recognized_count": recognized_slots,
                "review_count": review_slots,
                "failed_count": error_slots,
            },
            "roi_results": slot_roi_results,
        },
        "component_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "detection_count_total": sum(len(s["detections"]) for r in component_roi_results for s in r["slot_results"]),
            },
            "roi_results": component_roi_results,
        },
        "ocr_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "ocr_summary",
            "stage": "ocr_context_binding",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "selected_count": recognized_slots,
                "review_required_count": review_slots + error_slots,
            },
            "roi_results": ocr_roi_results,
        },
        "pipeline_result": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "pipeline_result",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "exported_count": len(excel_rows),
                "review_required_count": review_slots + error_slots,
            },
            "export": {
                "exported_count": len(excel_rows),
                "manual_review_messages": [],
                "output_file": artifact_paths["excel_path"],
            },
            "roi_results": pipeline_roi_results,
        },
        "excel_rows": excel_rows,
    }
