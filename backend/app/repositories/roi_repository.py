"""ROI repository - data access layer for ROIs using SQLAlchemy."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from sqlalchemy import delete

from app.core.logger import get_logger
from ..core.utils import ensure_dir, read_json, sanitize_token, write_json, resolve_db_path

logger = get_logger(__name__)
from ..core.context import AppContext, artifact_relpath
from ..models.orm import Roi


def list_rois(ctx: AppContext, job_id: str, page_index: int | None = None) -> list[dict[str, Any]]:
    """List ROIs for a job, optionally filtered by page."""
    with ctx.session() as session:
        query = session.query(Roi).filter(Roi.job_id == job_id)
        if page_index is not None:
            query = query.filter(Roi.page_index == page_index)
        rois = query.order_by(Roi.page_index, Roi.roi_index).all()
        return [roi.to_dict() for roi in rois]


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

    for attempt in range(3):
        try:
            with ctx.session() as session:
                session.execute(
                    delete(Roi).where(
                        Roi.job_id == job_row["job_id"],
                        Roi.page_index == page_index,
                    )
                )
                if normalized_rois:
                    session.add_all(normalized_rois)
                session.commit()
            break
        except Exception:
            if attempt == 2:
                raise
            logger.info(f"ROI Retry {attempt + 1}/3 after conflict")

    from .job_repository import update_job
    update_job(ctx, job_row["job_id"], status="annotating")
    return len(normalized_rois)


def export_rois_and_manifest(ctx: AppContext, job_row: dict[str, Any]) -> Path:
    """Export ROI images and manifest."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    from .job_repository import update_job
    from ..models.database import PIPELINE_SCHEMA_VERSION
    from ..core.context import contract_artifact_paths, contract_job_meta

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

    with fitz.open(str(source_pdf_path)) as doc, ctx.session() as session:
        for roi_row in roi_rows:
            page = doc[int(roi_row["page_index"])]
            artifact_name = f"page_{int(roi_row['page_index']) + 1:03d}_roi_{int(roi_row['roi_index']):03d}.png"
            artifact_path = roi_dir / artifact_name
            clip = fitz.Rect(roi_row["pdf_x0"], roi_row["pdf_y0"], roi_row["pdf_x1"], roi_row["pdf_y1"])
            pix = page.get_pixmap(dpi=job_row["export_dpi"], clip=clip, alpha=False)
            artifact_path.write_bytes(pix.tobytes("png"))

            roi = session.get(Roi, roi_row["id"])
            if roi:
                roi.artifact_path = artifact_name
                roi.updated_at = dt.datetime.now()
                session.commit()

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
