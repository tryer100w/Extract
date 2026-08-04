"""ROI service - business logic for ROI management."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.exceptions import NotFoundError
from app.utils import ensure_dir, read_json, write_json, resolve_db_path
from ..core.context import AppContext, artifact_relpath
from ..repositories import get_job, list_rois, update_job


def render_preview_for_page(ctx: AppContext, job_row: Any, page_index: int) -> dict[str, Any]:
    """Render preview image for a page."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    preview_dir = ctx.artifact_dir(job_row, "preview")
    ensure_dir(preview_dir)
    image_path = preview_dir / f"page_{page_index + 1:03d}.png"
    meta_path = preview_dir / f"page_{page_index + 1:03d}.json"

    if image_path.exists() and meta_path.exists():
        return read_json(meta_path)

    source_pdf_path = resolve_db_path(ctx.storage_root, job_row["source_pdf_path"])
    with fitz.open(str(source_pdf_path)) as doc:
        page = doc[page_index]
        pix = page.get_pixmap(dpi=job_row["preview_dpi"], alpha=False)
        image_path.write_bytes(pix.tobytes("png"))
        payload = {
            "page_index": page_index,
            "image_path": str(image_path),
            "image_name": image_path.name,
            "preview_width": pix.width,
            "preview_height": pix.height,
            "page_width": float(page.rect.width),
            "page_height": float(page.rect.height),
            "backend": "fitz",
        }
        write_json(meta_path, payload)
    return payload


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


def map_roi_to_pdf(roi: dict[str, Any], preview_meta: dict[str, Any]) -> dict[str, float]:
    """Map ROI coordinates from preview to PDF space."""
    preview_width = max(1, int(preview_meta["preview_width"]))
    preview_height = max(1, int(preview_meta["preview_height"]))
    page_width = float(preview_meta["page_width"])
    page_height = float(preview_meta["page_height"])

    x0 = max(0, min(preview_width, int(round(float(roi["x0"])))))
    y0 = max(0, min(preview_height, int(round(float(roi["y0"])))))
    x1 = max(0, min(preview_width, int(round(float(roi["x1"])))))
    y1 = max(0, min(preview_height, int(round(float(roi["y1"])))))

    if x1 <= x0:
        x1 = min(preview_width, x0 + 1)
    if y1 <= y0:
        y1 = min(preview_height, y0 + 1)

    return {
        "x0": x0 / preview_width * page_width,
        "y0": y0 / preview_height * page_height,
        "x1": x1 / preview_width * page_width,
        "y1": y1 / preview_height * page_height,
    }


def save_page_rois(ctx: AppContext, job_id: str, page_index: int, rois: list[dict[str, Any]]) -> int:
    """Save ROIs for a page."""
    import datetime as dt

    from app.utils import sanitize_token
    from ..models.orm import Roi
    from ..repositories import replace_rois_for_page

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


def export_rois_and_manifest(ctx: AppContext, job_row: dict[str, Any]) -> Path:
    """Export ROI images and manifest."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    from ..models.database import PIPELINE_SCHEMA_VERSION
    from ..core.context import contract_artifact_paths, contract_job_meta
    from ..repositories import update_roi_artifact_path, update_job

    with ctx.session() as session:
        roi_rows = list_rois(session, job_row["job_id"])
    if not roi_rows:
        raise RuntimeError("No ROI has been saved for this job.")

    roi_dir = ctx.artifact_dir(job_row, "roi")
    ensure_dir(roi_dir)
    artifact_paths = contract_artifact_paths(ctx, job_row)

    manifest_payload: dict[str, Any] = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "roi_manifest",
        "job": contract_job_meta(job_row),
        "source": {
            "pdf_path": artifact_paths["source_pdf_path"],
            "source_pdf_name": job_row["source_pdf_name"],
            "preview_dpi": int(job_row["preview_dpi"]),
            "export_dpi": int(job_row["export_dpi"]),
        },
        "artifacts": artifact_paths,
        "rois": [],
    }

    source_pdf_path = resolve_db_path(ctx.storage_root, job_row["source_pdf_path"])

    with fitz.open(str(source_pdf_path)) as doc:
        for roi_row in roi_rows:
            page = doc[int(roi_row["page_index"])]
            artifact_name = f"page_{int(roi_row['page_index']) + 1:03d}_roi_{int(roi_row['roi_index']):03d}.png"
            artifact_path = roi_dir / artifact_name
            clip = fitz.Rect(roi_row["pdf_x0"], roi_row["pdf_y0"], roi_row["pdf_x1"], roi_row["pdf_y1"])
            pix = page.get_pixmap(dpi=job_row["export_dpi"], clip=clip, alpha=False)
            artifact_path.write_bytes(pix.tobytes("png"))

            with ctx.session() as session:
                update_roi_artifact_path(session, roi_row["id"], artifact_name)

            manifest_payload["rois"].append(
                {
                    "roi_id": f"page_{int(roi_row['page_index']) + 1:03d}_roi_{int(roi_row['roi_index']):03d}",
                    "page_index": int(roi_row["page_index"]),
                    "page_number": int(roi_row["page_index"]) + 1,
                    "roi_index": int(roi_row["roi_index"]),
                    "label": roi_row["label"],
                    "preview_box_px": {
                        "x0": roi_row["x0"],
                        "y0": roi_row["y0"],
                        "x1": roi_row["x1"],
                        "y1": roi_row["y1"],
                    },
                    "pdf_box": {
                        "x0": roi_row["pdf_x0"],
                        "y0": roi_row["pdf_y0"],
                        "x1": roi_row["pdf_x1"],
                        "y1": roi_row["pdf_y1"],
                    },
                    "roi_png_path": f"roi/{artifact_name}",
                }
            )

    manifest_path = roi_dir / ctx.config["pipeline"]["manifest_filename"]
    write_json(manifest_path, manifest_payload)
    with ctx.session() as session:
        update_job(session, job_row["job_id"], manifest_path=str(manifest_path))
    return manifest_path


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
    """Get slot review payload."""
    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message="任务不存在")

    if job_row.get("slot_summary_path"):
        slot_summary_path = resolve_db_path(ctx.storage_root, job_row["slot_summary_path"])
    else:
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
    }


def save_slot_review(ctx: AppContext, job_id: str, rois: list[dict[str, Any]], decision: str) -> Path:
    """Save slot review results."""
    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message="任务不存在")
    
    job_root = ctx.resolve_job_root(job_row)
    slot_summary_path = job_row.get("slot_summary_path", "")
    if slot_summary_path:
        original_path = resolve_db_path(ctx.storage_root, slot_summary_path)
    else:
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
    
    with ctx.session() as session:
        update_job(session, job_id, status="waiting_component_review", slot_summary_path=str(corrected_path))
    return corrected_path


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

    from app.utils import now_iso
    from ..core.context import artifact_relpath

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
