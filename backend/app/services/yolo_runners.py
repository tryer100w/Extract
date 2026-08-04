"""YOLO 模型加载与推理模块。

承载从 pipeline_service 中拆出的 YOLO 相关职责：
- 推理设备解析：_resolve_inference_device
- YOLO 模型加载：load_slot_yolo_model / load_component_yolo_model
- 仓位检测：run_real_slot_pipeline / build_real_slot_summary（含结果后处理、去重、阅读顺序排序）
- 元件检测：run_real_component_pipeline（当前基于 Doubao API 实现，仍属于 component_yolo 阶段）
- 后处理工具：sort_detections_reading_order

依赖方向：本模块 → component_match / core / models / modules（单向，不反向依赖 pipeline_service）。
"""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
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
from app.utils import ensure_dir, read_json, write_json
from app.models.database import PIPELINE_SCHEMA_VERSION
from app.services.component_match import (
    _get_component_api_service,
    _correct_slot_code,
    _simplify_specification,
)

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


def run_real_component_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict) -> dict[str, Any]:
    """Run component detection pipeline using Doubao Seed 1.6 Vision (default) or MiniMax M3."""
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)

    roi_results = []
    runtime_notes = []
    component_backend_error = None

    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    
    api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
    logger.info(f"[{api_provider.upper()}] Starting component detection pipeline for job: {job_row['job_id']}")

    component_mapping = {}
    try:
        from app.services.component_mapping_service import load_component_mapping
        component_mapping = load_component_mapping(ctx)
        logger.info(f"Mapping Loaded {len(component_mapping)} component mapping entries")
        runtime_notes.append(f"Loaded {len(component_mapping)} component mapping entries")
        if component_mapping:
            first_entry = list(component_mapping.keys())[0]
            logger.info(f"Mapping First mapping entry: {first_entry}")
    except Exception as exc:
        logger.error(f"Mapping Failed to load component mapping: {exc}")
        runtime_notes.append(f"Failed to load component mapping: {exc}")

    try:
        logger.info(f"[{api_provider.upper()}] Creating API service...")
        api_service = _get_component_api_service(ctx.config, api_provider)
        logger.info(f"[{api_provider.upper()}] API service created successfully")
        runtime_notes.append(f"Using {api_provider} for component extraction")
    except Exception as exc:
        component_backend_error = f"{api_provider} service initialization failed: {exc}"
        logger.error(f"[{api_provider.upper()}] Error: {component_backend_error}")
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
    
    provider_name = "Doubao"
    
    results = {}
    
    if api_provider == "doubao":
        total = len(slot_tasks)
        # 单次 API 调用最多识别的图片数，默认4（图片不够时按实际数量）
        max_images_per_request = int(ctx.config.get("pipeline", {}).get("component_batch_size", 4))
        # 并行调用 API 的线程数
        parallel_workers = 4

        # 将仓位按每 max_images_per_request 个一组切分，每组对应一次多图 API 调用
        groups = [
            slot_tasks[i:i + max_images_per_request]
            for i in range(0, total, max_images_per_request)
        ]

        logger.info(
            f"Doubao 开始批量检测: 共 {total} 个仓位，"
            f"单次调用最多 {max_images_per_request} 张图，共 {len(groups)} 组，并行线程数 {parallel_workers}"
        )

        def process_group(group_tasks: list) -> dict:
            """处理一组仓位：单次 API 调用识别该组所有图片."""
            image_paths = [task["crop_abs_path"] for task in group_tasks]
            slot_ids = [task["slot_id"] for task in group_tasks]
            try:
                return api_service.extract_components_multi_slot(
                    image_paths,
                    slot_ids,
                    component_mapping=component_mapping,
                    max_images_per_request=max_images_per_request,
                )
            except Exception as exc:
                logger.error(f"Doubao 多图组检测异常: {exc}")
                return {sid: {"slot_id": sid, "error": str(exc), "components": []} for sid in slot_ids}

        # 使用线程池并行处理各组（并行数=parallel_workers）
        with ThreadPoolExecutor(max_workers=parallel_workers) as executor:
            future_to_group = {
                executor.submit(process_group, group): group for group in groups
            }
            for future in as_completed(future_to_group):
                try:
                    group_results = future.result()
                    # 填充映射详情（line1-line4）
                    filled = api_service.fill_mapping_details(group_results, component_mapping)
                    results.update(filled)
                except Exception as exc:
                    logger.error(f"Doubao 并行组处理异常: {exc}")
                    for task in future_to_group[future]:
                        slot_id = task["slot_id"]
                        results.setdefault(
                            slot_id, {"slot_id": slot_id, "error": str(exc), "components": []}
                        )

        logger.info(f"Doubao 批量检测完成: 共 {total} 个仓位")
    else:
        image_paths = [task["crop_abs_path"] for task in slot_tasks]
        slot_ids = [task["slot_id"] for task in slot_tasks]
        logger.info(f"[{provider_name}] Starting parallel processing of {len(slot_tasks)} slots with {4} workers...")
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
            logger.info(f"[{provider_name}] Processing slot {processed_slots + 1}/{total_slots}: {slot_id}")
            
            if slot_id not in results:
                logger.warning(f"[{provider_name}] No result for {slot_id}")
                processed_slots += 1
                continue
                
            result = results[slot_id]

            # 读取 slot 级注解（如'白底红字'等人工标注信息）。无值时强制默认'白底黑字'，确保下游每条 review_reason 都有颜色标记
            slot_annotation = str(result.get("slot_annotation", "") or "").strip()
            if not slot_annotation:
                slot_annotation = '白底黑字'

            if "error" in result:
                logger.error(f"[{provider_name}] Error for {slot_id}: {result['error']}")
                runtime_notes.append(f"{provider_name} failed for {slot_id}: {result['error']}")
            else:
                # 重试循环：仓号不符合 '#数字+字母' 格式时重新检测（仅 doubao，最大 3 次）
                MAX_SLOT_RETRY = 3 if provider_name == "doubao" else 0
                for retry_attempt in range(MAX_SLOT_RETRY + 1):
                    if retry_attempt > 0:
                        if provider_name == "doubao":
                            logger.info(f"[{provider_name}] 仓号无效，重试 {slot_id} (第 {retry_attempt}/{MAX_SLOT_RETRY} 次)")
                            single_result = api_service.extract_components_from_image(
                                crop_abs_path, component_mapping=component_mapping, use_keys_only=True,
                                extra_hint="请注意：该仓位右下角的'#+数字+字母'（如#3B、#12A）为该仓位的仓号，必须正确识别并填写到每个元件的 top_left_corner。",
                            )
                            single_wrapped = {slot_id: {"slot_id": slot_id, **single_result}}
                            filled_single = api_service.fill_mapping_details(single_wrapped, component_mapping)
                            result = filled_single.get(slot_id, single_result)
                        else:
                            break

                    components = result.get("components", [])
                    if retry_attempt == 0:
                        logger.info(f"[{provider_name}] Success for {slot_id}: detected {len(components)} components")

                    slot_detections = []
                    slot_code_invalid = False

                    for idx, comp in enumerate(components):
                        id_text = comp.get("id_text", "").strip()
                        line_name = comp.get("line_name", "").strip()
                        specification = comp.get("specification", "").strip()
                        line1 = comp.get("line1", "").strip()
                        line2 = comp.get("line2", "").strip()
                        line3 = comp.get("line3", "").strip()
                        line4 = comp.get("line4", "").strip()
                        top_left_corner = comp.get("top_left_corner", "").strip()
                        # 线路名字段暂时不使用，强制清空
                        top_right_corner = ""
                        review_reason = comp.get("review_reason", "").strip()

                        # 仓号校正：修正数字与字母混淆（如 #3O->#30、#7I->#71、#1B->IB）
                        id_text = _correct_slot_code(id_text)
                        top_left_corner = _correct_slot_code(top_left_corner)

                        # 规格型号精简：用精简结果覆盖原 specification（用于后续匹配、line1 填充与输出）
                        simplified_spec = _simplify_specification(specification)
                        if simplified_spec:
                            specification = simplified_spec

                        # 线路名字段暂时不使用，已在上方强制清空

                        # 回退逻辑（与单仓位 _process_detected_components 保持一致）：
                        # fill_mapping_details 已完成映射匹配与 line1-4 填充，此处仅做字段清理与回退
                        if specification and not line1:
                            line1 = specification

                        # top_left_corner 校验回退：为空或不符合 '#数字+字母' 格式时回退为 id_text
                        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
                            top_left_corner = id_text

                        # 仓号回退后仍无效 → 标记该槽位需重试
                        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
                            slot_code_invalid = True

                        # 白底颜色标记：slot 级注解（默认'白底黑字'）总是追加到 review_reason 末尾（避免重复）
                        if slot_annotation and not review_reason.endswith(('白底红字', '白底橘字', '白底黑字')):
                            review_reason = (review_reason + '；' + slot_annotation) if review_reason else slot_annotation

                        if not specification and not id_text and not line1:
                            logger.info(f"Filter Skipping completely empty component")
                            continue

                        slot_detections.append({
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

                    if not slot_code_invalid:
                        break

                if slot_code_invalid and provider_name == "doubao":
                    logger.warning(f"[{provider_name}] {slot_id} 重试 {MAX_SLOT_RETRY} 次后仓号仍无效，使用最终结果")

                component_detections = slot_detections
        except Exception as exc:
            logger.error(f"[{provider_name}] Exception for {slot_id}: {exc}")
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
            "slot_annotation": slot_annotation,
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
        logger.info(f"[{provider_name}] Saved partial results for ROI {roi_result['roi_index']}")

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
