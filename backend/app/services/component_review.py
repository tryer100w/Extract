"""元件审核模块。

承载从 job_service 中拆出的元件审核相关职责：
- 审核数据组装：get_component_review_data / save_component_review
- 检测结果处理：_process_detected_components / _extract_english_simple / _has_consecutive_match_simple

依赖方向：本模块 → component_match / excel_export / core / repositories（单向，不反向依赖 job_service）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.repositories import get_job, update_job
from app.services.component_match import (
    _normalize_component_text,
    _correct_slot_code,
    resolve_job_dir_by_id,
    read_component_summary,
    read_slot_summary,
    read_slot_crop_map,
    read_slot_bbox_map,
)
from app.services.excel_export import generate_excel

logger = get_logger(__name__)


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
                        matched_key = candidates[0]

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


def save_component_review(ctx: AppContext, job_id: str, rois: list) -> dict:
    """保存元件审核结果，写入 corrected_component_summary.json 并生成 Excel."""
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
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

        generate_excel(ctx, row, job_root / "manifest.json", slot_summary, component_summary)

        with ctx.session() as session:
            update_job(session, job_id, status="completed", component_summary_path=str(corrected_path))

        return {"data": {"status": "ok", "job_id": job_id, "corrected_path": str(corrected_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service save_component_review failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")
