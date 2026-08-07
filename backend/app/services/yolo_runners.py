"""YOLO 模型加载与推理模块。

承载从 pipeline_service 中拆出的 YOLO 相关职责：
- 推理设备解析：_resolve_inference_device
- YOLO 模型加载：load_slot_yolo_model / load_component_yolo_model
- 仓位检测：run_real_slot_pipeline / build_real_slot_summary（含结果后处理、去重、阅读顺序排序）
- 后处理工具：sort_detections_reading_order

依赖方向：本模块 → component_match / core / models / modules（单向，不反向依赖 pipeline_service）。
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from app.utils import resolve_config_path
from app.core.context import (
    AppContext,
    contract_artifact_paths,
    contract_job_meta,
    artifact_relpath,
)
from app.core.logger import get_logger
from app.utils import ensure_dir, read_json
from app.models.database import PIPELINE_SCHEMA_VERSION

logger = get_logger(__name__)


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
            
            # 去重处理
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
    logger.info(f"YOLO Loading slot YOLO model...")
    raw_path = str(ctx.config["models"].get("slot_yolo_model") or "").strip()
    if not raw_path:
        logger.error(f"YOLO Error: models.slot_yolo_model is not configured.")
        return None, None, "models.slot_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    logger.info(f"YOLO Slot YOLO model path: {model_path}")
    if not model_path.exists():
        logger.error(f"YOLO Error: Slot YOLO model does not exist: {model_path}")
        return None, model_path, f"Slot YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    logger.info(f"YOLO Slot YOLO inference device: {resolved_device}")
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                logger.info(f"YOLO CUDA not available, falling back to CPU")
        except Exception:
            resolved_device = "cpu"
            logger.info(f"YOLO CUDA check failed, falling back to CPU")

    try:
        from ultralytics import YOLO
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to import ultralytics: {exc}")
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        logger.info(f"YOLO Loading YOLO model from: {model_path}")
        model = YOLO(str(model_path))
        logger.info(f"YOLO Slot YOLO model loaded successfully")
        try:
            model.to(resolved_device)
            logger.info(f"YOLO Slot YOLO model moved to {resolved_device}")
        except Exception as exc:
            logger.warning(f"YOLO warn: failed to move slot YOLO to {resolved_device}: {exc}")
        return model, model_path, None
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to load slot YOLO model: {exc}")
        return None, model_path, f"Failed to load slot YOLO model: {exc}"


def load_component_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load component YOLO model."""
    logger.info(f"YOLO Loading component YOLO model...")
    raw_path = str(ctx.config["models"].get("component_yolo_model") or "").strip()
    if not raw_path:
        logger.error(f"YOLO Error: models.component_yolo_model is not configured.")
        return None, None, "models.component_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    logger.info(f"YOLO Component YOLO model path: {model_path}")
    if not model_path.exists():
        logger.error(f"YOLO Error: Component YOLO model does not exist: {model_path}")
        return None, model_path, f"Component YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    logger.info(f"YOLO Component YOLO inference device: {resolved_device}")
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                logger.info(f"YOLO CUDA not available, falling back to CPU")
        except Exception:
            resolved_device = "cpu"
            logger.info(f"YOLO CUDA check failed, falling back to CPU")

    try:
        from ultralytics import YOLO
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to import ultralytics: {exc}")
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        logger.info(f"YOLO Loading YOLO model from: {model_path}")
        model = YOLO(str(model_path))
        logger.info(f"YOLO Component YOLO model loaded successfully")
        try:
            model.to(resolved_device)
            logger.info(f"YOLO Component YOLO model moved to {resolved_device}")
        except Exception as exc:
            logger.warning(f"YOLO warn: failed to move component YOLO to {resolved_device}: {exc}")
        return model, model_path, None
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to load component YOLO model: {exc}")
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


