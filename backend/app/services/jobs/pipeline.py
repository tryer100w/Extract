"""Pipeline service - business logic for pipeline processing.

本模块保留核心编排职责：process_job_pipeline 状态机编排、run_real_pipeline 编排、
手工标注仓位摘要构建（_build_slot_summary_from_db）。
YOLO 模型加载与推理已迁至 yolo_runners，元件识别编排（run_real_component_pipeline）已迁至 slot_detection，
Excel 生成已迁至 excel_export，公共文本处理与任务产物读取辅助已迁至 component_match；本模块对已迁移的公共函数做 re-export，
保持 `from app.services.pipeline_service import xxx` 式引用的兼容。
"""
from __future__ import annotations

import json
import traceback
from pathlib import Path
from typing import Any

from app.core.context import (
    AppContext,
    contract_job_meta,
)
from app.core.logger import get_logger
from app.models.database import PIPELINE_SCHEMA_VERSION
from app.repositories import get_job, update_job
from app.services.component.api_factory import _get_component_api_service
from app.services.component.text import (
    correct_slot_code,
    normalize_component_text,
    simplify_specification,
)
from app.services.jobs.excel_export import generate_demo_excel, generate_excel
from app.services.jobs.log import Step, add_job_log
from app.services.detection import run_real_component_pipeline
from app.services.yolo_runners import (
    run_real_slot_pipeline,
    sort_detections_reading_order,
)
from app.utils import read_json, write_json

logger = get_logger(__name__)


def process_job_pipeline(ctx: AppContext, job_id: str) -> None:
    """调度 job 的处理流水线（Background task 入口）。

    状态机分支（依据 jobs.status 决定从哪一步续跑）：
      uploaded / annotating / new
        → processing_slot_yolo（YOLO 仓位检测）→ waiting_slot_review
      waiting_slot_review
        → processing_component_yolo（豆包元件识别）→ waiting_component_review
      waiting_component_review
        → processing_excel → completed

    续跑语义：若 status 已是 waiting_*/completed，不再标记为 processing_*，
    直接跳到下一阶段。失败统一标记为 failed（jobs.error_message 记录异常）。

    关键不变量：
      - in_flight 前缀 (processing_* / uploaded / annotating / queued) 拒绝重入：
        避免 Background 任务与 HTTP 重试同时跑导致状态混乱。
    """
    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        return

    current_status = job_row.get("status", "")

    # 如果之前的任务仍在进行中，则拒绝重新进入
    in_flight_prefixes = ("processing_", "uploaded", "annotating", "queued")
    if current_status.startswith(in_flight_prefixes):
        logger.info(f"pipeline {job_id} already in-flight (status={current_status}); skipping")
        add_job_log(
            ctx, job_id, Step.PIPELINE_SKIPPED_INFLIGHT,
            f"pipeline skipped: status={current_status} already in-flight",
            log_level="INFO",
        )
        return

    add_job_log(
        ctx, job_id, Step.PIPELINE_START,
        f"pipeline start: status={current_status or 'unknown'}",
        log_level="INFO",
    )

    try:
        # 仅在新状态开始时标记为 processing_export
        if current_status not in ("waiting_slot_review", "waiting_component_review", "completed"):
            with ctx.session() as session:
                update_job(session, job_id, status="processing_export", error_message=None)

        from app.services.roi import export_rois_and_manifest
        manifest_path = export_rois_and_manifest(ctx, job_row)
        with ctx.session() as session:
            job_row = get_job(session, job_id)
        if job_row is None:
            return
        run_real_pipeline(ctx, job_row, manifest_path)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.error(tb)
        add_job_log(
            ctx, job_id, Step.PIPELINE_FAILED,
            f"pipeline failed: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        with ctx.session() as session:
            update_job(session, job_id, status="failed")


def _sync_slot_summary_to_db(ctx: AppContext, job_id: str, slot_summary: dict, version: str = "raw") -> int:
    """把 slot_summary 的 roi_results[].records[] 平铺入 cabinet_extra.slot_detections.

    Returns:
        受影响行数(INSERT + UPDATE 累计).
    注:
        - DB 写入失败不影响主流程,仅记录告警.
        - bbox 非法或 confidence 非法会被 repository 内部兜底(归一/丢弃).
    """
    from app.repositories import bulk_upsert_slot_detections

    flat_slots: list[dict] = []
    for roi_entry in slot_summary.get("roi_results") or []:
        roi_id = str(roi_entry.get("roi_id") or "").strip()
        if not roi_id:
            continue
        page_index = roi_entry.get("page_index")
        page_number = roi_entry.get("page_number")
        for record in roi_entry.get("records") or []:
            bbox = record.get("bbox") or {}
            try:
                bbox_x0 = int(bbox.get("x0") or 0)
                bbox_y0 = int(bbox.get("y0") or 0)
                bbox_x1 = int(bbox.get("x1") or 0)
                bbox_y1 = int(bbox.get("y1") or 0)
            except (TypeError, ValueError):
                continue
            if bbox_x1 <= bbox_x0 or bbox_y1 <= bbox_y0:
                continue
            try:
                slot_index = int(record.get("slot_index") or 0)
            except (TypeError, ValueError):
                continue
            flat_slots.append({
                "job_id": job_id,
                "roi_id": roi_id,
                "slot_index": slot_index,
                "version": version,
                "bbox_x0": bbox_x0,
                "bbox_y0": bbox_y0,
                "bbox_x1": bbox_x1,
                "bbox_y1": bbox_y1,
                "confidence": record.get("confidence"),
                "source_label": record.get("source_label") or record.get("source") or "",
                "slot_crop_path": record.get("slot_crop_path") or "",
                "decision": None,
                "page_index": page_index,
                "page_number": page_number,
            })

    if not flat_slots:
        return 0
    try:
        with ctx.session() as session:
            affected = bulk_upsert_slot_detections(session, flat_slots)
        logger.info(
            "pipeline_service 同步入库 slot_detections: job_id=%s version=%s rows=%d",
            job_id, version, affected,
        )
        return affected
    except Exception as db_exc:
        logger.error(
            "pipeline_service 同步入库失败(不影响 JSON 落盘): job_id=%s err=%s",
            job_id, db_exc,
        )
        return 0


def run_real_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Run real pipeline with actual models."""
    current_status = job_row.get("status", "")
    job_id = job_row["job_id"]
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]

    if current_status not in ("waiting_component_review", "completed"):
        with ctx.session() as session:
            update_job(session, job_id, status="processing_slot_yolo", error_message=None)
        add_job_log(ctx, job_id, Step.PIPELINE_SLOT_YOLO_START, "slot_yolo start", log_level="INFO")
        try:
            slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
            _sync_slot_summary_to_db(ctx, job_id, slot_summary, version="raw")
        except Exception as exc:
            add_job_log(
                ctx, job_id, Step.PIPELINE_SLOT_YOLO_FAILED,
                f"slot_yolo failed: {type(exc).__name__}: {exc}",
                log_level="ERROR",
            )
            raise

        slot_backend_error = slot_summary.get("slot_backend_error") or (slot_summary.get("notes") and any("model" in note.lower() or "backend" in note.lower() for note in slot_summary["notes"]))

        if slot_backend_error:
            logger.warning("Slot detection skipped: YOLO model not available. Using demo data for Excel export.")
            add_job_log(
                ctx, job_id, Step.PIPELINE_SLOT_YOLO_DONE,
                "slot_yolo done (backend unavailable, demo path)",
                log_level="WARNING",
            )
            generate_demo_excel(ctx, job_row, manifest_path)
            with ctx.session() as session:
                update_job(
                    session,
                    job_id,
                    status="pending_slot_detection",
                    manifest_path=str(manifest_path),
                )
            return

        add_job_log(
            ctx, job_id, Step.PIPELINE_SLOT_YOLO_DONE,
            f"slot_yolo done: rois={len(slot_summary.get('roi_results', []))}",
            log_level="INFO",
        )
        with ctx.session() as session:
            update_job(
                session,
                job_id,
                status="waiting_slot_review",
                manifest_path=str(manifest_path),
                error_message=None,
            )
        add_job_log(ctx, job_id, Step.PIPELINE_WAITING_SLOT_REVIEW, "waiting for slot review", log_level="INFO")
        return

    import json
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]

    if current_status == "waiting_component_review":
        if not slot_summary_path.exists():
            slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
            _sync_slot_summary_to_db(ctx, job_id, slot_summary, version="raw")

        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

        with ctx.session() as session:
            update_job(
                session,
                job_id,
                status="processing_component_yolo",
                manifest_path=str(manifest_path),
                error_message=None,
            )
        add_job_log(ctx, job_id, Step.PIPELINE_COMPONENT_YOLO_START, "component_yolo start", log_level="INFO")
    else:
        if not slot_summary_path.exists():
            slot_summary = _build_slot_summary_from_db(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)

        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    component_summary = run_real_component_pipeline(ctx, job_row, manifest_path, slot_summary)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    write_json(component_summary_path, component_summary)
    add_job_log(
        ctx, job_id, Step.PIPELINE_COMPONENT_YOLO_DONE,
        f"component_yolo done: rois={len(component_summary.get('roi_results', []))}",
        log_level="INFO",
    )

    with ctx.session() as session:
        update_job(
            session,
            job_id,
            status="processing_excel",
            error_message=None,
        )
    add_job_log(ctx, job_id, Step.PIPELINE_EXCEL_START, "excel export start", log_level="INFO")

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

    with ctx.session() as session:
        update_job(
            session,
            job_id,
            status="completed",
            excel_path=str(excel_path),
            error_message=None,
        )
    add_job_log(
        ctx, job_id, Step.PIPELINE_COMPLETED,
        f"pipeline completed: excel={Path(excel_path).name}",
        log_level="INFO",
    )


def _build_slot_summary_from_db(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build slot summary from manually annotated ROIs when YOLO detection was skipped."""
    from app.core.context import (
        artifact_relpath,
        contract_artifact_paths,
        contract_job_meta,
    )
    from app.repositories import list_rois
    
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
