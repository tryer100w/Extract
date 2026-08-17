"""ROI 预览渲染（PyMuPDF page → PNG + 元数据）.

承载:
- ``render_preview_for_page``：单页 PDF 渲染为 PNG（带 cache）+ 元数据 JSON。
- ``map_roi_to_pdf``：preview 坐标系 → PDF 坐标系映射（被 save.save_page_rois 共享）。
- ``render_preview_for_page_async``：异步包装（HTTP 路由使用）。

依赖：app.core.context / app.utils.ensure_dir/read_json/write_json/resolve_db_path /
     app.core.logger。
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.context import AppContext
from app.core.logger import get_logger
from app.utils import ensure_dir, read_json, resolve_db_path, write_json

logger = get_logger(__name__)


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


async def render_preview_for_page_async(
    ctx: AppContext, job_row: Any, page_index: int
) -> dict[str, Any]:
    return await asyncio.to_thread(render_preview_for_page, ctx, job_row, page_index)