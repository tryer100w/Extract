"""Job service - business logic for job-related operations."""
from __future__ import annotations

import asyncio
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.core.utils import ensure_dir, sanitize_token
from app.repositories import (
    create_job as repo_create_job,
    get_job,
    list_jobs,
)
from app.services.pipeline_service import (
    _get_component_api_service,
    _normalize_component_text,
    _correct_slot_code,
)

logger = get_logger(__name__)


def _format_dt(val):
    """将datetime对象转为ISO格式字符串."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def validate_pdf(payload: bytes) -> int:
    """验证 PDF 是否有效，返回 page_count."""
    if not payload:
        raise BadRequestError(message="上传的 PDF 为空")

    try:
        import fitz
        with fitz.open(stream=payload, filetype="pdf") as doc:
            page_count = doc.page_count
            if page_count < 1:
                raise BadRequestError(message="PDF 没有页面")
            return page_count
    except (BadRequestError, NotFoundError, DatabaseError):
        raise
    except Exception as exc:
        raise BadRequestError(message=f"无效的 PDF 文件: {exc}")


def _format_job_view(job_row: dict) -> dict:
    """格式化单个 job 行数据为前端展示格式."""
    return {
        "job_id": job_row.get("job_id"),
        "employee_id": job_row.get("employee_id"),
        "source_pdf_name": job_row.get("source_pdf_name"),
        "status": job_row.get("status"),
        "created_at": _format_dt(job_row.get("created_at")),
        "updated_at": _format_dt(job_row.get("updated_at")),
        "page_count": job_row.get("page_count") or 0,
        "project_number": job_row.get("project_number") or "",
        "cabinet_name": job_row.get("cabinet_name") or "",
    }


def list_jobs_view(
    ctx: AppContext,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    """返回前端展示格式的任务列表（含格式化时间）."""
    try:
        # 清洗查询参数（业务逻辑）
        employee_id = sanitize_token(employee_id, "") if employee_id else ""
        rows = list_jobs(
            ctx,
            employee_id=employee_id,
            status=status or "",
            date_from=start_date or "",
            date_to=end_date or "",
        )
        jobs = [_format_job_view(row) for row in rows]
        return {"data": jobs}
    except Exception as db_exc:
        logger.error(f"Service list_jobs_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_job_view(ctx: AppContext, job_id: str) -> dict:
    """返回前端展示格式的单个任务."""
    try:
        row = get_job(ctx, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")
        return {"data": _format_job_view(row)}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_job_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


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
        row = get_job(ctx, job_id)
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


def read_component_summary(ctx: AppContext, job_id: str) -> dict:
    """读取元件检测摘要（含路径优先策略和 corrected_ 回退）."""
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    component_summary = {}

    comp_path = None
    try:
        row = get_job(ctx, job_id)
        if row and row.get("component_summary_path"):
            comp_path = Path(row["component_summary_path"])
            if not comp_path.is_absolute():
                comp_path = job_dir / "component_yolo" / "component_summary.json"
    except Exception as db_exc:
        logger.warning(f"Service read_component_summary DB query failed: {db_exc}")

    if not comp_path:
        comp_path = job_dir / "component_yolo" / "component_summary.json"

    if comp_path and comp_path.exists():
        with open(comp_path, "r", encoding="utf-8") as f:
            component_summary = json.load(f)
    else:
        corrected_path = job_dir / "component_yolo" / "corrected_component_summary.json"
        if corrected_path.exists():
            with open(corrected_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)

    return component_summary


def read_slot_summary(ctx: AppContext, job_id: str) -> dict:
    """读取仓位检测摘要（含 corrected_ 回退）."""
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    slot_summary = {}

    slot_p = job_dir / "slot_yolo" / "slot_summary.json"

    if slot_p and slot_p.exists():
        with open(slot_p, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    corrected_slot_p = job_dir / "slot_yolo" / "corrected_slot_summary.json"
    if corrected_slot_p.exists():
        with open(corrected_slot_p, "r", encoding="utf-8") as f:
            corrected_data = json.load(f)
            if corrected_data.get("roi_results") and len(corrected_data["roi_results"]) > 0:
                slot_summary = corrected_data

    return slot_summary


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


def get_component_review_data(ctx: AppContext, job_id: str) -> dict:
    """合并元件检测和仓位结果，返回前端审核数据结构（rois/slots/components）."""
    try:
        job_dir = resolve_job_dir_by_id(ctx, job_id)

        component_summary = read_component_summary(ctx, job_id)
        slot_summary = read_slot_summary(ctx, job_id)

        slot_bbox_map = read_slot_bbox_map(slot_summary)
        slot_crop_map = read_slot_crop_map(slot_summary)

        rois = []
        component_roi_results = component_summary.get("roi_results", [])

        if component_roi_results:
            for roi_entry in component_roi_results:
                roi_id = str(roi_entry.get("roi_id", ""))
                roi_index = roi_entry.get("roi_index", 1)
                roi_png_path = roi_entry.get("roi_png_path", "")

                image_url = f"/api/jobs/{job_id}/artifacts/{roi_png_path}"

                slots = []
                for slot_result in roi_entry.get("slot_results", []):
                    slot_id = slot_result.get("slot_id", "")
                    slot_index = slot_result.get("slot_index", 0)

                    slot_key = f"{roi_id}_{slot_index}"
                    if slot_key not in slot_bbox_map:
                        continue
                    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
                    slot_crop_path = slot_crop_map.get(slot_key, "")

                    x0, y0 = slot_bbox[0], slot_bbox[1]

                    ocr_text = ""
                    ocr_confidence = 0.0

                    components = []
                    for det in slot_result.get("detections", []):
                        det_bbox = det.get("bbox_px", [0, 0, 0, 0])
                        global_bbox = [
                            det_bbox[0] + x0,
                            det_bbox[1] + y0,
                            det_bbox[2] + x0,
                            det_bbox[3] + y0,
                        ]
                        components.append({
                            "score": det.get("score", 0),
                            "bbox_px": global_bbox,
                            "ocr_text": ocr_text,
                            "line1": det.get("line1", ""),
                            "line2": det.get("line2", ""),
                            "line3": det.get("line3", ""),
                            "line4": det.get("line4", ""),
                            "top_left_corner": det.get("top_left_corner", ""),
                            "top_right_corner": det.get("top_right_corner", ""),
                            "review_reason": det.get("review_reason", ""),
                            "id_text": det.get("id_text", ""),
                            "line_name": det.get("line_name", ""),
                            "specification": det.get("specification", ""),
                        })

                    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""

                    slots.append({
                        "slot_id": slot_id,
                        "slot_index": slot_index,
                        "bbox_px": slot_bbox,
                        "components": components,
                        "ocr_text": ocr_text,
                        "ocr_confidence": ocr_confidence,
                        "slot_image_url": slot_image_url,
                    })

                rois.append({
                    "roi_id": roi_id,
                    "roi_index": roi_index,
                    "image_url": image_url,
                    "slots": slots,
                })
        else:
            for roi_entry in slot_summary.get("roi_results", []):
                roi_id = str(roi_entry.get("roi_id", ""))
                roi_index = roi_entry.get("roi_index", 1)
                roi_png_path = roi_entry.get("roi_png_path", "")

                image_url = f"/api/jobs/{job_id}/artifacts/{roi_png_path}"

                slots = []
                for record in roi_entry.get("records", []):
                    slot_index = record.get("slot_index", 0)
                    slot_id = record.get("slot_id", f"{roi_id}_slot_{slot_index:03d}")

                    slot_key = f"{roi_id}_{slot_index}"
                    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
                    slot_crop_path = slot_crop_map.get(slot_key, "")

                    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""

                    slots.append({
                        "slot_id": slot_id,
                        "slot_index": slot_index,
                        "bbox_px": slot_bbox,
                        "components": [],
                        "ocr_text": "",
                        "ocr_confidence": 0.0,
                        "slot_image_url": slot_image_url,
                    })

                rois.append({
                    "roi_id": roi_id,
                    "roi_index": roi_index,
                    "image_url": image_url,
                    "slots": slots,
                })

        return {"data": {"rois": rois}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service get_component_review_data failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


def get_slot_result_data(ctx: AppContext, job_id: str) -> dict:
    """返回仓位检测历史结果."""
    try:
        slot_summary = read_slot_summary(ctx, job_id)
        return {"data": slot_summary}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service get_slot_result_data failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


def get_component_result_data(ctx: AppContext, job_id: str) -> dict:
    """返回元件检测历史结果."""
    try:
        component_summary = read_component_summary(ctx, job_id)
        return {"data": component_summary}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service get_component_result_data failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


def _extract_english_simple(s: str) -> str:
    """提取字符串中的连续英文字母."""
    return "".join(re.findall(r"[A-Z]+", s.upper()))


def _has_consecutive_match_simple(s1: str, s2: str, min_len: int = 2) -> bool:
    """检查是否存在至少min_len个连续英文字母相同."""
    eng1 = _extract_english_simple(s1)
    eng2 = _extract_english_simple(s2)
    if len(eng1) < min_len or len(eng2) < min_len:
        return False
    for i in range(len(eng1) - min_len + 1):
        substring = eng1[i : i + min_len]
        if substring in eng2:
            return True
    return False


def _process_detected_components(
    components: list,
    component_mapping: dict,
    api_provider: str,
    slot_annotation: str = "",
) -> tuple:
    """处理检测到的元件列表：执行映射匹配、填充字段、格式化输出.

    返回 (processed_components, any_slot_code_invalid)：
    - processed_components: 处理后的元件列表
    - any_slot_code_invalid: 是否有任意元件的仓号回退后仍不符合 '#数字+字母' 格式
    """
    processed_components = []
    any_slot_code_invalid = False
    for comp in components:
        id_text = _correct_slot_code(comp.get("id_text", "").strip())
        line_name = comp.get("line_name", "").strip()
        specification = comp.get("specification", "").strip()
        line1 = comp.get("line1", "").strip()
        line2 = comp.get("line2", "").strip()
        line3 = comp.get("line3", "").strip()
        line4 = comp.get("line4", "").strip()
        top_left_corner = _correct_slot_code(comp.get("top_left_corner", "").strip())
        # 线路名字段暂时不使用，强制清空
        top_right_corner = ""
        review_reason = comp.get("review_reason", "").strip()

        if api_provider != "doubao" and component_mapping:
            matched_key = None
            best_score = 0
            matched_mapping_key = comp.get("matched_mapping_key", "").strip()

            if matched_mapping_key and matched_mapping_key in component_mapping:
                matched_key = matched_mapping_key
            elif matched_mapping_key:
                for mapping_key in component_mapping:
                    if matched_mapping_key.strip().upper() == mapping_key.strip().upper():
                        matched_key = mapping_key
                        break

            if not matched_key:
                # 若 comp 上还没有 line1-line4（说明 fill_mapping_details 未匹配），尝试用 prefix_seed
                prefix_seed = matched_mapping_key if matched_mapping_key else ""
                if not prefix_seed:
                    for field in ("specification", "id_text", "line_name"):
                        cand = (comp.get(field, "") or "").strip()
                        if cand and len(cand) <= 5:
                            prefix_seed = cand
                            break
                if prefix_seed and len(prefix_seed) <= 5:
                    seed_upper = prefix_seed.strip().upper()
                    candidates = [mk for mk in component_mapping if mk.strip().upper().startswith(seed_upper)]
                    if len(candidates) == 1:
                        matched_key = candidates[0]
                    elif len(candidates) > 1:
                        comp_feature = (comp.get("feature", "") or comp.get("specification", "") or "").strip().upper()
                        best_candidate = None
                        for c in candidates:
                            entry_feature = component_mapping[c].get("feature", "").strip().upper()
                            if entry_feature and comp_feature and comp_feature in entry_feature:
                                best_candidate = c
                                break
                        matched_key = best_candidate or candidates[0]

            if not matched_key:
                all_texts = [id_text, line_name, specification, line1, line2, line3, line4]
                all_texts = [t.strip().upper() for t in all_texts if t and t.strip()]

                for mapping_key in component_mapping:
                    normalized_key = _normalize_component_text(mapping_key)
                    key_words = set(normalized_key.split())

                    score = 0
                    for text in all_texts:
                        normalized_text = _normalize_component_text(text)
                        text_words = set(normalized_text.split())

                        common_words = key_words & text_words
                        meaningful_words = {w for w in common_words if len(w) >= 3}
                        if meaningful_words:
                            score += len(meaningful_words) * 2

                        if normalized_text == normalized_key:
                            score += 10
                        elif _has_consecutive_match_simple(normalized_text, normalized_key):
                            score += 5

                        if id_text and text == id_text.upper():
                            score += 8

                        if specification and text == specification.upper():
                            score += 6

                    entry = component_mapping[mapping_key]
                    for field in ["line1", "line2", "line3", "line4"]:
                        field_value = entry.get(field, "").upper()
                        if field_value:
                            for text in all_texts:
                                normalized_text = _normalize_component_text(text)
                                if _has_consecutive_match_simple(normalized_text, field_value):
                                    score += 3

                    if score > best_score:
                        best_score = score
                        matched_key = mapping_key

            if matched_key:
                mapping_entry = component_mapping[matched_key]
                map_line1 = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
                map_line2 = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
                map_line3 = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
                map_line4 = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")

                current_match = re.search(r"(\d+A)", specification)
                if current_match:
                    actual_current = current_match.group(1)
                    map_line1 = re.sub(r"\d+A", actual_current, map_line1)
                    map_line3 = re.sub(r"\d+A", actual_current, map_line3)

                line1 = map_line1
                line2 = map_line2
                line3 = map_line3
                line4 = map_line4
                if not review_reason:
                    review_reason = f"已在元件映射表中找到匹配（文字信息：{matched_key}）"
            else:
                if not review_reason:
                    review_reason = "未匹配到"

        if specification and not line1:
            line1 = specification

        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
            top_left_corner = id_text

        # 仓号回退后仍无效（用于触发重试）
        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
            any_slot_code_invalid = True

        # 白底颜色标记：slot 级注解（默认'白底黑字'）总是追加到 review_reason 末尾（避免重复）
        if slot_annotation and not review_reason.endswith(('白底红字', '白底橘字', '白底黑字')):
            review_reason = (review_reason + '；' + slot_annotation) if review_reason else slot_annotation

        processed_components.append({
            "score": comp.get("confidence", 0.8),
            "bbox_px": [0, 0, 0, 0],
            "line1": line1,
            "line2": line2,
            "line3": line3,
            "line4": line4,
            "top_left_corner": top_left_corner,
            "top_right_corner": top_right_corner,
            "review_reason": review_reason,
            "id_text": id_text,
            "line_name": line_name,
            "specification": specification,
        })

    return processed_components, any_slot_code_invalid


def detect_single_slot(
    ctx: AppContext,
    job_id: str,
    roi_index: int,
    slot_index: int,
) -> dict:
    """检测单个仓位，返回 processed_components."""
    try:
        job_dir = resolve_job_dir_by_id(ctx, job_id)

        slot_summary_path = job_dir / "slot_yolo" / "slot_summary.json"
        if not slot_summary_path.exists():
            slot_summary_path = job_dir / "slot_yolo" / "corrected_slot_summary.json"
            if not slot_summary_path.exists():
                raise NotFoundError(message="仓位摘要不存在")

        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

        slot_crop_path = None
        for roi_entry in slot_summary.get("roi_results", []):
            if roi_entry.get("roi_index") == roi_index:
                for record in roi_entry.get("records", []):
                    if record.get("slot_index") == slot_index:
                        slot_crop_path = record.get("slot_crop_path")
                        break
                break

        if not slot_crop_path:
            raise NotFoundError(message="仓位裁剪图不存在")

        crop_abs_path = job_dir / slot_crop_path
        if not crop_abs_path.exists():
            raise NotFoundError(message="仓位裁剪图片不存在")

        api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()

        api_service = None
        try:
            api_service = _get_component_api_service(ctx.config, api_provider)
        except Exception as exc:
            return {
                "data": {
                    "status": "ok",
                    "roi_index": roi_index,
                    "slot_index": slot_index,
                    "components": [],
                    "error": f"API service initialization failed: {exc}",
                }
            }

        from app.services.component_mapping_loader import load_component_mapping

        mapping_path = Path(os.getenv("COMPONENT_MAPPING_PATH", "./config/元件映射表.md"))
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        component_mapping = load_component_mapping(mapping_path)

        slot_id = f"roi_{roi_index}_slot_{slot_index:03d}"
        logger.info(f"detect_single_slot 开始检测 {slot_id}, provider={api_provider}")

        if api_provider == "doubao":
            # 重试循环：仓号不符合 '#数字+字母' 格式时重新检测（最大 3 次）
            MAX_SLOT_RETRY = 3
            processed_components = []
            slot_annotation = ""
            any_invalid = False

            for retry_attempt in range(MAX_SLOT_RETRY + 1):
                if retry_attempt > 0:
                    logger.info(f"detect_single_slot 仓号无效，重试 {slot_id} (第 {retry_attempt}/{MAX_SLOT_RETRY} 次)")
                extra_hint = "请注意：该仓位右下角的'#+数字+字母'（如#3B、#12A）为该仓位的仓号，必须正确识别并填写到每个元件的 top_left_corner。" if retry_attempt > 0 else ""
                result = api_service.extract_components_from_image(
                    crop_abs_path, component_mapping=component_mapping, use_keys_only=True,
                    extra_hint=extra_hint,
                )
                if "error" in result:
                    logger.error(f"detect_single_slot 检测失败: {result['error']}")
                    if retry_attempt < MAX_SLOT_RETRY:
                        continue
                    return {
                        "data": {
                            "status": "ok",
                            "roi_index": roi_index,
                            "slot_index": slot_index,
                            "components": [],
                            "error": result["error"],
                        }
                    }

                slot_result = {"slot_id": slot_id, **result}
                filled = api_service.fill_mapping_details({slot_id: slot_result}, component_mapping)
                slot_result = filled.get(slot_id, slot_result)
                components = slot_result.get("components", [])
                slot_annotation = str(slot_result.get("slot_annotation", "") or "").strip()
                if not slot_annotation:
                    slot_annotation = '白底黑字'
                processed_components, any_invalid = _process_detected_components(
                    components, component_mapping, api_provider, slot_annotation
                )
                if not any_invalid:
                    break

            if any_invalid:
                logger.warning(f"detect_single_slot {slot_id} 重试 {MAX_SLOT_RETRY} 次后仓号仍无效，使用最终结果")
        else:
            result = api_service.extract_components_from_image(crop_abs_path, component_mapping)
            if "error" in result:
                return {
                    "data": {
                        "status": "ok",
                        "roi_index": roi_index,
                        "slot_index": slot_index,
                        "components": [],
                        "error": result["error"],
                    }
                }
            components = result.get("components", [])
            slot_annotation = ""
            processed_components, _ = _process_detected_components(components, component_mapping, api_provider, slot_annotation)

        logger.info(f"detect_single_slot 检测完成 {slot_id}, 共 {len(processed_components)} 个元件")

        return {
            "data": {
                "status": "ok",
                "roi_index": roi_index,
                "slot_index": slot_index,
                "components": processed_components,
                "slot_annotation": slot_annotation,
            }
        }

    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service detect_single_slot failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


async def detect_multiple_slots(
    ctx: AppContext,
    job_id: str,
    slots_to_detect: list,
    batch_size: int = 4,
) -> dict:
    """批量检测多个仓位（使用 ThreadPoolExecutor + asyncio），返回 results 列表."""
    if not slots_to_detect:
        return {"data": {"results": []}}

    try:
        job_dir = resolve_job_dir_by_id(ctx, job_id)

        slot_summary_path = job_dir / "slot_yolo" / "slot_summary.json"
        if not slot_summary_path.exists():
            slot_summary_path = job_dir / "slot_yolo" / "corrected_slot_summary.json"
            if not slot_summary_path.exists():
                raise NotFoundError(message="仓位摘要不存在")

        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

        slot_crop_map = {}
        for roi_entry in slot_summary.get("roi_results", []):
            roi_idx = roi_entry.get("roi_index", 0)
            for record in roi_entry.get("records", []):
                slot_idx = record.get("slot_index", 0)
                crop_path = record.get("slot_crop_path", "")
                if crop_path:
                    slot_crop_map[f"{roi_idx}_{slot_idx}"] = crop_path

        api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
        api_service = _get_component_api_service(ctx.config, api_provider)

        from app.services.component_mapping_loader import load_component_mapping

        mapping_path = Path(os.getenv("COMPONENT_MAPPING_PATH", "./config/元件映射表.md"))
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        component_mapping = load_component_mapping(mapping_path)

        def detect_one_sync(slot_info):
            roi_idx = slot_info["roi_index"]
            slot_idx = slot_info["slot_index"]
            slot_key = f"{roi_idx}_{slot_idx}"

            crop_rel_path = slot_crop_map.get(slot_key, "")
            if not crop_rel_path:
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": "仓位裁剪图不存在",
                    "components": [],
                }

            crop_abs_path = job_dir / crop_rel_path
            if not crop_abs_path.exists():
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": "仓位裁剪图片不存在",
                    "components": [],
                }

            slot_id = f"roi_{roi_idx}_slot_{slot_idx:03d}"
            logger.info(f"detect_multiple_slots 检测 {slot_id}, provider={api_provider}")

            try:
                if api_provider == "doubao":
                    # 重试循环：仓号不符合 '#数字+字母' 格式时重新检测（最大 3 次）
                    MAX_SLOT_RETRY = 3
                    for retry_attempt in range(MAX_SLOT_RETRY + 1):
                        if retry_attempt > 0:
                            logger.info(f"detect_multiple_slots 仓号无效，重试 {slot_id} (第 {retry_attempt}/{MAX_SLOT_RETRY} 次)")
                        extra_hint = "请注意：该仓位右下角的'#+数字+字母'（如#3B、#12A）为该仓位的仓号，必须正确识别并填写到每个元件的 top_left_corner。" if retry_attempt > 0 else ""
                        result = api_service.extract_components_from_image(
                            crop_abs_path, component_mapping=component_mapping, use_keys_only=True,
                            extra_hint=extra_hint,
                        )
                        if "error" in result:
                            if retry_attempt < MAX_SLOT_RETRY:
                                continue
                            return {
                                "roi_index": roi_idx,
                                "slot_index": slot_idx,
                                "error": result["error"],
                                "components": [],
                            }

                        slot_result = {"slot_id": slot_id, **result}
                        filled = api_service.fill_mapping_details({slot_id: slot_result}, component_mapping)
                        slot_result = filled.get(slot_id, slot_result)
                        components = slot_result.get("components", [])

                        # 仓号校正：修正数字与字母混淆
                        for comp in components:
                            if comp.get("top_left_corner"):
                                comp["top_left_corner"] = _correct_slot_code(comp["top_left_corner"])
                            if comp.get("id_text"):
                                comp["id_text"] = _correct_slot_code(comp["id_text"])

                        # top_left_corner 回退为 id_text + 校验是否仍无效
                        any_invalid = False
                        for comp in components:
                            tlc = comp.get("top_left_corner", "").strip()
                            if not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc):
                                comp["top_left_corner"] = comp.get("id_text", "")
                            tlc = comp.get("top_left_corner", "").strip()
                            if not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc):
                                any_invalid = True

                        if not any_invalid:
                            break

                    if any_invalid:
                        logger.warning(f"detect_multiple_slots {slot_id} 重试 {MAX_SLOT_RETRY} 次后仓号仍无效，使用最终结果")

                    slot_annotation = str(slot_result.get("slot_annotation", "") or "").strip()
                    if not slot_annotation:
                        slot_annotation = '白底黑字'
                else:
                    result = api_service.extract_components_from_image(crop_abs_path, component_mapping)
                    if "error" in result:
                        return {
                            "roi_index": roi_idx,
                            "slot_index": slot_idx,
                            "error": result["error"],
                            "components": [],
                        }
                    components = result.get("components", [])
                    slot_annotation = '白底黑字'

                    # 仓号校正
                    for comp in components:
                        if comp.get("top_left_corner"):
                            comp["top_left_corner"] = _correct_slot_code(comp["top_left_corner"])
                        if comp.get("id_text"):
                            comp["id_text"] = _correct_slot_code(comp["id_text"])

                    # top_left_corner 回退为 id_text
                    for comp in components:
                        tlc = comp.get("top_left_corner", "").strip()
                        if not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc):
                            comp["top_left_corner"] = comp.get("id_text", "")

                # 白底颜色标记：slot 级注解（默认'白底黑字'）总是追加到每个元件的 review_reason 末尾（避免重复）
                if slot_annotation:
                    for comp in components:
                        reason = comp.get("review_reason", "") or ""
                        if not reason.endswith(('白底红字', '白底橘字', '白底黑字')):
                            comp["review_reason"] = (reason + '；' + slot_annotation) if reason else slot_annotation

                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "slot_id": slot_id,
                    "components": components,
                    "slot_annotation": slot_annotation,
                }
            except Exception as e:
                logger.error(f"detect_multiple_slots 检测 {slot_id} 异常: {e}")
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": str(e),
                    "components": [],
                }

        total_slots = len(slots_to_detect)
        logger.info(f"detect_multiple_slots 开始并行检测: 共 {total_slots} 个仓位")

        loop = asyncio.get_event_loop()
        with ThreadPoolExecutor(max_workers=min(batch_size, total_slots)) as executor:
            futures = [loop.run_in_executor(executor, detect_one_sync, s) for s in slots_to_detect]
            all_results = await asyncio.gather(*futures)

        success_count = sum(1 for r in all_results if not r.get("error"))
        logger.info(f"detect_multiple_slots 并行检测完成: 共 {total_slots} 个仓位，成功 {success_count}/{total_slots}")

        return {"data": {"results": all_results}}

    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service detect_multiple_slots failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


def create_job(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
) -> dict:
    """创建新任务（上传 PDF），返回前端展示格式的任务数据."""
    page_count = validate_pdf(payload)

    try:
        employee_id = sanitize_token(employee_id, "employee")
        if not payload:
            raise BadRequestError(message="上传的 PDF 为空")

        job_id = ctx.build_job_id()
        created_at = datetime.now()
        root = ctx.job_root(employee_id, created_at.isoformat(), job_id)

        for key in ctx.dirs.values():
            ensure_dir(root / key)

        source_pdf_name = sanitize_token(filename.rsplit(".", 1)[0], "source") + ".pdf"
        source_pdf_path = root / ctx.dirs["input"] / ctx.config["storage"]["source_pdf_name"]
        source_pdf_path.write_bytes(payload)

        repo_create_job(
            ctx,
            job_id=job_id,
            employee_id=employee_id,
            source_pdf_name=source_pdf_name,
            source_pdf_path=str(source_pdf_path),
            page_count=page_count,
            project_number=project_number,
            cabinet_name=cabinet_name,
        )
        row = get_job(ctx, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")
        return {"data": _format_job_view(row)}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service create_job failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def upload_pdf(ctx: AppContext, job_id: str, content: bytes) -> dict:
    """上传 PDF 到已有任务."""
    try:
        row = get_job(ctx, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        job_dir = resolve_job_dir(Path(ctx.storage_root), row)
        file_path = job_dir / "input" / "source.pdf"
        file_path.parent.mkdir(parents=True, exist_ok=True)

        file_path.write_bytes(content)

        from app.repositories import update_job

        update_job(ctx, job_id, status="uploaded", source_pdf_path=str(file_path))

        return {"data": {"job_id": job_id, "status": "uploaded", "file_path": str(file_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service upload_pdf failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_artifact_path(ctx: AppContext, job_id: str, artifact_type: str, filename: str) -> Path:
    """获取任务产物文件路径，不存在时抛出 NotFoundError."""
    try:
        row = get_job(ctx, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        job_dir = resolve_job_dir(Path(ctx.storage_root), row)
        file_path = job_dir / artifact_type / filename

        if not file_path.exists():
            raise NotFoundError(message="Artifact not found")

        return file_path
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_artifact_path failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def ensure_job_exists(ctx: AppContext, job_id: str) -> None:
    """确保任务存在，不存在则抛出 NotFoundError."""
    row = get_job(ctx, job_id)
    if not row:
        raise NotFoundError(message="任务不存在")


def save_component_review(ctx: AppContext, job_id: str, rois: list) -> dict:
    """保存元件审核结果，写入 corrected_component_summary.json 并生成 Excel."""
    try:
        row = get_job(ctx, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        employee_id = row["employee_id"]
        component_path = row.get("component_summary_path")
        slot_path = row.get("slot_summary_path")
        created_at = row.get("created_at")

        job_root = ctx.job_root(employee_id, created_at, job_id)
        component_summary_dir = job_root / "component_yolo"

        if component_path:
            comp_path = Path(component_path)
            if not comp_path.is_absolute():
                comp_path = component_summary_dir / "component_summary.json"
        else:
            comp_path = component_summary_dir / "component_summary.json"

        if comp_path.exists():
            with open(comp_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)
        else:
            component_summary = {}

        component_summary["roi_results"] = []

        for roi_entry in rois:
            roi_id = roi_entry.get("roi_id", "")
            roi_index = roi_entry.get("roi_index", 0)
            roi_png_path = roi_entry.get("roi_png_path", "")

            slot_results = []
            for slot in roi_entry.get("slots", []):
                slot_id = slot.get("slot_id", "")
                slot_index = slot.get("slot_index", 0)

                detections = []
                for comp in slot.get("components", []):
                    # 剔除未匹配到的元件，不写入 Excel 和更新后的数据文件
                    review_reason = comp.get("review_reason", "")
                    if "未匹配到" in review_reason:
                        continue
                    detections.append({
                        "detection_id": comp.get("detection_id", f"{slot_id}_det_{len(detections):03d}"),
                        "bbox_2d": comp.get("bbox_2d", [0.0, 0.0, 0.0, 0.0]),
                        "bbox_px": comp.get("bbox_px", [0, 0, 0, 0]),
                        "score": comp.get("score", 1.0),
                        "id_text": comp.get("id_text", ""),
                        "line_name": comp.get("line_name", ""),
                        "description": comp.get("description", ""),
                        "specification": comp.get("specification", ""),
                        "line1": comp.get("line1", ""),
                        "line2": comp.get("line2", ""),
                        "line3": comp.get("line3", ""),
                        "line4": comp.get("line4", ""),
                        "top_left_corner": comp.get("top_left_corner", ""),
                        "top_right_corner": comp.get("top_right_corner", ""),
                        "review_reason": comp.get("review_reason", ""),
                    })

                slot_results.append({
                    "slot_id": slot_id,
                    "slot_index": slot_index,
                    "component_count": len(detections),
                    "detections": detections,
                })

            component_summary["roi_results"].append({
                "roi_id": roi_id,
                "roi_index": roi_index,
                "roi_png_path": roi_png_path,
                "slot_results": slot_results,
            })

        component_summary_dir.mkdir(parents=True, exist_ok=True)
        corrected_path = component_summary_dir / "corrected_component_summary.json"
        with open(corrected_path, "w", encoding="utf-8") as f:
            json.dump(component_summary, f, ensure_ascii=False, indent=2)

        slot_summary = {}
        slot_summary_dir = job_root / "slot_yolo"
        if slot_path:
            slot_summary_path = Path(slot_path)
            if not slot_summary_path.is_absolute():
                slot_summary_path = slot_summary_dir / "slot_summary.json"
        else:
            slot_summary_path = slot_summary_dir / "slot_summary.json"

        if slot_summary_path.exists():
            with open(slot_summary_path, "r", encoding="utf-8") as f:
                slot_summary = json.load(f)
        else:
            corrected_slot_path = slot_summary_dir / "corrected_slot_summary.json"
            if corrected_slot_path.exists():
                with open(corrected_slot_path, "r", encoding="utf-8") as f:
                    slot_summary = json.load(f)

        from app.services.pipeline_service import generate_excel

        generate_excel(ctx, row, job_root / "manifest.json", slot_summary, component_summary)

        from app.repositories import update_job

        update_job(ctx, job_id, status="completed", component_summary_path=str(corrected_path))

        return {"data": {"status": "ok", "job_id": job_id, "corrected_path": str(corrected_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service save_component_review failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")
