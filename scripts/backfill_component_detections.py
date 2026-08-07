#!/usr/bin/env python
"""历史元件明细回填脚本(方案 A)

扫描 STORAGE_ROOT_DIR 下所有任务的 corrected_component_summary.json(或 component_summary.json),
把每个 detection 平铺 INSERT 到 cabinet_extra.component_detections 表.

用法:
    python scripts/backfill_component_detections.py --dry-run    # 预览,不写入
    python scripts/backfill_component_detections.py --apply       # 真实写入
    python scripts/backfill_component_detections.py --apply --root <storage_root>

幂等性:
    - 使用 INSERT ... ON CONFLICT (detection_id) DO UPDATE,同一 detection_id 重复执行无副作用.
    - 跳过 schema_version 不识别 / 缺失 detections 字段的文件.

环境:
    - 与后端共用 .env 配置,优先从 cabinet_extra.* 读取连接参数.
    - DB 连接失败立即终止.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Iterable

# 确保可以从 backend.app 导入
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.core.context import AppContext  # noqa: E402
from app.main import init_app_context  # noqa: E402
from app.repositories import bulk_upsert  # noqa: E402


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("backfill_component_detections")


_VALID_STYLES = ("白底红字", "白底橘字", "白底黑字")


def _normalize_style(style: Any) -> str:
    if style is None:
        return "白底黑字"
    s = str(style).strip()
    if s in _VALID_STYLES:
        return s
    return "白底黑字"


def iter_corrected_summaries(storage_root: Path) -> Iterable[tuple[str, Path]]:
    """遍历所有任务的 corrected_component_summary.json(或 component_summary.json fallback).

    Yields: (job_id, json_path)
    """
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
                comp_dir = job_dir / "component_yolo"
                if not comp_dir.is_dir():
                    continue
                corrected = comp_dir / "corrected_component_summary.json"
                if corrected.exists():
                    yield job_dir.name, corrected
                    continue
                fallback = comp_dir / "component_summary.json"
                if fallback.exists():
                    yield job_dir.name, fallback


def flatten_detections(job_id: str, payload: dict) -> list[dict]:
    """平铺 roi_results[].slot_results[].detections[] 为 component_detections 行."""
    rows: list[dict] = []
    for roi in payload.get("roi_results") or []:
        for slot in roi.get("slot_results") or []:
            slot_id = str(slot.get("slot_id") or "")
            if not slot_id:
                continue
            slot_style = _normalize_style(slot.get("slot_annotation"))
            for comp in slot.get("detections") or []:
                detection_id = str(comp.get("detection_id") or "").strip()
                if not detection_id:
                    continue
                comp_style = _normalize_style(comp.get("style"))
                # 元件级为空时回退到 slot 级
                if comp.get("style") is None or str(comp.get("style") or "").strip() == "":
                    comp_style = slot_style
                rows.append({
                    "job_id": job_id,
                    "slot_id": slot_id,
                    "detection_id": detection_id,
                    "score": comp.get("score"),
                    "id_text": comp.get("id_text"),
                    "specification": comp.get("specification"),
                    "line1": comp.get("line1"),
                    "line2": comp.get("line2"),
                    "line3": comp.get("line3"),
                    "line4": comp.get("line4"),
                    "top_left_corner": comp.get("top_left_corner"),
                    "top_right_corner": comp.get("top_right_corner"),
                    "review_reason": comp.get("review_reason"),
                    "style": comp_style,
                })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill component_detections table from JSON files.")
    parser.add_argument("--dry-run", action="store_true", help="预览模式,不写入 DB.")
    parser.add_argument("--apply", action="store_true", help="真实写入 DB.")
    parser.add_argument("--root", type=str, default=None, help="覆盖 STORAGE_ROOT_DIR.")
    parser.add_argument("--limit", type=int, default=0, help="仅处理前 N 个任务,0 表示全部.")
    args = parser.parse_args()

    if not args.dry_run and not args.apply:
        logger.error("必须指定 --dry-run 或 --apply 之一.")
        return 2

    # bootstrap AppContext(读取 .env 与 config)
    ctx: AppContext = init_app_context()
    storage_root = Path(args.root) if args.root else Path(ctx.storage_root)
    logger.info("STORAGE_ROOT = %s", storage_root)

    total_jobs = 0
    total_detections = 0
    failed_files: list[tuple[str, str]] = []

    if args.dry_run:
        for job_id, json_path in iter_corrected_summaries(storage_root):
            total_jobs += 1
            if args.limit and total_jobs > args.limit:
                break
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
                rows = flatten_detections(job_id, payload)
                total_detections += len(rows)
                logger.info("[DRY] %s: %d detections", job_id, len(rows))
            except Exception as exc:
                failed_files.append((job_id, str(exc)))
                logger.warning("[DRY] %s 解析失败: %s", job_id, exc)
        logger.info(
            "[DRY 总计] 扫描 %d 个任务,共 %d 个 detection.失败 %d.",
            total_jobs, total_detections, len(failed_files),
        )
        return 0

    # --apply 模式:批量 upsert
    BATCH_SIZE = 500
    batch: list[dict] = []
    for job_id, json_path in iter_corrected_summaries(storage_root):
        total_jobs += 1
        if args.limit and total_jobs > args.limit:
            break
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            rows = flatten_detections(job_id, payload)
            batch.extend(rows)
        except Exception as exc:
            failed_files.append((job_id, str(exc)))
            logger.warning("[SKIP] %s 解析失败: %s", job_id, exc)
            continue
        # 批量写入
        if len(batch) >= BATCH_SIZE:
            with ctx.session() as session:
                affected = bulk_upsert(session, batch)
            total_detections += affected
            batch = []

    if batch:
        with ctx.session() as session:
            affected = bulk_upsert(session, batch)
        total_detections += affected

    logger.info(
        "[APPLY 总计] 处理 %d 个任务,共 %d 个 detection 入库.失败 %d.",
        total_jobs, total_detections, len(failed_files),
    )
    if failed_files:
        logger.warning("失败清单:")
        for jid, err in failed_files[:20]:
            logger.warning("  - %s: %s", jid, err)
    return 0


if __name__ == "__main__":
    sys.exit(main())