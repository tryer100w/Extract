"""ROI repository - data access layer for ROIs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.logger import get_logger
from ..core.utils import ensure_dir, now_iso, read_json, sanitize_token, write_json, resolve_db_path

logger = get_logger(__name__)
from ..models.schemas import AppContext, artifact_relpath


def list_rois(ctx: AppContext, job_id: str, page_index: int | None = None) -> list[dict[str, Any]]:
    """List ROIs for a job, optionally filtered by page."""
    query = "SELECT * FROM cabinet_extra.rois WHERE job_id = ?"
    args: list[Any] = [job_id]
    if page_index is not None:
        query += " AND page_index = ?"
        args.append(page_index)
    query += " ORDER BY page_index ASC, roi_index ASC"
    with ctx.connect() as conn:
        rows = conn.execute(query, args).fetchall()
    return rows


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


def replace_page_rois(
    ctx: AppContext,
    job_row: dict[str, Any],
    page_index: int,
    rois: list[dict[str, Any]],
) -> int:
    """Replace all ROIs for a page."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    preview_dir = ctx.artifact_dir(job_row, "preview")
    ensure_dir(preview_dir)
    image_path = preview_dir / f"page_{page_index + 1:03d}.png"
    meta_path = preview_dir / f"page_{page_index + 1:03d}.json"

    if image_path.exists() and meta_path.exists():
        preview_meta = read_json(meta_path)
    else:
        source_pdf_path = resolve_db_path(ctx.storage_root, job_row["source_pdf_path"])
        with fitz.open(str(source_pdf_path)) as doc:
            page = doc[page_index]
            pix = page.get_pixmap(dpi=job_row["preview_dpi"], alpha=False)
            image_path.write_bytes(pix.tobytes("png"))
            preview_meta = {
                "page_index": page_index,
                "image_path": str(image_path),
                "image_name": image_path.name,
                "preview_width": pix.width,
                "preview_height": pix.height,
                "page_width": float(page.rect.width),
                "page_height": float(page.rect.height),
                "backend": "fitz",
            }
            write_json(meta_path, preview_meta)

    timestamp = now_iso()
    normalized_rows: list[tuple[Any, ...]] = []

    for position, roi in enumerate(rois, start=1):
        label = sanitize_token(str(roi.get("label") or f"roi_{position:03d}"), f"roi_{position:03d}")
        pdf_box = map_roi_to_pdf(roi, preview_meta)
        x0 = max(0, int(round(float(roi["x0"]))))
        y0 = max(0, int(round(float(roi["y0"]))))
        x1 = max(x0 + 1, int(round(float(roi["x1"]))))
        y1 = max(y0 + 1, int(round(float(roi["y1"]))))
        normalized_rows.append(
            (
                job_row["job_id"],
                page_index,
                position,
                label,
                x0, y0, x1, y1,
                int(preview_meta["preview_width"]),
                int(preview_meta["preview_height"]),
                pdf_box["x0"], pdf_box["y0"], pdf_box["x1"], pdf_box["y1"],
                None,
                timestamp, timestamp,
            )
        )

    with ctx.connect() as conn:
        # 查询当前最大 id，手动分配新 id（绕过 SERIAL 序列不同步的问题）
        cur = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM cabinet_extra.rois")
        next_id = cur.fetchone()["max_id"] + 1
        
        for attempt in range(3):
            try:
                conn.execute("DELETE FROM cabinet_extra.rois WHERE job_id = ? AND page_index = ?",
                             (job_row["job_id"], page_index))
                if normalized_rows:
                    # 为每行数据分配递增的 id
                    rows_with_id = []
                    for row in normalized_rows:
                        rows_with_id.append((next_id,) + row)
                        next_id += 1
                    conn.executemany(
                        """
                        INSERT INTO cabinet_extra.rois (
                            id, job_id, page_index, roi_index, label,
                            x0, y0, x1, y1,
                            preview_w, preview_h,
                            pdf_x0, pdf_y0, pdf_x1, pdf_y1,
                            artifact_path, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        rows_with_id,
                    )
                conn.commit()
                break
            except Exception:
                conn.rollback()
                if attempt == 2:
                    raise
                # 重试时重新查询最大 id，避免并发导致的冲突
                cur = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM cabinet_extra.rois")
                next_id = cur.fetchone()["max_id"] + 1
                logger.info(f"ROI Retry {attempt + 1}/3 after conflict")

    from .job_repository import update_job
    update_job(ctx, job_row["job_id"], status="annotating")
    return len(normalized_rows)


def export_rois_and_manifest(ctx: AppContext, job_row: dict[str, Any]) -> Path:
    """Export ROI images and manifest."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    from .job_repository import update_job
    from ..models.schemas import PIPELINE_SCHEMA_VERSION, contract_artifact_paths, contract_job_meta

    roi_rows = list_rois(ctx, job_row["job_id"])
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

    with fitz.open(str(source_pdf_path)) as doc, ctx.connect() as conn:
        for roi_row in roi_rows:
            page = doc[int(roi_row["page_index"])]
            artifact_name = f"page_{int(roi_row['page_index']) + 1:03d}_roi_{int(roi_row['roi_index']):03d}.png"
            artifact_path = roi_dir / artifact_name
            clip = fitz.Rect(roi_row["pdf_x0"], roi_row["pdf_y0"], roi_row["pdf_x1"], roi_row["pdf_y1"])
            pix = page.get_pixmap(dpi=job_row["export_dpi"], clip=clip, alpha=False)
            artifact_path.write_bytes(pix.tobytes("png"))
            conn.execute(
                "UPDATE cabinet_extra.rois SET artifact_path = ?, updated_at = ? WHERE id = ?",
                (artifact_name, now_iso(), roi_row["id"]),
            )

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
    update_job(ctx, job_row["job_id"], manifest_path=str(manifest_path))
    return manifest_path
