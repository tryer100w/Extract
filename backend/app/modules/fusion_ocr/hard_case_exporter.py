from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any


DEFAULT_HARD_CASE_ROOT = Path(r"D:\Projects\002Project_Fusion\fusion_optimization\id_ocr_hard_cases")


def should_export_id_hard_case(id_result: dict[str, Any], review_reason: str = "") -> bool:
    text = str(id_result.get("normalized_text") or id_result.get("ocr_text_raw") or "").upper()
    failure_reason = str(id_result.get("failure_reason") or "")
    if str(id_result.get("review_required")).lower() == "true":
        return True
    if not text:
        return True
    if text.replace("#", "") == "IH":
        return True
    if any(token in review_reason for token in ("仓位缺失", "识别不清楚")):
        return True
    if failure_reason:
        return True
    try:
        return float(id_result.get("ocr_confidence") or 1.0) < 0.6
    except (TypeError, ValueError):
        return False


def export_id_hard_case(
    source_crop_path: Path | str,
    id_result: dict[str, Any],
    job_id: str,
    slot_id: str,
    detection_id: str,
    review_reason: str,
    output_root: Path | str = DEFAULT_HARD_CASE_ROOT,
) -> dict[str, Any] | None:
    source = Path(source_crop_path)
    if not source.exists():
        return None
    root = Path(output_root)
    image_dir = root / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    image_name = f"{job_id}_{slot_id}_{detection_id}{source.suffix.lower() or '.png'}"
    target = image_dir / image_name
    shutil.copy2(source, target)

    row = {
        "image_name": image_name,
        "text": "",
        "job_id": job_id,
        "slot_id": slot_id,
        "detection_id": detection_id,
        "source_crop_path": str(source),
        "ocr_raw": str(id_result.get("ocr_text_raw") or ""),
        "ocr_score": str(id_result.get("ocr_confidence") or ""),
        "review_reason": review_reason,
    }
    labels_path = root / "labels.csv"
    write_header = not labels_path.exists()
    with labels_path.open("a", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        if write_header:
            writer.writeheader()
        writer.writerow(row)

    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            manifest = {"items": []}
    else:
        manifest = {"items": []}
    manifest.setdefault("items", []).append(row)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return row
