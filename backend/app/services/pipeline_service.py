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
    """Process a job through the pipeline.

    Resumes from current status. If the job is in `waiting_slot_review` or
    `waiting_component_review`, the pipeline picks up from the saved slot
    summary and runs component / OCR / Excel without re-running YOLO.
    """
    job_row = get_job(ctx, job_id)
    if job_row is None:
        return

    current_status = job_row.get("status", "")

    # Refuse to re-enter if a previous run is still in-flight
    in_flight_prefixes = ("processing_", "uploaded", "annotating", "queued")
    if current_status.startswith(in_flight_prefixes):
        print(f"[pipeline] {job_id} already in-flight (status={current_status}); skipping", flush=True)
        return

    try:
        # Only mark as processing_export when starting from a fresh state
        if current_status not in ("waiting_slot_review", "waiting_component_review", "completed"):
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
                        "score": 0.9821,
                    },
                    {
                        "detection_id": f"{slot_id}_det_002",
                        "bbox_2d": [86.0, 58.0, 154.0, 170.0],
                        "bbox_px": [86, 58, 154, 170],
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

    if current_status not in ("waiting_component_review", "completed"):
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
        
        update_job(
            ctx,
            job_row["job_id"],
            status="waiting_slot_review",
            manifest_path=str(manifest_path),
            slot_summary_path=str(slot_summary_path),
            error_message=None,
        )
        return
    
    import json
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]
    
    if current_status == "waiting_component_review":
        if not slot_summary_path.exists():
            slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
        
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
    else:
        if not slot_summary_path.exists():
            slot_summary = _build_slot_summary_from_db(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
        
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    component_summary = run_real_component_pipeline(ctx, job_row, manifest_path, slot_summary)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    write_json(component_summary_path, component_summary)

    update_job(
        ctx,
        job_row["job_id"],
        status="processing_excel",
        component_summary_path=str(component_summary_path),
        error_message=None,
    )

    ocr_summary_path = ctx.artifact_dir(job_row, "ocr") / ctx.config["pipeline"]["ocr_summary_filename"]
    write_json(ocr_summary_path, {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "ocr_summary",
        "stage": "ocr",
        "notes": ["OCR skipped: Using MiniMax M3 for component extraction directly"],
        "roi_results": [],
    })

    generate_excel(ctx, job_row, manifest_path, slot_summary, component_summary)

    excel_path = ctx.artifact_dir(job_row, "excel") / ctx.config["pipeline"]["excel_filename"]

    update_job(
        ctx,
        job_row["job_id"],
        status="completed",
        component_summary_path=str(component_summary_path),
        ocr_summary_path=str(ocr_summary_path),
        excel_path=str(excel_path),
        error_message=None,
    )


def run_real_component_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict) -> dict[str, Any]:
    """Run component detection pipeline using Doubao Seed 1.6 Vision (default), MiniMax M3, or Local GLM-4.6V-Flash."""
    from .minimax_api_service import create_minimax_service, load_component_mapping
    from .doubao_api_service import create_doubao_service
    from .local_glm_service import create_local_glm_service

    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)

    roi_results = []
    runtime_notes = []
    component_backend_error = None

    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    
    print(f"[MiniMax] Starting component detection pipeline for job: {job_row['job_id']}", flush=True)

    component_mapping = {}
    try:
        mapping_path = Path(ctx.config.get("pipeline", {}).get("component_mapping_path", "config/元件映射表.md"))
        print(f"[Mapping] Component mapping config path: {mapping_path}", flush=True)
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        print(f"[Mapping] Component mapping absolute path: {mapping_path}", flush=True)
        print(f"[Mapping] Component mapping path exists: {mapping_path.exists()}", flush=True)
        component_mapping = load_component_mapping(mapping_path)
        print(f"[Mapping] Loaded {len(component_mapping)} component mapping entries", flush=True)
        runtime_notes.append(f"Loaded {len(component_mapping)} component mapping entries")
        if component_mapping:
            first_entry = list(component_mapping.keys())[0]
            print(f"[Mapping] First mapping entry: {first_entry}", flush=True)
    except Exception as exc:
        print(f"[Mapping] Error: Failed to load component mapping: {exc}", flush=True)
        runtime_notes.append(f"Failed to load component mapping: {exc}")

    api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()

    try:
        if api_provider == "minimax":
            print(f"[MiniMax] Creating MiniMax API service...", flush=True)
            api_service = create_minimax_service(ctx.config)
            print(f"[MiniMax] MiniMax API service created successfully", flush=True)
            runtime_notes.append("Using MiniMax M3 for component extraction")
        elif api_provider == "local_glm":
            print(f"[LocalGLM] Creating Local GLM-4.6V-Flash service...", flush=True)
            api_service = create_local_glm_service(ctx.config)
            print(f"[LocalGLM] Local GLM service created successfully", flush=True)
            runtime_notes.append("Using Local GLM-4.6V-Flash for component extraction")
        else:
            print(f"[Doubao] Creating Doubao Seed 1.6 Vision API service...", flush=True)
            api_service = create_doubao_service(ctx.config)
            print(f"[Doubao] Doubao API service created successfully", flush=True)
            runtime_notes.append("Using Doubao Seed 1.6 Vision for component extraction")
    except Exception as exc:
        if api_provider == "minimax":
            component_backend_error = f"MiniMax service initialization failed: {exc}"
            print(f"[MiniMax] Error: {component_backend_error}", flush=True)
        elif api_provider == "local_glm":
            component_backend_error = f"Local GLM service initialization failed: {exc}"
            print(f"[LocalGLM] Error: {component_backend_error}", flush=True)
        else:
            component_backend_error = f"Doubao service initialization failed: {exc}"
            print(f"[Doubao] Error: {component_backend_error}", flush=True)
        runtime_notes.append(component_backend_error)
        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": contract_job_meta(job_row),
            "source_manifest_path": str(manifest_path),
            "summary": {
                "roi_count": 0,
                "slot_count_total": 0,
                "detection_count_total": 0,
            },
            "roi_results": [],
            "component_backend_error": component_backend_error,
            "notes": runtime_notes,
        }

    total_slots = sum(len(r.get("records", [])) for r in slot_summary.get("roi_results", []))
    processed_slots = 0
    
    slot_tasks = []
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        roi_png_path = str(roi_entry["roi_png_path"])
        roi_index = roi_entry.get("roi_index", 0)

        for slot_record in roi_entry.get("records", []):
            slot_id = f"{roi_id}_slot_{slot_record['slot_index']:03d}"
            slot_crop_path = slot_record.get("slot_crop_path", "")
            
            if slot_crop_path:
                crop_abs_path = ctx.resolve_job_root(job_row) / slot_crop_path
                if crop_abs_path.exists():
                    slot_tasks.append({
                        "roi_id": roi_id,
                        "roi_png_path": roi_png_path,
                        "roi_index": roi_index,
                        "slot_id": slot_id,
                        "slot_record": slot_record,
                        "crop_abs_path": crop_abs_path,
                    })
    
    provider_name = "MiniMax" if api_provider == "minimax" else "Doubao"
    
    image_paths = [task["crop_abs_path"] for task in slot_tasks]
    slot_ids = [task["slot_id"] for task in slot_tasks]
    
    if api_provider == "doubao":
        print(f"[Doubao] Using multi-slot API for {len(slot_tasks)} slots (keys-only mapping)...", flush=True)
        results = api_service.extract_components_multi_slot(
            image_paths, slot_ids, component_mapping=component_mapping, max_images_per_request=4
        )
        print(f"[Doubao] Multi-slot API completed, filling mapping details...", flush=True)
        results = api_service.fill_mapping_details(results, component_mapping)
    else:
        print(f"[{provider_name}] Starting parallel processing of {len(slot_tasks)} slots with {4} workers...", flush=True)
        results_list = api_service.extract_components_batch(image_paths, component_mapping=component_mapping, max_workers=4)
        results = {slot_ids[i]: {"slot_id": slot_ids[i], **results_list[i]} for i in range(len(slot_ids))}
    
    roi_results_dict = {}
    
    for task in slot_tasks:
        roi_id = task["roi_id"]
        roi_png_path = task["roi_png_path"]
        roi_index = task["roi_index"]
        slot_id = task["slot_id"]
        slot_record = task["slot_record"]
        
        component_detections = []
        
        try:
            print(f"[{provider_name}] Processing slot {processed_slots + 1}/{total_slots}: {slot_id}", flush=True)
            
            if slot_id not in results:
                print(f"[{provider_name}] No result for {slot_id}", flush=True)
                processed_slots += 1
                continue
                
            result = results[slot_id]
            
            if "error" in result:
                print(f"[{provider_name}] Error for {slot_id}: {result['error']}", flush=True)
                runtime_notes.append(f"{provider_name} failed for {slot_id}: {result['error']}")
            else:
                components = result.get("components", [])
                print(f"[{provider_name}] Success for {slot_id}: detected {len(components)} components", flush=True)
                
                for idx, comp in enumerate(components):
                    id_text = comp.get("id_text", "").strip()
                    line_name = comp.get("line_name", "").strip()
                    specification = comp.get("specification", "").strip()
                    line1 = comp.get("line1", "").strip()
                    line2 = comp.get("line2", "").strip()
                    line3 = comp.get("line3", "").strip()
                    line4 = comp.get("line4", "").strip()
                    matched_mapping_key = comp.get("matched_mapping_key", "").strip()
                    top_left_corner = comp.get("top_left_corner", "").strip()
                    top_right_corner = comp.get("top_right_corner", "").strip()
                    review_reason = comp.get("review_reason", "").strip()

                    if api_provider != "doubao":
                        matched_key = None
                        best_score = 0
                        
                        if component_mapping and matched_mapping_key:
                            if matched_mapping_key in component_mapping:
                                matched_key = matched_mapping_key
                                print(f"[Mapping Match] LLM returned matched_key='{matched_key}', using it directly", flush=True)
                            else:
                                normalized_llm_key = matched_mapping_key.strip().upper().replace("  ", " ").replace("\t", " ")
                                matched_key = None
                                for mapping_key in component_mapping:
                                    normalized_map_key = mapping_key.strip().upper().replace("  ", " ").replace("\t", " ")
                                    if normalized_llm_key == normalized_map_key:
                                        matched_key = mapping_key
                                        break
                                if matched_key:
                                    print(f"[Mapping Match] LLM returned matched_key='{matched_mapping_key}', fuzzy matched to '{matched_key}'", flush=True)
                                else:
                                    print(f"[Mapping Match] LLM returned matched_key='{matched_mapping_key}' but not found in mapping table", flush=True)
                        
                        if component_mapping and not matched_key:
                            all_texts = [id_text, line_name, specification, line1, line2, line3, line4]
                            all_texts = [t.strip().upper() for t in all_texts if t and t.strip()]
                            
                            synonym_map = {
                                '三极': '三相',
                                '四极': '四相',
                                'TPN': '三相',
                                'POLE': '相',
                            }
                            
                            def normalize_text(text):
                                result = text.strip().upper()
                                for old, new in synonym_map.items():
                                    result = result.replace(old.upper(), new.upper())
                                return result
                            
                            for mapping_key in component_mapping:
                                normalized_key = normalize_text(mapping_key)
                                key_words = set(normalized_key.split())
                                
                                score = 0
                                matched_texts = []
                                
                                for text in all_texts:
                                    normalized_text = normalize_text(text)
                                    text_words = set(normalized_text.split())
                                    
                                    common_words = key_words & text_words
                                    if common_words:
                                        score += len(common_words) * 2
                                        matched_texts.append(text)
                                    
                                    if len(normalized_key) >= 3:
                                        if normalized_text in normalized_key:
                                            score += 5
                                        if normalized_key in normalized_text:
                                            score += 5
                                    elif normalized_text == normalized_key:
                                        score += 10
                                    
                                    if id_text and text == id_text.upper():
                                        score += 8
                                    
                                    if specification and text == specification.upper():
                                        score += 6
                                
                                entry = component_mapping[mapping_key]
                                for field in ['line1', 'line2', 'line3', 'line4']:
                                    field_value = entry.get(field, '').upper()
                                    if field_value:
                                        for text in all_texts:
                                            normalized_text = normalize_text(text)
                                            if normalized_text in field_value or field_value in normalized_text:
                                                score += 3
                                
                                if score > best_score and score >= 6:
                                    best_score = score
                                    matched_key = mapping_key

                        if matched_key:
                            mapping_entry = component_mapping[matched_key]
                            map_line1 = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
                            map_line2 = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
                            map_line3 = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
                            map_line4 = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")
                            print(f"[Mapping Match] Found match for '{matched_key}': line1='{map_line1}', line2='{map_line2}', line3='{map_line3}', line4='{map_line4}'", flush=True)
                            
                            import re
                            current_match = re.search(r'(\d+A)', specification)
                            if current_match:
                                actual_current = current_match.group(1)
                                map_line1 = re.sub(r'\d+A', actual_current, map_line1)
                                map_line3 = re.sub(r'\d+A', actual_current, map_line3)
                            
                            line1 = map_line1
                            line2 = map_line2
                            line3 = map_line3
                            line4 = map_line4
                            if not review_reason:
                                review_reason = f"已在元件映射表中找到匹配（文字信息：{matched_key}）"
                        else:
                            print(f"[Mapping Match] No match found for id_text='{id_text}', line_name='{line_name}', specification='{specification}'", flush=True)
                            if not review_reason:
                                review_reason = "未匹配到"

                    if specification and not line1:
                        line1 = specification

                    if not top_left_corner:
                        top_left_corner = id_text

                    has_valid_text = any([specification, id_text, line_name, line1, line2, line3, line4])
                    if not has_valid_text:
                        print(f"[Filter] Skipping component with no valid text: id_text='{id_text}', specification='{specification}'", flush=True)
                        continue

                    component_detections.append({
                        "detection_id": f"{slot_id}_det_{idx:03d}",
                        "bbox_2d": [0.0, 0.0, 0.0, 0.0],
                        "bbox_px": [0, 0, 0, 0],
                        "score": comp.get("confidence", 0.8),
                        "id_text": id_text,
                        "line_name": line_name,
                        "description": comp.get("description", ""),
                        "specification": specification,
                        "line1": line1,
                        "line2": line2,
                        "line3": line3,
                        "line4": line4,
                        "top_left_corner": top_left_corner,
                        "top_right_corner": top_right_corner,
                        "review_reason": review_reason,
                    })
        except Exception as exc:
            print(f"[{provider_name}] Exception for {slot_id}: {exc}", flush=True)
            runtime_notes.append(f"Component extraction failed for {slot_id}: {exc}")
        
        processed_slots += 1

        if roi_id not in roi_results_dict:
            roi_results_dict[roi_id] = {
                "roi_id": roi_id,
                "page_index": task.get("page_index", 0),
                "page_number": task.get("page_number", 1),
                "roi_index": roi_index,
                "roi_png_path": roi_png_path,
                "slot_results": [],
            }
        
        roi_results_dict[roi_id]["slot_results"].append({
            "slot_id": slot_id,
            "slot_index": slot_record["slot_index"],
            "component_count": len(component_detections),
            "detections": component_detections,
        })

    roi_results = list(roi_results_dict.values())
    
    for roi_result in roi_results:
        partial_result = {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": contract_job_meta(job_row),
            "source_manifest_path": str(manifest_path),
            "summary": {
                "roi_count": len(roi_results),
                "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
                "detection_count_total": sum(len(s["detections"]) for r in roi_results for s in r["slot_results"]),
            },
            "roi_results": roi_results,
            "component_backend_error": component_backend_error,
            "notes": runtime_notes,
            "is_complete": False,
        }
        write_json(component_summary_path, partial_result)
        print(f"[MiniMax] Saved partial results for ROI {roi_result['roi_index']}", flush=True)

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


def generate_excel(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict) -> None:
    """Generate Excel from pipeline results using MiniMax M3 component extraction data.
    
    Note: This function now prioritizes reading corrected_component_summary.json if it exists,
    so that user-edited changes are reflected in the exported Excel.
    """
    from ..core.utils import write_simple_xlsx, write_json, read_json

    component_yolo_dir = ctx.artifact_dir(job_row, "component_yolo")
    corrected_path = component_yolo_dir / "corrected_component_summary.json"
    
    if corrected_path.exists():
        print(f"[Excel] Using corrected component summary: {corrected_path}", flush=True)
        try:
            component_summary = read_json(corrected_path)
        except Exception as exc:
            print(f"[Excel] Failed to read corrected component summary: {exc}", flush=True)
    
    """
    Excel field mapping based on user requirements:
    - sequence_number: slot number (id_text)
    - line1: English name line 1
    - line2: English name line 2
    - line3: Chinese name line 1
    - line4: Chinese name line 2
    - top_left_corner: top-left corner slot number
    - top_right_corner: top-right corner line name
    - review_reason: review reason
    """

    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]

    excel_rows = []
    sequence_counter = 1

    for roi_entry in component_summary.get("roi_results", []):
        for slot_result in roi_entry.get("slot_results", []):
            for detection in slot_result.get("detections", []):
                line1 = detection.get("line1", "").strip()
                line2 = detection.get("line2", "").strip()
                line3 = detection.get("line3", "").strip()
                line4 = detection.get("line4", "").strip()
                top_left_corner = detection.get("top_left_corner", "").strip()
                top_right_corner = detection.get("top_right_corner", "").strip()
                review_reason = detection.get("review_reason", "").strip()

                if not top_left_corner:
                    top_left_corner = detection.get("id_text", "").strip()

                excel_rows.append({
                    "sequence_number": sequence_counter,
                    "line1": line1,
                    "line2": line2,
                    "line3": line3,
                    "line4": line4,
                    "top_left_corner": top_left_corner,
                    "top_right_corner": top_right_corner,
                    "review_reason": review_reason,
                })
                sequence_counter += 1

    if not excel_rows:
        for i in range(1, 11):
            label = "ACB" if i % 2 == 1 else "MCCB"
            id_text = f"#{i}{chr(64 + i)}"
            line_name = f"LINE-{chr(64 + i)}"
            
            excel_rows.append({
                "sequence_number": i,
                "line1": f"{id_text} {label}",
                "line2": "",
                "line3": "",
                "line4": "",
                "top_left_corner": id_text,
                "top_right_corner": line_name,
                "review_reason": "",
            })

    review_required_count = 0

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


def _build_slot_summary_from_db(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build slot summary from manually annotated ROIs when YOLO detection was skipped."""
    from ..repositories import list_rois
    from ..models.schemas import contract_artifact_paths, contract_job_meta, artifact_relpath
    
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    job_meta = contract_job_meta(job_row)
    
    roi_entries = manifest_payload.get("rois") or []
    roi_results = []
    total_slots = 0
    recognized_slots = 0
    
    for roi in roi_entries:
        roi_id = str(roi["roi_id"])
        roi_png_path = str(roi["roi_png_path"])
        
        roi_results.append({
            "roi_id": roi_id,
            "page_index": int(roi["page_index"]),
            "page_number": int(roi["page_number"]),
            "roi_index": int(roi["roi_index"]),
            "roi_png_path": roi_png_path,
            "image_name": Path(roi_png_path).name,
            "candidate_count_raw": 1,
            "candidate_count_final": 1,
            "slot_like_count": 1,
            "correct_count": 1,
            "cantake_count": 0,
            "error_count": 0,
            "recognized_count": 1,
            "failed_count": 0,
            "debug_path": "",
            "records": [{
                "slot_index": 1,
                "bbox": {"x0": 0, "y0": 0, "x1": 100, "y1": 100},
                "slot_category": "correct",
                "ocr_status": "not_run",
                "recognized_code": "",
                "confidence": 1.0,
                "status": "detected",
                "failure_reason": "",
                "component_count": 0,
                "classification_reasons": "manual_annotation",
                "slot_crop_path": roi_png_path,
                "label_crop_path": "",
                "source_backend": "manual",
                "source_model": "",
                "source_label": "manual",
            }],
        })
        total_slots += 1
        recognized_slots += 1
    
    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "slot_summary",
        "stage": "slot_yolo",
        "job": job_meta,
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
        "notes": ["Slot summary generated from manual annotations"],
        "roi_results": roi_results,
    }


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
                image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is None:
                    image = cv2.imread(str(image_path))
            except Exception as exc:
                runtime_notes.append(f"Failed to read ROI image via cv2: {exc}")
                image = None

        if image is None:
            try:
                from PIL import Image
                import io
                with open(str(image_path), "rb") as f:
                    image_data = f.read()
                pil_image = Image.open(io.BytesIO(image_data))
                image = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
            except Exception as exc:
                runtime_notes.append(f"Failed to read ROI image via PIL: {exc}")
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
                    "score": score,
                    "bbox_px": bbox_px,
                    "class_index": cls_idx,
                    "label": str(names.get(cls_idx, cls_idx)),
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
    print(f"[YOLO] Loading slot YOLO model...", flush=True)
    raw_path = str(ctx.config["models"].get("slot_yolo_model") or "").strip()
    if not raw_path:
        print(f"[YOLO] Error: models.slot_yolo_model is not configured.", flush=True)
        return None, None, "models.slot_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    print(f"[YOLO] Slot YOLO model path: {model_path}", flush=True)
    if not model_path.exists():
        print(f"[YOLO] Error: Slot YOLO model does not exist: {model_path}", flush=True)
        return None, model_path, f"Slot YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    print(f"[YOLO] Slot YOLO inference device: {resolved_device}", flush=True)
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                print(f"[YOLO] CUDA not available, falling back to CPU", flush=True)
        except Exception:
            resolved_device = "cpu"
            print(f"[YOLO] CUDA check failed, falling back to CPU", flush=True)

    try:
        from ultralytics import YOLO
    except Exception as exc:
        print(f"[YOLO] Error: Failed to import ultralytics: {exc}", flush=True)
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        print(f"[YOLO] Loading YOLO model from: {model_path}", flush=True)
        model = YOLO(str(model_path))
        print(f"[YOLO] Slot YOLO model loaded successfully", flush=True)
        try:
            model.to(resolved_device)
            print(f"[YOLO] Slot YOLO model moved to {resolved_device}", flush=True)
        except Exception as exc:
            print(f"[YOLO] warn: failed to move slot YOLO to {resolved_device}: {exc}", flush=True)
        return model, model_path, None
    except Exception as exc:
        print(f"[YOLO] Error: Failed to load slot YOLO model: {exc}", flush=True)
        return None, model_path, f"Failed to load slot YOLO model: {exc}"


def load_component_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load component YOLO model."""
    print(f"[YOLO] Loading component YOLO model...", flush=True)
    raw_path = str(ctx.config["models"].get("component_yolo_model") or "").strip()
    if not raw_path:
        print(f"[YOLO] Error: models.component_yolo_model is not configured.", flush=True)
        return None, None, "models.component_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    print(f"[YOLO] Component YOLO model path: {model_path}", flush=True)
    if not model_path.exists():
        print(f"[YOLO] Error: Component YOLO model does not exist: {model_path}", flush=True)
        return None, model_path, f"Component YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    print(f"[YOLO] Component YOLO inference device: {resolved_device}", flush=True)
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                print(f"[YOLO] CUDA not available, falling back to CPU", flush=True)
        except Exception:
            resolved_device = "cpu"
            print(f"[YOLO] CUDA check failed, falling back to CPU", flush=True)

    try:
        from ultralytics import YOLO
    except Exception as exc:
        print(f"[YOLO] Error: Failed to import ultralytics: {exc}", flush=True)
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        print(f"[YOLO] Loading YOLO model from: {model_path}", flush=True)
        model = YOLO(str(model_path))
        print(f"[YOLO] Component YOLO model loaded successfully", flush=True)
        try:
            model.to(resolved_device)
            print(f"[YOLO] Component YOLO model moved to {resolved_device}", flush=True)
        except Exception as exc:
            print(f"[YOLO] warn: failed to move component YOLO to {resolved_device}: {exc}", flush=True)
        return model, model_path, None
    except Exception as exc:
        print(f"[YOLO] Error: Failed to load component YOLO model: {exc}", flush=True)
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
