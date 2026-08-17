"""ROI 导出（PNG 裁剪 + manifest JSON）.

承载:
- ``export_rois_and_manifest``：从 PDF 按 ROI 框导出 PNG 序列 + 写 manifest.json +
  落库 artifact_path + 更新 jobs.manifest_path。

依赖：app.core.context / app.core.logger / app.models.database；
     app.repositories（list_rois / update_roi_artifact_path / update_job）；
     app.utils（ensure_dir / resolve_db_path / write_json）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.context import AppContext, contract_artifact_paths, contract_job_meta
from app.core.logger import get_logger
from app.repositories import (
    list_rois,
    update_roi_artifact_path,
    update_job,
)
from app.utils import ensure_dir, resolve_db_path, write_json

logger = get_logger(__name__)


def export_rois_and_manifest(ctx: AppContext, job_row: dict[str, Any]) -> Path:
    """Export ROI images and manifest."""
    try:
        import fitz
    except ImportError:
        raise RuntimeError("PyMuPDF is required.")

    from app.models.database import PIPELINE_SCHEMA_VERSION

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