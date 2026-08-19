"""任务产物读取公共辅助.

承载:
- ``resolve_job_dir`` / ``resolve_job_dir_by_id``：从 job_row / job_id 解析 job 目录绝对路径。
- ``read_component_summary`` / ``read_slot_summary``：读取检测摘要（DB 优先 + JSON 兜底）。
- ``read_component_detections`` / ``read_slot_detections``：从 DB 表读取明细并装配嵌套结构。
- ``read_slot_crop_map`` / ``read_slot_bbox_map``：从 slot_summary 提取常用映射。
- ``_merge_slot_common_codes``：DB 路径下补齐 slot_common_code（Redis > json）。

公共契约：job_service / mq_consumer / roi_service / pipeline 等 service 模块直接 import。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.context import AppContext
from app.core.exceptions import NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job

logger = get_logger(__name__)


def resolve_job_dir(storage_root: Path, job_row: dict) -> Path:
    """通过 job_row 解析出 job 目录绝对路径."""
    employee_id = job_row.get("employee_id")
    created_at = job_row.get("created_at")
    job_id = job_row.get("job_id")

    if isinstance(created_at, str):
        date_str = created_at.split("T")[0]
    else:
        date_str = created_at.strftime("%Y-%m-%d")

    return storage_root / employee_id / date_str / job_id


def resolve_job_dir_by_id(ctx: AppContext, job_id: str) -> Path:
    """通过 job_id 解析 job 目录（DB查询失败时回退文件系统 glob）."""
    storage_root = Path(ctx.storage_root)
    employee_id = None
    date_str = None

    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if row:
            employee_id = row.get("employee_id")
            created_at = row.get("created_at")
            if isinstance(created_at, str):
                date_str = created_at.split("T")[0]
            else:
                date_str = created_at.strftime("%Y-%m-%d")
    except Exception as db_exc:
        logger.warning(f"Service resolve_job_dir_by_id DB query failed, trying filesystem fallback: {db_exc}")

    if not employee_id or not date_str:
        parts = job_id.split("_")
        if len(parts) >= 2:
            date_part = parts[1]
            formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
            job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
            if not job_dirs:
                job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
            if not job_dirs:
                job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
            if job_dirs:
                job_dir = job_dirs[0]
                dir_parts = job_dir.parts
                employee_id = dir_parts[-3]
                date_str = dir_parts[-2]
                logger.info(f"Service Resolved employee_id={employee_id}, date_str={date_str} from filesystem")
            else:
                raise NotFoundError(message="任务不存在")
        else:
            raise NotFoundError(message="任务不存在")

    return storage_root / employee_id / date_str / job_id


def read_component_summary(ctx: AppContext, job_id: str, prefer_json: bool = False) -> dict:
    """读取元件检测摘要.

    优先级:
      1. component_detections DB 表（若该 job 有记录,且 prefer_json=False）
      2. <job_dir>/component_yolo/component_summary.json
      3. <job_dir>/component_yolo/corrected_component_summary.json(fallback)

    prefer_json=True 时跳过 DB 直接读 JSON（审核数据需要 slot_common_code 时使用）,
    DB 表是按 detection 平铺存储,没有 slot 级公共仓号字段。

    注：返回的 slot_results 内的 slot_common_code 在 DB 路径下会自动合并:
       - Redis 可用: 从 Redis 哈希读取（最快）
       - Redis 不可用: 从对应 json 读取
       - 都没有: 留空, 由调用方做频次推断兜底
    """
    # 1. 优先 DB（仅在 prefer_json=False 时）
    if not prefer_json:
        try:
            db_payload = read_component_detections(ctx, job_id)
            if db_payload and db_payload.get("roi_results"):
                _merge_slot_common_codes(ctx, job_id, db_payload)
                return db_payload
            # DB 路径返回了 dict 但 roi_results 为空: 警告说明装配阶段出问题
            # (通常因为 slot_id 格式不被 read_component_detections 的正则匹配)
            if db_payload:
                from app.repositories import count_component_detections_by_job

                try:
                    raw_count = count_component_detections_by_job(ctx, job_id)
                except Exception:
                    raw_count = -1
                if raw_count > 0:
                    logger.warning(
                        "[read_component_summary] DB 有 %d 行但装配 roi_results 为空 job_id=%s"
                        " (通常是 slot_id 无法被正则 ^roi_(\\d+)_slot_(\\d+) 解析)",
                        raw_count,
                        job_id,
                    )
        except Exception as db_exc:
            logger.warning(
                f"Service read_component_summary DB path failed, fallback JSON: {db_exc}"
            )

    # 2/3. JSON fallback
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    comp_path = job_dir / "component_yolo" / "component_summary.json"

    if comp_path.exists():
        with open(comp_path, "r", encoding="utf-8") as f:
            return json.load(f)

    corrected_path = job_dir / "component_yolo" / "corrected_component_summary.json"
    if corrected_path.exists():
        with open(corrected_path, "r", encoding="utf-8") as f:
            return json.load(f)

    return {}


def _merge_slot_common_codes(ctx: AppContext, job_id: str, payload: dict) -> None:
    """DB 路径下补齐 slot_common_code.

    优先级: Redis > json > 留空.
    在原 payload 的 roi_results[].slot_results[] 中追加/覆盖 slot_common_code 字段,
    不改动 detections 等其他字段。
    """
    # 1) Redis
    from app.services.jobs.slot_common_code_cache import get_all_slot_common_codes

    cached: dict[str, str] = get_all_slot_common_codes(ctx, job_id)
    # 2) JSON 兜底
    if not cached:
        try:
            job_dir = resolve_job_dir_by_id(ctx, job_id)
            for fname in (
                "component_yolo/component_summary.json",
                "component_yolo/corrected_component_summary.json",
            ):
                p = job_dir / fname
                if not p.exists():
                    continue
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for roi in raw.get("roi_results", []) or []:
                    for slot in roi.get("slot_results", []) or []:
                        sid = str(slot.get("slot_id", ""))
                        code = str(slot.get("slot_common_code", "") or "").strip()
                        if sid and code and sid not in cached:
                            cached[sid] = code
                if cached:
                    break
        except Exception as exc:
            logger.warning("json 回退读取 slot_common_code 失败: %s", exc)

    if not cached:
        return

    for roi in payload.get("roi_results", []) or []:
        for slot in roi.get("slot_results", []) or []:
            sid = str(slot.get("slot_id", ""))
            if sid in cached and not slot.get("slot_common_code"):
                slot["slot_common_code"] = cached[sid]


def read_component_detections(ctx: AppContext, job_id: str) -> dict:
    """从 component_detections DB 表读取某 job 的全部元件明细,组装为
    与 corrected_component_summary.json 等价的嵌套结构:

        {
          "roi_results": [
            {"slot_results": [
              {"slot_id": ..., "slot_index": ..., "slot_annotation": ...,
               "detections": [{detection_id, id_text, ...}, ...]}
            ]}
          ]
        }

    若 DB 无记录(空表 / 老任务未回填),返回 {"roi_results": []}.
    """
    from app.repositories import list_component_detections_by_job

    try:
        with ctx.session() as session:
            rows = list_component_detections_by_job(session, job_id)
    except Exception as db_exc:
        logger.warning(f"Service read_component_detections DB query failed: {db_exc}")
        return {"roi_results": []}

    if not rows:
        return {"roi_results": []}

    # 同一 job 没有 roi_id/roi_index 维度(明细表是平铺的),
    # 用 slot_id 前缀 "roi_<idx>_slot_<idx>" 解析出来,无法解析则归入默认 roi "db_only".
    import re as _re

    slot_to_roi: dict[str, str] = {}
    slot_to_index: dict[str, int] = {}
    detections_by_slot: dict[str, list[dict]] = {}
    style_by_slot: dict[str, str] = {}

    for r in rows:
        slot_id = str(r.get("slot_id") or "")
        if not slot_id:
            continue
        # 兼容两种 slot_id 命名空间:
        #   全格式: page_001_roi_001_slot_002 (YOLO/slot_summary 使用,roi_id 直接可用于 bbox_map join)
        #   短格式: roi_1_slot_2 (旧版 MQ consumer 写入,roi_id 为 roi_1,无法与 bbox_map 对齐)
        m = _re.match(r"^(.+)_slot_(\d+)$", slot_id)
        if m:
            roi_id_part = m.group(1)
            slot_index = int(m.group(2))
            slot_to_roi[slot_id] = roi_id_part
            slot_to_index[slot_id] = slot_index
        else:
            slot_to_roi[slot_id] = "db_only"
            slot_to_index[slot_id] = 0
        # 收集 slot 级 style(取众数;此处简化为首条非空)
        s = str(r.get("style") or "").strip()
        if s and slot_id not in style_by_slot:
            style_by_slot[slot_id] = s
        detections_by_slot.setdefault(slot_id, []).append({
            "detection_id": r.get("detection_id"),
            "score": r.get("score"),
            "id_text": r.get("id_text"),
            "specification": r.get("specification"),
            "line1": r.get("line1"),
            "line2": r.get("line2"),
            "line3": r.get("line3"),
            "line4": r.get("line4"),
            "top_left_corner": r.get("top_left_corner"),
            "top_right_corner": r.get("top_right_corner"),
            "review_reason": r.get("review_reason"),
            "style": s or "白底黑字",
        })

    # 按 roi 分组
    roi_groups: dict[str, list[tuple[str, int, list[dict], str]]] = {}
    for slot_id, dets in detections_by_slot.items():
        roi_id = slot_to_roi.get(slot_id, "db_only")
        slot_index = slot_to_index.get(slot_id, 0)
        slot_style = style_by_slot.get(slot_id, "白底黑字")
        roi_groups.setdefault(roi_id, []).append((slot_id, slot_index, dets, slot_style))

    # roi_index 从 roi_id 解析(否则保持 0);兼容 page_001_roi_001 与 roi_1 两种格式
    def _roi_index(roi_id: str) -> int:
        m = _re.match(r"(?:page_\d+_)?roi_(\d+)$", roi_id)
        return int(m.group(1)) if m else 0

    roi_results = []
    for roi_id in sorted(roi_groups.keys(), key=_roi_index):
        slot_results = []
        for slot_id, slot_index, dets, slot_style in sorted(roi_groups[roi_id], key=lambda x: x[1]):
            slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "component_count": len(dets),
                "detections": dets,
                "slot_annotation": slot_style,
            })
        roi_results.append({
            "roi_id": roi_id,
            "roi_index": _roi_index(roi_id),
            "slot_results": slot_results,
        })

    return {"roi_results": roi_results}


def read_slot_summary(ctx: AppContext, job_id: str) -> dict:
    """读取仓位检测摘要.

    优先级(用于元件审核前端展示"所有仓位"):
      1. DB raw 提供完整 slot 列表(包含未检测/未确认的仓位,这是 YOLO 全量结果)
      2. DB corrected 覆盖 reviewed 标记、confidence、bbox 等字段;
         当用户从未保存过 corrected slot_review 时,corrected 表为空,直接用 raw。
      3. JSON fallback: <job_dir>/slot_yolo/slot_summary.json
      4. JSON fallback: <job_dir>/slot_yolo/corrected_slot_summary.json

    历史: 之前实现是"有 corrected 就只用 corrected", 这会导致
    `confirmSingleSlotReview` 写少量占位行后, get_component_review_data
    只看到 3 个 slot(占位行数),而不是 raw 的全部 slot。修复方案是合并 corrected + raw,
    让前端永远看到 raw 的全部 slot 列表(占位行的 reviewed 标记仍然生效)。
    """
    # 1. raw 提供完整 slot 列表
    raw_payload: dict = {"roi_results": []}
    try:
        raw_payload = read_slot_detections(ctx, job_id, version="raw")
    except Exception as db_exc:
        logger.warning(f"Service read_slot_summary DB raw path failed: {db_exc}")

    # 2. corrected 提供 reviewed 标记 / 后置更新字段
    corrected_payload: dict = {"roi_results": []}
    try:
        corrected_payload = read_slot_detections(ctx, job_id, version="corrected")
    except Exception as db_exc:
        logger.warning(f"Service read_slot_summary DB corrected path failed: {db_exc}")

    # 3/4. JSON fallback: 当 DB 都没有时,退到文件系统
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    slot_summary: dict = {}

    slot_p = job_dir / "slot_yolo" / "slot_summary.json"
    if slot_p.exists():
        try:
            with open(slot_p, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        except Exception as e:
            logger.warning(f"read_slot_summary JSON fallback slot_summary.json failed: {e}")

    if slot_summary.get("roi_results"):
        # 用 JSON 数据兜底填充 raw
        if not raw_payload.get("roi_results"):
            raw_payload = slot_summary

    corrected_slot_p = job_dir / "slot_yolo" / "corrected_slot_summary.json"
    if corrected_slot_p.exists():
        try:
            with open(corrected_slot_p, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        except Exception as e:
            logger.warning(
                f"read_slot_summary JSON fallback corrected_slot_summary.json failed: {e}"
            )
            slot_summary = {}
        # 用 corrected JSON 兜底填充 corrected(若 DB 没有)
        if not corrected_payload.get("roi_results") and slot_summary.get("roi_results"):
            corrected_payload = slot_summary

    # 合并:raw 提供完整 slots,corrected 提供 reviewed 等后置字段
    return _merge_slot_summaries(raw_payload, corrected_payload)


def _merge_slot_summaries(raw_payload: dict, corrected_payload: dict) -> dict:
    """合并 raw(完整 slot 列表)与 corrected(后置标记 reviewed 等).

    Returns: {roi_results: [{roi_id, roi_index, records: [merged]}], ...}
    优先使用 raw 的 records, 若 corrected 有同 (roi_id, slot_index) 的记录,
    把 reviewed / corrected 后置字段覆盖到 raw record 上。
    """
    if not corrected_payload.get("roi_results"):
        return raw_payload

    # 索引 corrected: (roi_id, slot_index) -> record
    corrected_index: dict[tuple[str, int], dict] = {}
    corrected_roi_meta: dict[str, dict] = {}
    for roi in corrected_payload.get("roi_results", []) or []:
        rid = str(roi.get("roi_id", ""))
        corrected_roi_meta[rid] = {
            "page_index": roi.get("page_index"),
            "page_number": roi.get("page_number"),
            "roi_index": roi.get("roi_index", 0),
        }
        for rec in roi.get("records", []) or []:
            try:
                si = int(rec.get("slot_index") or 0)
            except (TypeError, ValueError):
                continue
            corrected_index[(rid, si)] = rec

    # 遍历 raw, 对每条 record 覆盖 corrected 字段
    merged_roi_results: list[dict] = []
    for roi in raw_payload.get("roi_results", []) or []:
        rid = str(roi.get("roi_id", ""))
        meta = corrected_roi_meta.get(rid) or {
            "page_index": roi.get("page_index"),
            "page_number": roi.get("page_number"),
            "roi_index": roi.get("roi_index", 0),
        }
        merged_records: list[dict] = []
        for rec in roi.get("records", []) or []:
            try:
                si = int(rec.get("slot_index") or 0)
            except (TypeError, ValueError):
                continue
            corrected_rec = corrected_index.get((rid, si))
            if corrected_rec:
                # 合并:把 corrected 的字段覆盖到 raw 上(reviewed, source_label, decision 等)
                merged = {**rec, **corrected_rec}
            else:
                merged = dict(rec)
            merged_records.append(merged)
        merged_roi_results.append({
            "roi_id": rid,
            "page_index": meta.get("page_index"),
            "page_number": meta.get("page_number"),
            "roi_index": meta.get("roi_index", 0),
            "records": merged_records,
        })

    # 还要把 corrected 中存在但 raw 不存在的 ROI 加进来(用户手工加的 ROI 等边界)
    raw_rids = {r.get("roi_id") for r in merged_roi_results}
    for roi in corrected_payload.get("roi_results", []) or []:
        rid = str(roi.get("roi_id", ""))
        if rid in raw_rids:
            continue
        merged_roi_results.append({
            "roi_id": rid,
            "page_index": roi.get("page_index"),
            "page_number": roi.get("page_number"),
            "roi_index": roi.get("roi_index", 0),
            "records": list(roi.get("records", []) or []),
        })

    # 按 roi_index 排序(保留 raw 的顺序特性)
    merged_roi_results.sort(key=lambda r: r.get("roi_index") or 0)
    return {"roi_results": merged_roi_results}


def read_slot_detections(ctx: AppContext, job_id: str, version: str | None = None) -> dict:
    """从 slot_detections DB 表读取某 job 的仓位明细,组装为与
    corrected_slot_summary.json / slot_summary.json 等价的结构:

        {
          "roi_results": [
            {"roi_id": ..., "page_index": ..., "page_number": ..., "roi_index": ...,
             "records": [
               {"slot_index": ..., "bbox": {"x0":..., "y0":..., "x1":..., "y1":...},
                "confidence": ..., "source_label": ..., "slot_crop_path": ...}
             ]}
          ]
        }

    decision 类型的行(__decision__)不进 records,单独写到顶层 "decision" 字段.
    version=None 表示查所有版本(主要用于回填脚本).
    """
    from app.repositories import list_slot_detections_by_job

    try:
        with ctx.session() as session:
            rows = list_slot_detections_by_job(session, job_id, version=version)
    except Exception as db_exc:
        logger.warning(f"Service read_slot_detections DB query failed: {db_exc}")
        return {"roi_results": []}

    if not rows:
        return {"roi_results": []}

    decision_value: str | None = None
    roi_groups: dict[str, list[dict]] = {}
    roi_meta: dict[str, dict] = {}

    for r in rows:
        version_str = str(r.get("version") or "")
        roi_id = str(r.get("roi_id") or "")
        if version_str == "decision" and roi_id == "__decision__":
            decision_value = str(r.get("decision") or "") or None
            continue
        if not roi_id:
            continue
        if roi_id not in roi_meta:
            roi_meta[roi_id] = {
                "page_index": r.get("page_index"),
                "page_number": r.get("page_number"),
            }
        roi_groups.setdefault(roi_id, []).append({
            "slot_index": int(r.get("slot_index") or 0),
            "bbox": {
                "x0": int(r.get("bbox_x0") or 0),
                "y0": int(r.get("bbox_y0") or 0),
                "x1": int(r.get("bbox_x1") or 0),
                "y1": int(r.get("bbox_y1") or 0),
            },
            "confidence": r.get("confidence"),
            "source_label": r.get("source_label") or "",
            "slot_crop_path": r.get("slot_crop_path") or "",
        })

    roi_results = []
    for roi_id, records in roi_groups.items():
        meta = roi_meta.get(roi_id, {})
        records_sorted = sorted(records, key=lambda x: x.get("slot_index") or 0)
        # 从 roi_id 解析 roi_index(默认 0);兼容 page_001_roi_001 与 roi_1 两种格式
        import re as _re
        m = _re.match(r"(?:page_\d+_)?roi_(\d+)$", roi_id)
        roi_index = int(m.group(1)) if m else 0
        roi_results.append({
            "roi_id": roi_id,
            "page_index": meta.get("page_index"),
            "page_number": meta.get("page_number"),
            "roi_index": roi_index,
            "records": records_sorted,
        })

    # 按 roi_index 排序
    roi_results.sort(key=lambda r: r.get("roi_index") or 0)

    payload: dict = {"roi_results": roi_results}
    if decision_value:
        payload["decision"] = decision_value
    return payload


def read_slot_crop_map(slot_summary: dict) -> dict:
    """从 slot_summary 提取 slot_key -> crop_path 映射."""
    slot_crop_map = {}
    for roi_result in slot_summary.get("roi_results", []):
        roi_id = roi_result.get("roi_id", "")
        for record in roi_result.get("records", []):
            slot_index = record.get("slot_index", 0)
            slot_crop_path = record.get("slot_crop_path", "")
            if slot_crop_path:
                slot_crop_map[f"{roi_id}_{slot_index}"] = slot_crop_path
    return slot_crop_map


def read_slot_bbox_map(slot_summary: dict) -> dict:
    """从 slot_summary 提取 slot_key -> bbox 映射."""
    slot_bbox_map = {}
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry.get("roi_id", ""))
        for slot_record in roi_entry.get("records", []):
            slot_index = slot_record.get("slot_index", 0)
            slot_key = f"{roi_id}_{slot_index}"
            bbox = slot_record.get("bbox", {})
            if isinstance(bbox, dict):
                slot_bbox_map[slot_key] = [
                    int(bbox.get("x0", 0)),
                    int(bbox.get("y0", 0)),
                    int(bbox.get("x1", 0)),
                    int(bbox.get("y1", 0)),
                ]
            elif isinstance(bbox, list) and len(bbox) >= 4:
                slot_bbox_map[slot_key] = [
                    int(bbox[0]),
                    int(bbox[1]),
                    int(bbox[2]),
                    int(bbox[3]),
                ]
    return slot_bbox_map