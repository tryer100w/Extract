"""ROI 写操作.

承载:
- ``save_page_rois``：单页 ROI 落库（preview 坐标系 + PDF 坐标系双写）。
- ``save_slot_review``：仓位审核结果保存（corrected_slot_summary.json + slot_review.json +
  slot_detections 表双写 + jobs.status 更新）。
- ``save_annotate_rotation`` / ``get_annotate_rotation``（注：get 实际属 query 域，但本模块
  内 Redis 缓存键定义共享，故保留——可通过 query.get_annotate_rotation 入口调用）。
- ``normalize_slot_review_rois``：审核 ROIs 数据归一化（被 save_slot_review 使用）。
- ``build_corrected_slot_summary``：根据审核结果重建 corrected_slot_summary（含裁剪图）。
- 异步包装（*_async）。

依赖：preview.map_roi_to_pdf / preview.render_preview_for_page；
     app.core.context / app.core.exceptions / app.core.logger；
     app.repositories / app.utils / job_log.Step+add_job_log。
"""
from __future__ import annotations

import asyncio
import datetime as dt
from pathlib import Path
from typing import Any

from app.core.context import AppContext, artifact_relpath
from app.core.exceptions import BadRequestError, DatabaseError, NotFoundError
from app.core.logger import get_logger
from app.repositories import (
    get_job,
    replace_rois_for_page,
    update_job,
)
from app.services.jobs.log import Step, add_job_log
from app.utils import ensure_dir, now_iso, read_json, write_json

from .preview import map_roi_to_pdf, render_preview_for_page

logger = get_logger(__name__)


def save_page_rois(ctx: AppContext, job_id: str, page_index: int, rois: list[dict[str, Any]]) -> int:
    """Save ROIs for a page."""
    from app.utils import sanitize_token
    from app.models.orm import Roi

    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message="任务不存在")

    preview_meta = render_preview_for_page(ctx, job_row, page_index)

    timestamp = dt.datetime.now()
    normalized_rois: list[Roi] = []

    for position, roi in enumerate(rois, start=1):
        label = sanitize_token(str(roi.get("label") or f"roi_{position:03d}"), f"roi_{position:03d}")
        pdf_box = map_roi_to_pdf(roi, preview_meta)
        x0 = max(0, int(round(float(roi["x0"]))))
        y0 = max(0, int(round(float(roi["y0"]))))
        x1 = max(x0 + 1, int(round(float(roi["x1"]))))
        y1 = max(y0 + 1, int(round(float(roi["y1"]))))
        normalized_rois.append(
            Roi(
                job_id=job_row["job_id"],
                page_index=page_index,
                roi_index=position,
                label=label,
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                preview_w=int(preview_meta["preview_width"]),
                preview_h=int(preview_meta["preview_height"]),
                pdf_x0=pdf_box["x0"],
                pdf_y0=pdf_box["y0"],
                pdf_x1=pdf_box["x1"],
                pdf_y1=pdf_box["y1"],
                artifact_path=None,
                created_at=timestamp,
                updated_at=timestamp,
            )
        )

    with ctx.session() as session:
        saved_count = replace_rois_for_page(session, job_row["job_id"], page_index, normalized_rois)

    if saved_count > 0:
        with ctx.session() as session:
            update_job(session, job_id, status="waiting_slot_review")

    return saved_count


# 标注旋转角度 Redis 缓存键前缀与 TTL（任务生命周期内有效，TTL 兜底清理）
_ROTATION_KEY_PREFIX = "roi_rotation:"
_ROTATION_TTL = 30 * 24 * 3600  # 30 天
_DEFAULT_ROTATION = 3


def get_annotate_rotation(ctx: AppContext, job_id: str) -> int:
    """从 Redis 读取标注页旋转角度（0-3，表示 0/90/180/270 度).

    Redis 不可用或未保存过时返回默认值 3（与历史写死行为一致）.
    """
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return _DEFAULT_ROTATION
        raw = redis_client.get(f"{_ROTATION_KEY_PREFIX}{job_id}")
        if raw is None:
            return _DEFAULT_ROTATION
        return int(raw) % 4
    except Exception as exc:
        logger.warning(f"读取标注旋转角度失败，使用默认值 {_DEFAULT_ROTATION}: {exc}")
        return _DEFAULT_ROTATION


def save_annotate_rotation(ctx: AppContext, job_id: str, rotation: int) -> None:
    """将标注页旋转角度写入 Redis（0-3，表示 0/90/180/270 度）.

    Redis 不可用时仅记录日志，不抛出异常（不阻塞主流程）.
    """
    try:
        redis_client = ctx.redis
        if redis_client is None:
            logger.warning("Redis 不可用，标注旋转角度未持久化")
            return
        redis_client.setex(f"{_ROTATION_KEY_PREFIX}{job_id}", _ROTATION_TTL, str(int(rotation) % 4))
    except Exception as exc:
        logger.warning(f"保存标注旋转角度失败: {exc}")


def save_slot_review(ctx: AppContext, job_id: str, rois: list[dict[str, Any]], decision: str) -> Path:
    """Save slot review results.

    1) 写出 corrected_slot_summary.json + slot_review.json(供 Excel 导出 + 前端回放)
    2) 平铺 slot 到 slot_detections 表(version='corrected' 每 slot 一行 + version='decision' 一行)
    3) 更新 jobs.status='waiting_component_review'
    """
    add_job_log(
        ctx, job_id, Step.SLOT_REVIEW_SAVE_START,
        f"slot review save start rois={len(rois or [])} decision={decision}",
        log_level="INFO",
    )
    try:
        with ctx.session() as session:
            job_row = get_job(session, job_id)
        if job_row is None:
            raise NotFoundError(message="任务不存在")

        job_root = ctx.resolve_job_root(job_row)
        # 不再依赖 jobs.slot_summary_path(已删除),按约定路径推导原始 summary
        original_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]

        original_summary = read_json(original_path, {}) or {}
        reviewed_rois = normalize_slot_review_rois(rois)
        corrected_summary = build_corrected_slot_summary(ctx, job_row, original_summary, reviewed_rois, decision)

        corrected_path = ctx.artifact_dir(job_row, "slot_yolo") / "corrected_slot_summary.json"
        write_json(corrected_path, corrected_summary)

        review_payload = {
            "stage": "slot_review",
            "job_id": job_id,
            "employee_id": job_row["employee_id"],
            "decision": decision,
            "roi_count": len(reviewed_rois),
            "slot_count": sum(len(item.get("slots") or []) for item in reviewed_rois),
            "rois": reviewed_rois,
        }
        write_json(ctx.artifact_dir(job_row, "slot_yolo") / "slot_review.json", review_payload)

        # 双写:slot_detections
        from app.repositories import (
            bulk_upsert_slot_detections as repo_bulk_upsert_slot,
            update_job as repo_update_job,
        )

        flat_slots: list[dict] = []
        for roi_entry in reviewed_rois:
            roi_id = str(roi_entry.get("roi_id") or "").strip()
            if not roi_id:
                continue
            page_index = roi_entry.get("page_index")
            page_number = roi_entry.get("page_number")
            for slot_idx, slot in enumerate(roi_entry.get("slots") or [], start=1):
                bbox_px = slot.get("bbox_px") or [0, 0, 0, 0]
                try:
                    bbox_x0 = int(bbox_px[0])
                    bbox_y0 = int(bbox_px[1])
                    bbox_x1 = int(bbox_px[2])
                    bbox_y1 = int(bbox_px[3])
                except (TypeError, ValueError, IndexError):
                    continue
                if bbox_x1 <= bbox_x0 or bbox_y1 <= bbox_y0:
                    continue
                flat_slots.append({
                    "job_id": job_id,
                    "roi_id": roi_id,
                    "slot_index": slot_idx,
                    "version": "corrected",
                    "bbox_x0": bbox_x0,
                    "bbox_y0": bbox_y0,
                    "bbox_x1": bbox_x1,
                    "bbox_y1": bbox_y1,
                    "confidence": slot.get("score"),
                    "source_label": slot.get("source"),
                    "slot_crop_path": "",
                    "decision": None,
                    "page_index": page_index,
                    "page_number": page_number,
                })

        # 决策汇总行:用 roi_id='__decision__' + slot_index=0 标记,仅一行
        if flat_slots:
            flat_slots.append({
                "job_id": job_id,
                "roi_id": "__decision__",
                "slot_index": 0,
                "version": "decision",
                "bbox_x0": 1,
                "bbox_y0": 1,
                "bbox_x1": 2,
                "bbox_y1": 2,
                "confidence": None,
                "source_label": "",
                "slot_crop_path": "",
                "decision": decision if decision in ("approved", "rejected", "modified") else None,
                "page_index": None,
                "page_number": None,
            })

        with ctx.session() as session:
            try:
                if flat_slots:
                    upserted = repo_bulk_upsert_slot(session, flat_slots)
                    logger.info(
                        "save_slot_review 双写 DB: job_id=%s slots=%d",
                        job_id, upserted,
                    )
            except Exception as db_exc:
                logger.error(
                    "save_slot_review 双写 DB 失败(不影响 JSON 落盘): job_id=%s err=%s",
                    job_id, db_exc,
                )
            repo_update_job(session, job_id, status="waiting_component_review")
        add_job_log(
            ctx, job_id, Step.SLOT_REVIEW_SAVE_DONE,
            f"slot review save done rois={len(reviewed_rois)} decision={decision}",
            log_level="INFO",
        )
        return corrected_path
    except (NotFoundError, BadRequestError, DatabaseError) as exc:
        add_job_log(
            ctx, job_id, Step.SLOT_REVIEW_SAVE_FAILED,
            f"slot review save failed: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        raise
    except Exception as exc:
        logger.error(f"Service save_slot_review failed: {exc}", exc_info=True)
        add_job_log(
            ctx, job_id, Step.SLOT_REVIEW_SAVE_FAILED,
            f"slot review save failed: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        raise DatabaseError(message=str(exc))


def normalize_slot_review_rois(payload_rois: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize slot review ROIs."""
    normalized = []
    for roi_entry in payload_rois:
        slots = []
        for slot_index, slot in enumerate(roi_entry.get("slots") or [], start=1):
            bbox = slot.get("bbox_px") or [0, 0, 0, 0]
            if len(bbox) != 4:
                continue
            x0, y0, x1, y1 = [int(round(float(value))) for value in bbox]
            if x1 <= x0 or y1 <= y0:
                continue
            slots.append({
                "slot_index": slot_index,
                "slot_id": str(slot.get("slot_id") or ""),
                "bbox_px": [x0, y0, x1, y1],
                "source": str(slot.get("source") or "manual"),
                "score": float(slot.get("score") or 1.0),
            })
        normalized.append({
            "roi_id": str(roi_entry.get("roi_id") or ""),
            "page_index": int(roi_entry.get("page_index") or 0),
            "page_number": int(roi_entry.get("page_number") or 0),
            "roi_index": int(roi_entry.get("roi_index") or 0),
            "roi_png_path": str(roi_entry.get("roi_png_path") or ""),
            "slots": slots,
        })
    return normalized


def build_corrected_slot_summary(
    ctx: AppContext,
    job_row: Any,
    original_slot_summary: dict[str, Any],
    reviewed_rois: list[dict[str, Any]],
    decision: str,
) -> dict[str, Any]:
    """Build corrected slot summary from review."""
    try:
        import cv2
    except ImportError:
        raise RuntimeError("OpenCV is required for slot review.")

    root = ctx.resolve_job_root(job_row)
    corrected = dict(original_slot_summary)
    roi_results = []
    total_slots = 0
    slot_crop_base = ctx.artifact_dir(job_row, "slot_yolo") / "crops"

    for roi_entry in reviewed_rois:
        roi_id = roi_entry["roi_id"]
        roi_image_path = root / roi_entry["roi_png_path"]
        image = cv2.imread(str(roi_image_path))
        if image is None:
            continue

        crop_dir = slot_crop_base / roi_id
        ensure_dir(crop_dir)
        records = []

        for slot_index, slot in enumerate(roi_entry.get("slots") or [], start=1):
            x0, y0, x1, y1 = slot["bbox_px"]
            crop = image[y0:y1, x0:x1]
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            crop_abs = crop_dir / f"{slot_id}.png"
            if crop.size:
                cv2.imwrite(str(crop_abs), crop)

            records.append({
                "slot_index": slot_index,
                "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                "slot_category": "correct",
                "ocr_status": "not_run",
                "recognized_code": "",
                "confidence": float(slot.get("score") or 1.0),
                "status": "manual_corrected" if decision == "corrected" else "review_confirmed",
                "failure_reason": "",
                "component_count": 0,
                "classification_reasons": f"slot_review:{decision}",
                "slot_crop_path": artifact_relpath(ctx, job_row, crop_abs),
                "label_crop_path": "",
                "source_backend": "slot_review",
                "source_model": "",
                "source_label": str(slot.get("source") or ""),
            })

        total_slots += len(records)
        roi_results.append({
            "roi_id": roi_id,
            "page_index": int(roi_entry.get("page_index") or 0),
            "page_number": int(roi_entry.get("page_number") or 0),
            "roi_index": int(roi_entry.get("roi_index") or 0),
            "roi_png_path": str(roi_entry.get("roi_png_path") or ""),
            "image_name": Path(str(roi_entry.get("roi_png_path") or "")).name,
            "candidate_count_raw": len(records),
            "candidate_count_final": len(records),
            "slot_like_count": len(records),
            "correct_count": len(records),
            "cantake_count": 0,
            "error_count": 0,
            "recognized_count": len(records),
            "failed_count": 0,
            "debug_path": "",
            "records": records,
        })

    corrected["roi_results"] = roi_results
    corrected.setdefault("summary", {})
    corrected["summary"].update({
        "roi_count": len(roi_results),
        "slot_count_total": total_slots,
        "recognized_count": total_slots,
        "review_count": 0,
        "failed_count": 0,
    })
    corrected["review"] = {
        "decision": decision,
        "employee_id": job_row["employee_id"],
        "updated_at": now_iso(),
    }
    return corrected


# ---------------------------------------------------------------------------
# 异步包装层（HTTP 路由使用，后台调用方保持同步调用不变）
# ---------------------------------------------------------------------------

async def save_page_rois_async(
    ctx: AppContext, job_id: str, page_index: int, rois: list[dict[str, Any]]
) -> int:
    return await asyncio.to_thread(save_page_rois, ctx, job_id, page_index, rois)


async def save_annotate_rotation_async(
    ctx: AppContext, job_id: str, rotation: int
) -> None:
    return await asyncio.to_thread(save_annotate_rotation, ctx, job_id, rotation)


async def save_slot_review_async(
    ctx: AppContext, job_id: str, rois: list[dict[str, Any]], decision: str
) -> Path:
    return await asyncio.to_thread(save_slot_review, ctx, job_id, rois, decision)