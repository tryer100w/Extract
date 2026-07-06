"""Pipeline service - business logic for pipeline processing."""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path
from typing import Any

from ..core.config import resolve_config_path
from ..core.utils import ensure_dir, read_json, write_json
from ..models.schemas import (
    AppContext,
    PIPELINE_SCHEMA_VERSION,
    contract_artifact_paths,
    contract_job_meta,
    artifact_relpath,
)
from ..repositories import get_job, update_job


def _resolve_inference_device(preferred: str | None = None) -> str:
    """Resolve inference device for YOLO/OCR models.

    Priority: explicit arg > FORCE_CPU env > torch.cuda availability > cpu.
    """
    if preferred:
        return str(preferred).lower()
    if str(os.getenv("FORCE_CPU", "")).lower() in {"1", "true", "yes", "on"}:
        return "cpu"
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0"
    except Exception:
        pass
    return "cpu"


def process_job_pipeline(ctx: AppContext, job_id: str) -> None:
    """Process a job through the pipeline."""
    job_row = get_job(ctx, job_id)
    if job_row is None:
        return
    try:
        update_job(ctx, job_id, status="processing_export", error_message=None)
        from ..repositories import export_rois_and_manifest
        manifest_path = export_rois_and_manifest(ctx, job_row)
        job_row = get_job(ctx, job_id)
        if job_row is None:
            return
        if job_row["pipeline_mode"] == "mock":
            run_mock_pipeline(ctx, job_row, manifest_path)
        else:
            run_real_pipeline(ctx, job_row, manifest_path)
    except Exception as exc:
        tb = traceback.format_exc()
        print(tb, flush=True)
        update_job(ctx, job_id, status="failed", error_message=tb)


def run_mock_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Run mock pipeline for testing."""
    mock_delay = max(0, int(ctx.config["pipeline"]["mock_delay_ms"])) / 1000.0
    from .mock_data_service import build_enhanced_mock_pipeline_contract
    pipeline_payload = build_enhanced_mock_pipeline_contract(ctx, job_row, manifest_path)
    pipeline_cfg = ctx.config["pipeline"]

    update_job(ctx, job_row["job_id"], status="processing_slot_yolo", error_message=None)
    time.sleep(mock_delay)
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / pipeline_cfg["slot_summary_filename"]
    write_json(slot_summary_path, pipeline_payload["slot_summary"])

    update_job(ctx, job_row["job_id"], status="processing_component_yolo", slot_summary_path=str(slot_summary_path))
    time.sleep(mock_delay)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / pipeline_cfg["component_summary_filename"]
    write_json(component_summary_path, pipeline_payload["component_summary"])

    update_job(ctx, job_row["job_id"], status="processing_ocr", component_summary_path=str(component_summary_path))
    time.sleep(mock_delay)
    ocr_summary_path = ctx.artifact_dir(job_row, "ocr") / pipeline_cfg["ocr_summary_filename"]
    write_json(ocr_summary_path, pipeline_payload["ocr_summary"])

    update_job(ctx, job_row["job_id"], status="processing_excel", ocr_summary_path=str(ocr_summary_path))
    time.sleep(mock_delay)
    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / pipeline_cfg["excel_filename"]
    pipeline_result_path = excel_dir / pipeline_cfg["pipeline_result_filename"]
    
    from ..core.utils import write_simple_xlsx
    write_simple_xlsx(excel_path, pipeline_payload["excel_rows"])
    write_json(pipeline_result_path, pipeline_payload["pipeline_result"])

    update_job(
        ctx,
        job_row["job_id"],
        status="completed",
        excel_path=str(excel_path),
        error_message=None,
    )


def build_mock_pipeline_contract(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build mock pipeline contract for testing."""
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

    for roi_position, roi in enumerate(roi_entries, start=1):
        page_index = int(roi["page_index"])
        roi_index = int(roi["roi_index"])
        roi_id = str(roi["roi_id"])
        roi_png_path = str(roi["roi_png_path"])
        image_name = Path(roi_png_path).name
        slot_count = 2 + ((roi_index + page_index) % 2)

        slot_records = []
        component_slot_results = []
        ocr_slot_results = []
        pipeline_slot_results = []

        for slot_index in range(1, slot_count + 1):
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            component_id = roi_position * 100 + slot_index
            recognized_code = f"#{page_index + 1}{roi_index}{chr(64 + min(slot_index, 26))}"
            matched_name = f"MOCK-COMP-{page_index + 1}-{roi_index}-{slot_index}"

            if slot_index == 1:
                slot_category = "correct"
                confidence = round(0.9 - roi_position * 0.03, 4)
            else:
                slot_category = "error"
                confidence = 0.0

            slot_records.append({
                "slot_index": slot_index,
                "bbox": {"x0": 32 + (slot_index - 1) * 172, "y0": 28, "x1": 164 + (slot_index - 1) * 172, "y1": 226},
                "slot_category": slot_category,
                "ocr_status": "ok" if slot_category == "correct" else "rejected",
                "recognized_code": recognized_code if slot_category == "correct" else "",
                "confidence": confidence,
                "status": slot_category,
                "failure_reason": "" if slot_category == "correct" else "ocr_no_valid_id",
                "component_count": 2 + slot_index,
                "classification_reasons": f"mock_slot_{slot_category}",
            })

            component_slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "component_count": 2 + slot_index,
                "detections": [
                    {
                        "detection_id": f"{slot_id}_det_001",
                        "bbox_2d": [32.0, 28.0, 70.0, 52.0],
                        "bbox_px": [32, 28, 70, 52],
                        "label": "ID",
                        "score": 0.9821,
                    },
                    {
                        "detection_id": f"{slot_id}_det_002",
                        "bbox_2d": [86.0, 58.0, 154.0, 170.0],
                        "bbox_px": [86, 58, 154, 170],
                        "label": "ACB" if slot_index % 2 else "MCCB",
                        "score": 0.9413,
                    },
                ],
            })

            ocr_slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "ocr_status": "ok" if slot_category == "correct" else "rejected",
                "recognized_code": recognized_code if slot_category == "correct" else "",
                "matched_name": matched_name if slot_category == "correct" else "",
                "confidence": confidence,
                "review_required": slot_category != "correct",
            })

            pipeline_slot_results.append({
                "status": "success",
                "image_path": roi_png_path,
                "slot_id": slot_id,
                "total_components": 2 + slot_index,
                "results": [],
            })

            if slot_category == "correct":
                excel_rows.append({
                    "employee_id": job_row["employee_id"],
                    "job_id": job_row["job_id"],
                    "roi_id": roi_id,
                    "page_index": page_index + 1,
                    "slot_index": slot_index,
                    "recognized_code": recognized_code,
                    "matched_name": matched_name,
                    "confidence": confidence,
                    "status": "selected",
                    "component_count": 2 + slot_index,
                    "source_manifest": source_manifest_path,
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
            "cantake_count": 0,
            "error_count": sum(1 for r in slot_records if r["slot_category"] == "error"),
            "recognized_count": sum(1 for r in slot_records if r["slot_category"] == "correct"),
            "failed_count": sum(1 for r in slot_records if r["slot_category"] == "error"),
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
    review_slots = sum(r["error_count"] for r in slot_roi_results)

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
                "failed_count": total_slots - recognized_slots,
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
                "review_required_count": review_slots,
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
                "review_required_count": review_slots,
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


def run_real_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Run real pipeline with actual models."""
    current_status = job_row.get("status", "")
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]

    if current_status not in ("waiting_slot_review", "waiting_component_review"):
        update_job(ctx, job_row["job_id"], status="processing_slot_yolo", error_message=None)
        slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
        write_json(slot_summary_path, slot_summary)
        
        slot_backend_error = slot_summary.get("slot_backend_error") or (slot_summary.get("notes") and any("model" in note.lower() or "backend" in note.lower() for note in slot_summary["notes"]))
        
        if slot_backend_error:
            generate_demo_excel(ctx, job_row, manifest_path)
            update_job(
                ctx,
                job_row["job_id"],
                status="pending_slot_detection",
                manifest_path=str(manifest_path),
                slot_summary_path=str(slot_summary_path),
                error_message="Slot detection skipped: YOLO model not available. Using demo data for Excel export.",
            )
            return
    else:
        import json
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    update_job(
        ctx,
        job_row["job_id"],
        status="processing_component_yolo",
        manifest_path=str(manifest_path),
        slot_summary_path=str(slot_summary_path),
        error_message=None,
    )

    component_summary = run_real_component_pipeline(ctx, job_row, manifest_path, slot_summary)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    write_json(component_summary_path, component_summary)

    update_job(
        ctx,
        job_row["job_id"],
        status="processing_ocr",
        component_summary_path=str(component_summary_path),
        error_message=None,
    )

    ocr_summary = run_real_ocr_pipeline(ctx, job_row, manifest_path, slot_summary, component_summary)
    ocr_summary_path = ctx.artifact_dir(job_row, "ocr") / ctx.config["pipeline"]["ocr_summary_filename"]
    write_json(ocr_summary_path, ocr_summary)

    update_job(
        ctx,
        job_row["job_id"],
        status="processing_excel",
        ocr_summary_path=str(ocr_summary_path),
        error_message=None,
    )

    generate_excel(ctx, job_row, manifest_path, slot_summary, component_summary, ocr_summary)

    update_job(
        ctx,
        job_row["job_id"],
        status="completed",
        error_message=None,
    )


def run_real_component_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict) -> dict[str, Any]:
    """Run real component detection pipeline."""
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    inference_device = _resolve_inference_device()
    component_model, component_model_path, component_backend_error = load_component_yolo_model(ctx, device=inference_device)

    roi_results = []
    runtime_notes = []
    if component_backend_error:
        runtime_notes.append(component_backend_error)
    if inference_device == "cpu":
        runtime_notes.append("Running component YOLO on CPU (FORCE_CPU or no CUDA available)")

    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        roi_png_path = str(roi_entry["roi_png_path"])
        image_path = ctx.resolve_job_root(job_row) / roi_png_path

        slot_results = []
        for slot_record in roi_entry.get("records", []):
            slot_id = f"{roi_id}_slot_{slot_record['slot_index']:03d}"
            bbox = slot_record.get("bbox", {})
            x0, y0, x1, y1 = bbox.get("x0", 0), bbox.get("y0", 0), bbox.get("x1", 0), bbox.get("y1", 0)

            component_detections = []
            if component_model and x1 > x0 and y1 > y0:
                try:
                    import cv2
                    import numpy as np
                    image = cv2.imread(str(image_path))
                    if image is None:
                        image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                    
                    if image is not None:
                        slot_crop = image[y0:y1, x0:x1]
                        if slot_crop.size > 0:
                            results = component_model.predict(
                                source=slot_crop,
                                conf=float(ctx.config["pipeline"].get("component_confidence", 0.25)),
                                imgsz=int(ctx.config["pipeline"].get("component_imgsz", 640)),
                                max_det=int(ctx.config["pipeline"].get("component_max_det", 100)),
                                device=inference_device,
                                verbose=False,
                                save=False,
                            )[0]

                            for idx, box in enumerate(results.boxes):
                                cls = int(box.cls.item())
                                conf = float(box.conf.item())
                                label = component_model.names.get(cls, str(cls))
                                xyxy = box.xyxy[0].tolist()
                                component_detections.append({
                                    "detection_id": f"{slot_id}_det_{idx:03d}",
                                    "bbox_2d": [float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])],
                                    "bbox_px": [int(xyxy[0]), int(xyxy[1]), int(xyxy[2]), int(xyxy[3])],
                                    "label": label,
                                    "score": conf,
                                })
                except Exception as exc:
                    runtime_notes.append(f"Component detection failed for {slot_id}: {exc}")

            slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_record["slot_index"],
                "component_count": len(component_detections),
                "detections": component_detections,
            })

        roi_results.append({
            "roi_id": roi_id,
            "page_index": roi_entry.get("page_index", 0),
            "page_number": roi_entry.get("page_number", 1),
            "roi_index": roi_entry.get("roi_index", 0),
            "roi_png_path": roi_png_path,
            "slot_results": slot_results,
        })

    total_detections = sum(len(s["detections"]) for r in roi_results for s in r["slot_results"])

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "component_summary",
        "stage": "component_yolo",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
            "detection_count_total": total_detections,
        },
        "roi_results": roi_results,
        "component_backend_error": component_backend_error,
        "notes": runtime_notes,
    }


def run_real_ocr_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict) -> dict[str, Any]:
    """Run real OCR pipeline with context binding."""
    runtime_notes = []
    inference_device = _resolve_inference_device()

    try:
        from ..modules.fusion_ocr.ocr_runner import build_ocr, run_ocr
        from pathlib import Path
        det_model_path = Path(ctx.config["models"]["ocr_det_model"])
        rec_model_path = Path(ctx.config["models"]["ocr_rec_model"])
        ocr = build_ocr(det_model_path, rec_model_path, device=inference_device)
    except Exception as exc:
        runtime_notes.append(f"OCR init failed: {exc}")
        ocr = None

    roi_results = []
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        roi_png_path = str(roi_entry["roi_png_path"])
        image_path = ctx.resolve_job_root(job_row) / roi_png_path

        slot_results = []
        for slot_record in roi_entry.get("records", []):
            slot_id = f"{roi_id}_slot_{slot_record['slot_index']:03d}"
            bbox = slot_record.get("bbox", {})
            x0, y0, x1, y1 = bbox.get("x0", 0), bbox.get("y0", 0), bbox.get("x1", 0), bbox.get("y1", 0)

            recognized_code = ""
            matched_name = ""
            confidence = 0.0
            ocr_status = "not_run"

            if ocr and x1 > x0 and y1 > y0:
                try:
                    import cv2
                    import numpy as np
                    image = cv2.imread(str(image_path))
                    if image is None:
                        image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                    
                    if image is not None:
                        slot_crop = image[y0:y1, x0:x1]
                        if slot_crop.size > 0:
                            import tempfile
                            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                                temp_path = Path(f.name)
                            cv2.imwrite(str(temp_path), slot_crop)
                            ocr_result = run_ocr(ocr, temp_path)
                            temp_path.unlink()
                            
                            if ocr_result.get("status") == "success":
                                texts = ocr_result.get("rec_texts", [])
                                scores = ocr_result.get("rec_scores", [])
                                for text, score in zip(texts, scores):
                                    if score > confidence:
                                        recognized_code = text
                                        confidence = score
                                ocr_status = "ok" if recognized_code else "rejected"
                except Exception as exc:
                    runtime_notes.append(f"OCR failed for {slot_id}: {exc}")
                    ocr_status = "error"

            slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_record["slot_index"],
                "ocr_status": ocr_status,
                "recognized_code": recognized_code,
                "matched_name": matched_name,
                "confidence": confidence,
                "review_required": ocr_status not in ("ok", "not_run"),
            })

        roi_results.append({
            "roi_id": roi_id,
            "page_index": roi_entry.get("page_index", 0),
            "page_number": roi_entry.get("page_number", 1),
            "roi_index": roi_entry.get("roi_index", 0),
            "roi_png_path": roi_png_path,
            "slot_results": slot_results,
        })

    selected_count = sum(1 for r in roi_results for s in r["slot_results"] if s["ocr_status"] == "ok")
    review_required_count = sum(1 for r in roi_results for s in r["slot_results"] if s["review_required"])

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "ocr_summary",
        "stage": "ocr_context_binding",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
            "selected_count": selected_count,
            "review_required_count": review_required_count,
        },
        "roi_results": roi_results,
        "notes": runtime_notes,
    }


def generate_excel(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict, ocr_summary: dict) -> None:
    """Generate Excel from pipeline results with full fusion logic.

    Fusion strategy (per ROI):
    1. Collect all detections (OCR-derived + YOLO component detections)
    2. Route each detection by label:
       - CONTEXT_LABELS (ID, LineName) → context info, not a row
       - BREAKER_LABELS (ACB, MCCB, etc.) → OCR rule naming via bind_compartment
       - DIRECT_NAME_LABELS (standard parts) → direct name mapping
       - RETRIEVAL_LABELS (Components) → pending retrieval
       - others → ignored or fallback
    3. Each component detection produces one Excel row.
    """
    from ..modules.fusion_ocr.context_binding import bind_compartment
    from ..modules.fusion_ocr.component_name import BREAKER_TERMS, name_from_ocr, split_excel_name_fields
    from ..modules.fusion_ocr.router import (
        route_label,
        canonical_label,
        BREAKER_LABELS,
        CONTEXT_LABELS,
        DIRECT_NAME_LABELS,
    )
    from ..modules.fusion_ocr.dedup import deduplicate_components
    from ..modules.fusion_ocr.direct_name import direct_name_excel_row, load_direct_name_mapping
    from dataclasses import asdict
    import re
    import logging
    from pathlib import Path

    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]

    excel_rows = []
    sequence_number = 1
    review_required_count = 0

    direct_name_mapping = {}
    mapping_path = ctx.config.get("models", {}).get("direct_name_mapping_path", "")
    if mapping_path:
        try:
            mapping_full_path = Path(mapping_path)
            if not mapping_full_path.is_absolute():
                mapping_full_path = Path(__file__).resolve().parent.parent.parent.parent / mapping_path
            if mapping_full_path.exists():
                direct_name_mapping = load_direct_name_mapping(str(mapping_full_path))
                logging.info(f"[pipeline] Loaded {len(direct_name_mapping)} direct name mappings")
            else:
                logging.warning(f"[pipeline] Direct name mapping file not found: {mapping_full_path}")
        except Exception as exc:
            logging.error(f"[pipeline] Failed to load direct name mapping: {exc}", exc_info=True)

    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        page_index = roi_entry.get("page_index", 0)
        roi_png_path = str(roi_entry.get("roi_png_path", ""))

        slot_ocr_map = {}
        for ocr_roi in ocr_summary.get("roi_results", []):
            if str(ocr_roi.get("roi_id", "")) == roi_id:
                for ocr_slot in ocr_roi.get("slot_results", []):
                    slot_ocr_map[ocr_slot["slot_id"]] = ocr_slot
                break

        slot_comp_map = {}
        for comp_roi in component_summary.get("roi_results", []):
            if str(comp_roi.get("roi_id", "")) == roi_id:
                for comp_slot in comp_roi.get("slot_results", []):
                    slot_comp_map[comp_slot["slot_id"]] = comp_slot
                break

        detections = []
        ocr_results = {}

        for slot_record in roi_entry.get("records", []):
            slot_index = slot_record["slot_index"]
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            bbox = slot_record.get("bbox", {})
            x0, y0, x1, y1 = bbox.get("x0", 0), bbox.get("y0", 0), bbox.get("x1", 0), bbox.get("y1", 0)
            slot_score = slot_record.get("confidence", 0.0)

            ocr_result = slot_ocr_map.get(slot_id, {})
            recognized_code = ocr_result.get("recognized_code", "")
            code_upper = recognized_code.upper().strip()
            ocr_conf = ocr_result.get("confidence", 0.0)

            det_idx = 0

            if recognized_code:
                for term in BREAKER_TERMS.keys():
                    if term in code_upper:
                        det_id = f"{slot_id}_ocr_breaker_{det_idx}"
                        detections.append({
                            "detection_id": det_id,
                            "label": term,
                            "bbox": [x0, y0, x1, y1],
                            "score": ocr_conf,
                            "slot_id": slot_id,
                            "source": "ocr",
                        })
                        ocr_results[det_id] = {
                            "rec_texts": [recognized_code],
                            "rec_scores": [ocr_conf],
                        }
                        det_idx += 1
                        break

            id_match = re.search(r"#?(\d{1,2}[A-Z])", code_upper)
            if id_match:
                det_id = f"{slot_id}_ocr_id_{det_idx}"
                detections.append({
                    "detection_id": det_id,
                    "label": "ID",
                    "bbox": [x0, y0, x1, y1],
                    "score": ocr_conf,
                    "slot_id": slot_id,
                    "source": "ocr",
                })
                ocr_results[det_id] = {
                    "rec_texts": [recognized_code],
                    "rec_scores": [ocr_conf],
                }
                det_idx += 1

            comp_slot = slot_comp_map.get(slot_id, {})
            for det in comp_slot.get("detections", []):
                det_bbox = det.get("bbox_px", [0, 0, 0, 0])
                det_label_raw = det.get("label", "")
                det_label = canonical_label(det_label_raw)

                if det_label == "Components" and recognized_code:
                    for term in BREAKER_TERMS.keys():
                        if term in code_upper:
                            det_label = term
                            break
                    if det_label == "Components":
                        for direct_name in DIRECT_NAME_LABELS:
                            if direct_name.replace("_", "") in code_upper.replace("_", ""):
                                det_label = direct_name
                                break

                det_id = det.get("detection_id", "")
                detections.append({
                    "detection_id": det_id,
                    "label": det_label,
                    "bbox": det_bbox,
                    "score": det.get("score", 0.0),
                    "slot_id": slot_id,
                    "source": "yolo",
                })
                ocr_results[det_id] = {
                    "rec_texts": [recognized_code] if recognized_code else [],
                    "rec_scores": [ocr_conf] if recognized_code else [],
                }

        dedup_result = deduplicate_components(detections, mode="semantic_unique")
        deduped_detections = dedup_result.kept

        deduped_ocr_results = {}
        for d in deduped_detections:
            did = d["detection_id"]
            if did in ocr_results:
                deduped_ocr_results[did] = ocr_results[did]

        fusion_payload = {
            "detections": deduped_detections,
            "ocr_results": deduped_ocr_results,
            "compartment_image_path": str(ctx.resolve_job_root(job_row) / roi_png_path),
        }

        fusion_id_text = ""
        fusion_line_name = ""
        fusion_breaker_rows = []
        fusion_context_notes = []

        try:
            fusion_result = bind_compartment(fusion_payload)
            fusion_id_text = fusion_result.get("context", {}).get("id_text", "")
            fusion_line_name = fusion_result.get("context", {}).get("line_name", "")
            fusion_context_notes = fusion_result.get("context", {}).get("review_notes", [])
            for row in fusion_result.get("rows", []):
                if isinstance(row, dict):
                    fusion_breaker_rows.append(row)
        except Exception as exc:
            logging.error(f"[pipeline] bind_compartment failed for {roi_id}: {exc}", exc_info=True)

        breaker_row_ids = {row.get("detection_id", "") for row in fusion_breaker_rows}

        for det in deduped_detections:
            det_id = det.get("detection_id", "")
            det_label = det.get("label", "")
            slot_id = det.get("slot_id", "")
            route, reason, _success = route_label(det_label)
            conflict_notes = det.get("conflict_notes", [])

            slot_ocr_result = slot_ocr_map.get(slot_id, {})
            slot_recognized_code = slot_ocr_result.get("recognized_code", "")
            slot_top_left = slot_recognized_code if slot_recognized_code else fusion_id_text

            if route == "ocr_context":
                continue

            if det_id in breaker_row_ids and route == "ocr_rule_name":
                for frow in fusion_breaker_rows:
                    if frow.get("detection_id", "") == det_id:
                        excel_row_data = frow.get("excel_row", {})
                        if isinstance(excel_row_data, dict):
                            review_reason = excel_row_data.get("review_reason", "")
                            if review_reason:
                                review_required_count += 1
                            excel_rows.append({
                                "sequence_number": sequence_number,
                                "line1": excel_row_data.get("line1", ""),
                                "line2": excel_row_data.get("line2", ""),
                                "line3": excel_row_data.get("line3", ""),
                                "line4": excel_row_data.get("line4", ""),
                                "top_left_corner": slot_top_left,
                                "top_right_corner": excel_row_data.get("top_right_corner", fusion_line_name),
                                "review_reason": review_reason,
                            })
                            sequence_number += 1
                        break
                continue

            if route == "direct_name":
                row_dict, _status = direct_name_excel_row(det_label, direct_name_mapping, nearest_slot_id=slot_top_left)
                review_reason = row_dict.get("review_reason", "")
                if review_reason:
                    review_required_count += 1
                excel_rows.append({
                    "sequence_number": sequence_number,
                    "line1": row_dict.get("line1", ""),
                    "line2": row_dict.get("line2", ""),
                    "line3": row_dict.get("line3", ""),
                    "line4": row_dict.get("line4", ""),
                    "top_left_corner": slot_top_left,
                    "top_right_corner": row_dict.get("top_right_corner", ""),
                    "review_reason": review_reason,
                })
                sequence_number += 1
                continue

            if route == "retrieval_pending":
                ocr_det = deduped_ocr_results.get(det_id, {})
                rec_texts = ocr_det.get("rec_texts", [])
                line1_text = rec_texts[0] if rec_texts else ""
                excel_rows.append({
                    "sequence_number": sequence_number,
                    "line1": line1_text,
                    "line2": "",
                    "line3": "",
                    "line4": "",
                    "top_left_corner": slot_top_left,
                    "top_right_corner": fusion_line_name,
                    "review_reason": "元件待检索确认",
                })
                review_required_count += 1
                sequence_number += 1
                continue

            if route == "ocr_rule_name":
                ocr_det = deduped_ocr_results.get(det_id, {})
                rec_texts = ocr_det.get("rec_texts", [])
                try:
                    nresult = name_from_ocr(det_label, {"rec_texts": rec_texts})
                    review_reason = "；".join(nresult.warnings) if nresult.warnings else ""
                    if nresult.normalized_label:
                        line1, line2, line3, line4 = split_excel_name_fields(
                            device=nresult.normalized_label,
                            current=nresult.current,
                            pole=nresult.pole,
                            function=nresult.function,
                            object_text=nresult.object_text,
                        )
                    else:
                        line1 = nresult.english_name or (rec_texts[0] if rec_texts else "")
                        line2 = ""
                        line3 = ""
                        line4 = ""
                except Exception:
                    line1 = rec_texts[0] if rec_texts else det_label
                    line2 = ""
                    line3 = ""
                    line4 = ""
                    review_reason = "命名解析失败，请审核"
                if review_reason:
                    review_required_count += 1
                excel_rows.append({
                    "sequence_number": sequence_number,
                    "line1": line1,
                    "line2": line2,
                    "line3": line3,
                    "line4": line4,
                    "top_left_corner": slot_top_left,
                    "top_right_corner": fusion_line_name,
                    "review_reason": review_reason,
                })
                sequence_number += 1
                continue

        if not excel_rows or all(r.get("roi_id") != roi_id for r in excel_rows[-min(100, len(excel_rows)):]):
            for slot_record in roi_entry.get("records", []):
                slot_index = slot_record["slot_index"]
                slot_id = f"{roi_id}_slot_{slot_index:03d}"
                ocr_result = slot_ocr_map.get(slot_id, {})
                recognized_code = ocr_result.get("recognized_code", "")
                if not recognized_code:
                    continue
                already_has = any(
                    r.get("slot_id") == slot_id and r.get("line1") == recognized_code
                    for r in excel_rows
                )
                if not already_has:
                    review_reason = "仅OCR识别，无元件检测"
                    review_required_count += 1
                    excel_rows.append({
                    "sequence_number": sequence_number,
                    "line1": recognized_code,
                    "line2": "",
                    "line3": "",
                    "line4": "",
                    "top_left_corner": recognized_code,
                    "top_right_corner": "",
                    "review_reason": review_reason,
                })
                sequence_number += 1

    from ..core.utils import write_simple_xlsx
    write_simple_xlsx(excel_path, excel_rows)

    pipeline_result = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "pipeline_result",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(slot_summary.get("roi_results", [])),
            "slot_count_total": sum(len(r["records"]) for r in slot_summary.get("roi_results", [])),
            "exported_count": len(excel_rows),
            "review_required_count": review_required_count,
        },
        "export": {
            "exported_count": len(excel_rows),
            "manual_review_messages": [],
            "output_file": str(excel_path),
        },
        "roi_results": [],
    }
    write_json(pipeline_result_path, pipeline_result)

    update_job(
        ctx,
        job_row["job_id"],
        excel_path=str(excel_path),
    )


def generate_demo_excel(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Generate demo Excel file when real models are not available."""
    manifest_payload = read_json(manifest_path, {}) or {}
    roi_entries = manifest_payload.get("rois") or []
    
    excel_rows = []
    for roi_position, roi in enumerate(roi_entries, start=1):
        page_index = int(roi["page_index"])
        roi_index = int(roi["roi_index"])
        roi_id = str(roi["roi_id"])
        slot_count = 2 + ((roi_index + page_index) % 3)
        
        for slot_index in range(1, slot_count + 1):
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            recognized_code = f"#{page_index + 1}{roi_index}{chr(64 + min(slot_index, 26))}"
            matched_name = f"ACB-INCOMING-{page_index + 1}-{roi_index + 1}-{slot_index}"
            
            excel_rows.append({
                "sequence_number": len(excel_rows) + 1,
                "line1": f"{recognized_code} - {matched_name}",
                "line2": "",
                "line3": f"LINE-{page_index + 1}-{chr(65 + roi_index)}",
                "line4": "",
                "top_left_corner": f"TL-{page_index + 1}-{slot_index}",
                "top_right_corner": f"TR-{page_index + 1}-{slot_index}",
                "review_reason": "",
            })
    
    if not excel_rows:
        for i in range(1, 11):
            excel_rows.append({
                "sequence_number": i,
                "line1": f"#{i}A - ACB-INCOMING-{i}",
                "line2": "",
                "line3": f"LINE-{i}-A",
                "line4": "",
                "top_left_corner": f"TL-1-{i}",
                "top_right_corner": f"TR-1-{i}",
                "review_reason": "",
            })
    
    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]
    
    from ..core.utils import write_simple_xlsx
    write_simple_xlsx(excel_path, excel_rows)
    
    pipeline_result = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "pipeline_result",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_entries),
            "slot_count_total": len(excel_rows),
            "exported_count": len(excel_rows),
            "review_required_count": 0,
        },
        "export": {
            "exported_count": len(excel_rows),
            "manual_review_messages": [],
            "output_file": str(excel_path),
        },
        "roi_results": [],
    }
    write_json(pipeline_result_path, pipeline_result)


def run_real_slot_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Run real slot detection pipeline."""
    slot_summary = build_real_slot_summary(ctx, job_row, manifest_path)
    return slot_summary


def build_real_slot_summary(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build real slot summary from YOLO detection."""
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    inference_device = _resolve_inference_device()
    slot_model, slot_model_path, slot_backend_error = load_slot_yolo_model(ctx, device=inference_device)

    total_slots = 0
    recognized_slots = 0
    roi_results = []
    runtime_notes = []
    if slot_backend_error:
        runtime_notes.append(slot_backend_error)
    if inference_device == "cpu":
        runtime_notes.append("Running slot YOLO on CPU (FORCE_CPU or no CUDA available)")

    for roi in manifest_payload.get("rois") or []:
        roi_id = str(roi["roi_id"])
        image_path = ctx.resolve_job_root(job_row) / roi["roi_png_path"]
        slot_crop_dir = ctx.artifact_dir(job_row, "slot_yolo") / "crops" / roi_id
        debug_dir = ctx.artifact_dir(job_row, "slot_yolo") / "debug"
        ensure_dir(slot_crop_dir)
        ensure_dir(debug_dir)

        slot_records = []
        candidate_count_raw = 0
        candidate_count_final = 0
        debug_path = ""

        try:
            import cv2
            import numpy as np
        except Exception as exc:
            runtime_notes.append(f"cv2/numpy import failed: {exc}")
            image = None
        else:
            try:
                image = cv2.imread(str(image_path))
                if image is None:
                    image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
            except Exception as exc:
                runtime_notes.append(f"Failed to read ROI image via cv2: {exc}")
                image = None

        if image is None:
            runtime_notes.append(f"Failed to read ROI image: {image_path}")
        elif slot_model is None:
            runtime_notes.append("Slot YOLO model not loaded")
        else:
            height, width = image.shape[:2]
            try:
                prediction = slot_model.predict(
                    source=image,
                    conf=float(ctx.config["pipeline"].get("slot_confidence", 0.25)),
                    imgsz=int(ctx.config["pipeline"].get("slot_imgsz", 1280)),
                    max_det=int(ctx.config["pipeline"].get("slot_max_det", 120)),
                    device=inference_device,
                    verbose=False,
                    save=False,
                )[0]
            except Exception as exc:
                runtime_notes.append(f"Slot YOLO predict failed: {exc}")
                prediction = None

            boxes = getattr(prediction, "boxes", []) if prediction is not None else []
            names = getattr(slot_model, "names", {}) or {}
            detections = []
            for box in boxes:
                cls_idx = int(box.cls.item())
                score = float(box.conf.item())
                x0, y0, x1, y1 = [float(value) for value in box.xyxy[0].tolist()]
                bbox_px = [
                    max(0, min(width, int(round(x0)))),
                    max(0, min(height, int(round(y0)))),
                    max(0, min(width, int(round(x1)))),
                    max(0, min(height, int(round(y1)))),
                ]
                if bbox_px[2] <= bbox_px[0] or bbox_px[3] <= bbox_px[1]:
                    continue
                detections.append({
                    "label": str(names.get(cls_idx, cls_idx)),
                    "score": score,
                    "bbox_px": bbox_px,
                    "class_index": cls_idx,
                })

            candidate_count_raw = len(detections)
            
            # Deduplication
            slot_dedup_cfg = ((ctx.config.get("dedup") or {}).get("slot") or {})
            if bool(slot_dedup_cfg.get("enabled", True)):
                from ..modules.fusion_ocr import deduplicate_slots
                dedup_result = deduplicate_slots(
                    detections,
                    iou_threshold=float(slot_dedup_cfg.get("iou_threshold", 0.60)),
                    containment_threshold=float(slot_dedup_cfg.get("containment_threshold", 0.85)),
                )
                detections = dedup_result.kept

            detections = sort_detections_reading_order(detections)
            candidate_count_final = len(detections)

            try:
                debug_image = image.copy()
                for slot_index, det in enumerate(detections, start=1):
                    x0, y0, x1, y1 = det["bbox_px"]
                    cv2.rectangle(debug_image, (x0, y0), (x1, y1), (0, 180, 0), 2)
                    cv2.putText(
                        debug_image,
                        f"{slot_index:03d} {det['score']:.2f}",
                        (x0, max(18, y0 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 120, 0),
                        2,
                    )
                debug_abs = debug_dir / f"{roi_id}.png"
                cv2.imwrite(str(debug_abs), debug_image)
                debug_path = artifact_relpath(ctx, job_row, debug_abs)
            except Exception:
                debug_path = ""

            for slot_index, det in enumerate(detections, start=1):
                x0, y0, x1, y1 = det["bbox_px"]
                slot_id = f"{roi_id}_slot_{slot_index:03d}"
                crop_abs = slot_crop_dir / f"{slot_id}.png"
                crop = image[y0:y1, x0:x1]
                cv2.imwrite(str(crop_abs), crop)
                total_slots += 1
                recognized_slots += 1

                slot_records.append({
                    "slot_index": slot_index,
                    "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                    "slot_category": "correct",
                    "ocr_status": "not_run",
                    "recognized_code": "",
                    "confidence": float(det["score"]),
                    "status": "detected",
                    "failure_reason": "",
                    "component_count": 0,
                    "classification_reasons": f"slot_yolo_label:{det['label']}",
                    "slot_crop_path": artifact_relpath(ctx, job_row, crop_abs),
                    "label_crop_path": "",
                    "source_backend": "ultralytics_yolo",
                    "source_model": slot_model_path.name if slot_model_path else "",
                    "source_label": det["label"],
                })

        roi_results.append({
            "roi_id": roi_id,
            "page_index": int(roi["page_index"]),
            "page_number": int(roi["page_number"]),
            "roi_index": int(roi["roi_index"]),
            "roi_png_path": roi["roi_png_path"],
            "image_name": Path(image_path).name,
            "candidate_count_raw": candidate_count_raw,
            "candidate_count_final": candidate_count_final,
            "slot_like_count": candidate_count_final,
            "correct_count": len(slot_records),
            "cantake_count": 0,
            "error_count": 0 if slot_records else 1,
            "recognized_count": len(slot_records),
            "failed_count": 0 if slot_records else 1,
            "debug_path": debug_path,
            "records": slot_records,
        })

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "slot_summary",
        "stage": "slot_yolo",
        "job": contract_job_meta(job_row),
        "source_manifest_path": artifact_relpath(ctx, job_row, manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": total_slots,
            "recognized_count": recognized_slots,
            "review_count": 0,
            "failed_count": total_slots - recognized_slots,
        },
        "artifacts": {
            "manifest_path": artifact_paths["manifest_path"],
            "slot_summary_path": artifact_paths["slot_summary_path"],
        },
        "mode": "real",
        "slot_backend": "ultralytics_yolo",
        "model_path": str(slot_model_path) if slot_model_path else "",
        "slot_backend_error": slot_backend_error,
        "notes": runtime_notes,
        "roi_results": roi_results,
    }


def load_slot_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load slot YOLO model."""
    raw_path = str(ctx.config["models"].get("slot_yolo_model") or "").strip()
    if not raw_path:
        return None, None, "models.slot_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    if not model_path.exists():
        return None, model_path, f"Slot YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
        except Exception:
            resolved_device = "cpu"

    try:
        from ultralytics import YOLO
    except Exception as exc:
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        model = YOLO(str(model_path))
        try:
            model.to(resolved_device)
        except Exception as exc:
            print(f"[pipeline] warn: failed to move slot YOLO to {resolved_device}: {exc}", flush=True)
        return model, model_path, None
    except Exception as exc:
        return None, model_path, f"Failed to load slot YOLO model: {exc}"


def load_component_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load component YOLO model."""
    raw_path = str(ctx.config["models"].get("component_yolo_model") or "").strip()
    if not raw_path:
        return None, None, "models.component_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    if not model_path.exists():
        return None, model_path, f"Component YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
        except Exception:
            resolved_device = "cpu"

    try:
        from ultralytics import YOLO
    except Exception as exc:
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        model = YOLO(str(model_path))
        try:
            model.to(resolved_device)
        except Exception as exc:
            print(f"[pipeline] warn: failed to move component YOLO to {resolved_device}: {exc}", flush=True)
        return model, model_path, None
    except Exception as exc:
        return None, model_path, f"Failed to load component YOLO model: {exc}"


def sort_detections_reading_order(detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort detections by reading order (top-to-bottom, left-to-right)."""
    if not detections:
        return []
    heights = [max(1, int(det["bbox_px"][3]) - int(det["bbox_px"][1])) for det in detections]
    median_height = sorted(heights)[len(heights) // 2]
    row_tol = max(20, int(median_height * 0.45))

    def key(det: dict[str, Any]) -> tuple[int, int, int]:
        x0, y0, _x1, y1 = [int(v) for v in det["bbox_px"]]
        cy = (y0 + y1) // 2
        return (cy // row_tol, x0, y0)

    return sorted(detections, key=key)
