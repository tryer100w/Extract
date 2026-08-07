#!/usr/bin/env python
"""历史仓位明细回填脚本(slot_detections 表)

扫描 STORAGE_ROOT_DIR 下所有任务的:
- slot_summary.json   → version='raw'
- corrected_slot_summary.json → version='corrected'
- slot_review.json     → version='decision'(仅一行)

入库到 cabinet_extra.slot_detections.

用法:
    python scripts/backfill_slot_detections.py --dry-run
    python scripts/backfill_slot_detections.py --apply
    python scripts/backfill_slot_detections.py --apply --root <storage_root>

幂等性:
    - 使用 INSERT ... ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE.
    - 重复执行同一任务同一 ROI 同一 slot 同一 version 不会产生重复行.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Iterable

# 确保可以从 backend.app 导入
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.main import init_app_context  # noqa: E402
from app.repositories import bulk_upsert_slot_detections  # noqa: E402


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("backfill_slot_detections")


_VALID_DECISIONS = ("approved", "rejected", "modified")


def _flatten_slot_summary(
    job_id: str, payload: dict, version: str
) -> list[dict[str, Any]]:
    """把 slot_summary 的 roi_results[].records[] 平铺."""
    rows: list[dict] = []
    for roi in payload.get("roi_results") or []:
        roi_id = str(roi.get("roi_id") or "").strip()
        if not roi_id:
            continue
        page_index = roi.get("page_index")
        page_number = roi.get("page_number")
        for record in roi.get("records") or []:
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
            rows.append({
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
    return rows


def _flatten_slot_review(job_id: str, payload: dict) -> list[dict[str, Any]]:
    """从 slot_review.json 提取一行决策汇总."""
    decision = str(payload.get("decision") or "").strip()
    if decision not in _VALID_DECISIONS:
        # 兼容老格式:decision 在 review 块下
        decision = str((payload.get("review") or {}).get("decision") or "").strip()
    return [{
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
        "decision": decision if decision in _VALID_DECISIONS else None,
        "page_index": None,
        "page_number": None,
    }]


def iter_job_dirs(storage_root: Path) -> Iterable[Path]:
    """遍历所有任务目录."""
    if not storage_root.exists():
        logger.warning("STORAGE_ROOT 不存在: %s", storage_root)
        return
    for employee_dir in storage_root.iterdir():
        if not employee_dir.is_dir():
            continue
        for date_dir in employee_dir.iterdir():
            if not date_dir.is_dir():
                continue
            for job_dir in date_dir.iterdir():
                if not job_dir.is_dir():
                    continue
                if (job_dir / "slot_yolo").is_dir():
                    yield job_dir


def collect_all(storage_root: Path) -> Iterable[tuple[str, list[dict]]]:
    """返回每个任务的全部待入库行."""
    for job_dir in iter_job_dirs(storage_root):
        job_id = job_dir.name
        slot_dir = job_dir / "slot_yolo"

        rows: list[dict] = []

        raw_path = slot_dir / "slot_summary.json"
        if raw_path.exists():
            try:
                with open(raw_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                rows.extend(_flatten_slot_summary(job_id, payload, version="raw"))
            except Exception as exc:
                logger.warning("[%s] slot_summary.json 解析失败: %s", job_id, exc)

        corrected_path = slot_dir / "corrected_slot_summary.json"
        if corrected_path.exists():
            try:
                with open(corrected_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                rows.extend(_flatten_slot_summary(job_id, payload, version="corrected"))
            except Exception as exc:
                logger.warning("[%s] corrected_slot_summary.json 解析失败: %s", job_id, exc)

        review_path = slot_dir / "slot_review.json"
        if review_path.exists():
            try:
                with open(review_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                rows.extend(_flatten_slot_review(job_id, payload))
            except Exception as exc:
                logger.warning("[%s] slot_review.json 解析失败: %s", job_id, exc)

        if rows:
            yield job_id, rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill slot_detections table from JSON files.")
    parser.add_argument("--dry-run", action="store_true", help="预览模式,不写入 DB.")
    parser.add_argument("--apply", action="store_true", help="真实写入 DB.")
    parser.add_argument("--root", type=str, default=None, help="覆盖 STORAGE_ROOT_DIR.")
    parser.add_argument("--limit", type=int, default=0, help="仅处理前 N 个任务,0 表示全部.")
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        logger.error("必须指定 --dry-run 或 --apply 之一.")
        return 2

    ctx = init_app_context()
    storage_root = Path(args.root) if args.root else Path(ctx.storage_root)
    logger.info("STORAGE_ROOT = %s", storage_root)

    total_jobs = 0
    total_rows = 0

    if args.dry_run:
        for job_id, rows in collect_all(storage_root):
            total_jobs += 1
            if args.limit and total_jobs > args.limit:
                break
            total_rows += len(rows)
            logger.info("[DRY] %s: %d rows", job_id, len(rows))
        logger.info(
            "[DRY 总计] 扫描 %d 个任务,共 %d 行.", total_jobs, total_rows,
        )
        return 0

    BATCH_SIZE = 500
    batch: list[dict] = []
    processed = 0
    for job_id, rows in collect_all(storage_root):
        processed += 1
        if args.limit and processed > args.limit:
            break
        batch.extend(rows)
        if len(batch) >= BATCH_SIZE:
            with ctx.session() as session:
                affected = bulk_upsert_slot_detections(session, batch)
            total_rows += affected
            batch = []

    if batch:
        with ctx.session() as session:
            affected = bulk_upsert_slot_detections(session, batch)
        total_rows += affected

    logger.info(
        "[APPLY 总计] 处理 %d 个任务,共 %d 行入库.", processed, total_rows,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())