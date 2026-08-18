"""ROI 读操作 + 历史结果查询.

承载:
- ``get_page_rois``：单页 ROI 列表。
- ``get_job_result``：任务完整结果（job + roi_rows + pages + review_summary + poll_interval_ms）。
- ``build_page_groups``：按 page_index 分组构建前端页面元数据（被 get_job_result 调用）。
- ``get_slot_review_payload``：仓位审核数据源（DB 优先 + JSON 兜底）。
- ``get_annotate_rotation``：Redis 缓存的标注旋转角度（实际定义在 save.py，
  这里 re-export 以便 query 调用方统一入口）。
- 异步包装（*_async）。

依赖：app.core.context / app.core.exceptions / app.core.logger；
     app.repositories / app.utils；
     component.io.read_slot_detections（延迟 import 避免循环）。
     save.get_annotate_rotation（共享 Redis 缓存键）。
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.context import AppContext
from app.core.exceptions import NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job, list_rois
from app.utils import read_json

from .preview import render_preview_for_page
# 共享 save 中的 get_annotate_rotation（_ROTATION_KEY_PREFIX 与 _DEFAULT_ROTATION
# 内部状态在 save 模块顶层，循环依赖通过延迟引用避免）。
from .save import get_annotate_rotation

logger = get_logger(__name__)


def get_page_rois(ctx: AppContext, job_id: str, page_index: int) -> list[dict[str, Any]]:
    """Get ROIs for a specific page."""
    with ctx.session() as session:
        rois = list_rois(session, job_id, page_index)
    return [
        {
            "roi_index": int(row["roi_index"]),
            "label": row["label"],
            "x0": int(row["x0"]),
            "y0": int(row["y0"]),
            "x1": int(row["x1"]),
            "y1": int(row["y1"]),
        }
        for row in rois
    ]


def get_job_result(ctx: AppContext, job_id: str) -> dict[str, Any]:
    """Get job result with all artifacts."""
    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message="任务不存在")

    with ctx.session() as session:
        roi_rows = list_rois(session, job_id)
    pages = build_page_groups(ctx, job_row)

    pipeline_result_path = ctx.artifact_dir(job_row, "excel") / ctx.config["pipeline"]["pipeline_result_filename"]
    pipeline_payload = read_json(pipeline_result_path, {}) if pipeline_result_path.exists() else {}
    review_messages = ((pipeline_payload.get("export") or {}).get("manual_review_messages") or []) if isinstance(pipeline_payload, dict) else []

    return {
        "job": dict(job_row),
        "roi_rows": [dict(row) for row in roi_rows],
        "pages": pages,
        "review_summary": {
            "required": bool(review_messages),
            "count": len(review_messages),
            "messages": review_messages[:20],
        },
        "poll_interval_ms": ctx.poll_interval_ms,
    }


def build_page_groups(ctx: AppContext, job_row: Any) -> list[dict[str, Any]]:
    """Build page groups with ROIs."""
    with ctx.session() as session:
        roi_rows = list_rois(session, job_row["job_id"])
    grouped: dict[int, dict[str, Any]] = {}

    for row in roi_rows:
        page_index = int(row["page_index"])
        if page_index not in grouped:
            meta = render_preview_for_page(ctx, job_row, page_index)
            grouped[page_index] = {
                "page_index": page_index,
                "page_number": page_index + 1,
                "preview_url": f"/api/jobs/{job_row['job_id']}/artifacts/preview/{meta['image_name']}",
                "preview_width": int(meta["preview_width"]),
                "preview_height": int(meta["preview_height"]),
                "rois": [],
            }
        grouped[page_index]["rois"].append({
            "roi_index": int(row["roi_index"]),
            "label": row["label"],
            "x0": int(row["x0"]),
            "y0": int(row["y0"]),
            "x1": int(row["x1"]),
            "y1": int(row["y1"]),
        })

    return [grouped[key] for key in sorted(grouped)]


def get_slot_review_payload(ctx: AppContext, job_id: str) -> dict[str, Any]:
    """Get slot review payload.

    数据源优先级:
      1. slot_detections DB 表 version='corrected'(用户审核后)
      2. <job_dir>/slot_yolo/corrected_slot_summary.json
      3. slot_detections DB 表 version='raw'(YOLO 原始)
      4. <job_dir>/slot_yolo/slot_summary.json
    """
    # 延迟 import 避免 roi ↔ component 循环依赖
    from app.services.component.io import read_slot_detections

    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message="任务不存在")

    slot_summary: dict = {}
    used_db = False
    try:
        db_payload = read_slot_detections(ctx, job_id, version="corrected")
        if db_payload and db_payload.get("roi_results"):
            slot_summary = db_payload
            used_db = True
    except Exception as db_exc:
        logger.warning(
            f"get_slot_review_payload DB corrected path failed, fallback JSON: {db_exc}"
        )

    if not used_db:
        corrected_slot_path = ctx.artifact_dir(job_row, "slot_yolo") / "corrected_slot_summary.json"
        if corrected_slot_path.exists():
            slot_summary = read_json(corrected_slot_path, {}) or {}
        else:
            try:
                db_payload = read_slot_detections(ctx, job_id, version="raw")
                if db_payload and db_payload.get("roi_results"):
                    slot_summary = db_payload
                    used_db = True
            except Exception as db_exc:
                logger.warning(
                    f"get_slot_review_payload DB raw path failed, fallback JSON: {db_exc}"
                )
            if not used_db:
                slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]
                slot_summary = read_json(slot_summary_path, {}) or {}

    roi_payloads = []
    for roi_entry in slot_summary.get("roi_results") or []:
        roi_png_path = str(roi_entry.get("roi_png_path") or "")
        slots = [
            {
                "slot_index": int(record.get("slot_index") or 0),
                "slot_id": f"{roi_entry.get('roi_id')}_slot_{int(record.get('slot_index') or 0):03d}",
                "bbox_px": [
                    int((record.get("bbox") or {}).get("x0") or 0),
                    int((record.get("bbox") or {}).get("y0") or 0),
                    int((record.get("bbox") or {}).get("x1") or 0),
                    int((record.get("bbox") or {}).get("y1") or 0),
                ],
                "score": float(record.get("confidence") or 0.0),
                "source": str(record.get("source_label") or ""),
                "slot_crop_path": str(record.get("slot_crop_path") or ""),
            }
            for record in roi_entry.get("records") or []
        ]
        roi_payloads.append({
            "roi_id": str(roi_entry.get("roi_id") or ""),
            "page_index": int(roi_entry.get("page_index") or 0),
            "page_number": int(roi_entry.get("page_number") or 0),
            "roi_index": int(roi_entry.get("roi_index") or 0),
            "roi_png_path": roi_png_path,
            "image_url": f"/api/jobs/{job_id}/artifacts/{roi_png_path}",
            "slots": slots,
        })

    return {
        "job": dict(job_row),
        "rois": roi_payloads,
        "decision": slot_summary.get("decision"),
    }


# ---------------------------------------------------------------------------
# 异步包装层
# ---------------------------------------------------------------------------

async def get_page_rois_async(
    ctx: AppContext, job_id: str, page_index: int
) -> list[dict[str, Any]]:
    return await asyncio.to_thread(get_page_rois, ctx, job_id, page_index)


async def get_annotate_rotation_async(ctx: AppContext, job_id: str) -> int:
    return await asyncio.to_thread(get_annotate_rotation, ctx, job_id)


async def get_job_result_async(ctx: AppContext, job_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(get_job_result, ctx, job_id)


async def get_slot_review_payload_async(
    ctx: AppContext, job_id: str
) -> dict[str, Any]:
    return await asyncio.to_thread(get_slot_review_payload, ctx, job_id)