"""Pipeline service - business logic for pipeline processing."""
from __future__ import annotations

import json
import os
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from app.core.logger import get_logger
from ..core.config import resolve_config_path

logger = get_logger(__name__)
from ..core.utils import ensure_dir, read_json, write_json
from ..core.context import (
    AppContext,
    contract_artifact_paths,
    contract_job_meta,
    artifact_relpath,
)
from ..models.database import PIPELINE_SCHEMA_VERSION
from ..repositories import get_job, update_job


def _resolve_inference_device(preferred: str | None = None) -> str:
    """Resolve inference device for YOLO/OCR models.

    Priority: explicit arg > FORCE_CPU env > torch.cuda availability > cpu.
    """
    if preferred:
        return str(preferred).lower()
    if str(os.getenv("FORCE_CPU", "")).lower() in {"1", "true", "yes", "on"}:
        return "cpu"
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda:0"
    except Exception:
        pass
    return "cpu"


# 同义词映射表，用于文本归一化
_SYNONYM_MAP = {
    '三极': '三相',
    '四极': '四相',
    'TPN': '三相',
    'POLE': '相',
}


def _extract_english(s: str) -> str:
    """提取字符串中的连续英文字母，忽略中文、数字、空格等。"""
    return ''.join(re.findall(r'[A-Z]+', s.upper()))


def _normalize_component_text(text: str) -> str:
    """归一化文本：转大写、替换同义词。"""
    result = text.strip().upper()
    for old, new in _SYNONYM_MAP.items():
        result = result.replace(old.upper(), new.upper())
    return result


def _has_consecutive_match(s1: str, s2: str, min_len: int = 2) -> bool:
    """检查是否存在至少min_len个连续英文字母相同（忽略中文、数字、空格）。"""
    eng1 = _extract_english(s1)
    eng2 = _extract_english(s2)
    if len(eng1) < min_len or len(eng2) < min_len:
        return False
    for i in range(len(eng1) - min_len + 1):
        if eng1[i:i + min_len] in eng2:
            return True
    return False


def _validate_llm_mapping_match(
    llm_key: str,
    component_mapping: dict,
    all_texts: list,
    id_text: str = '',
    specification: str = '',
) -> tuple:
    """验证 LLM 返回的匹配键是否合理。

    Returns:
        tuple: (is_valid: bool, validated_key: str or None, score: int, reason: str)
    """
    if not llm_key or llm_key not in component_mapping:
        # 尝试模糊匹配映射表中的键
        normalized_llm_key = llm_key.strip().upper().replace("  ", " ").replace("\t", " ")
        for mapping_key in component_mapping:
            normalized_map_key = mapping_key.strip().upper().replace("  ", " ").replace("\t", " ")
            if normalized_llm_key == normalized_map_key:
                llm_key = mapping_key
                break
        else:
            return False, None, 0, "LLM返回的matched_mapping_key在映射表中找不到"

    # 验证：计算匹配分数
    normalized_key = _normalize_component_text(llm_key)
    key_words = set(normalized_key.split())

    # 收集所有有意义的公共词匹配（用于最终验证）
    all_meaningful_words = set()
    
    score = 0
    for text in all_texts:
        if not text:
            continue
        normalized_text = _normalize_component_text(text)
        text_words = set(normalized_text.split())

        # 公共词匹配
        common_words = key_words & text_words
        meaningful_words = {w for w in common_words if len(w) >= 3}
        if meaningful_words:
            score += len(meaningful_words) * 2
            all_meaningful_words.update(meaningful_words)

        # 连续字母匹配
        if _has_consecutive_match(normalized_text, normalized_key):
            score += 5

        # 精确字段匹配
        if id_text and text == id_text.upper():
            score += 8
        if specification and text == specification.upper():
            score += 6

    # 验证映射表字段值与识别文本的匹配度
    entry = component_mapping[llm_key]
    for field in ['line1', 'line2', 'line3', 'line4']:
        field_value = entry.get(field, '').upper()
        if field_value and field_value not in ('NULL', '无', ''):
            for text in all_texts:
                if text and _has_consecutive_match(_normalize_component_text(text), field_value):
                    score += 3

    # 验证规则0：电流电压数值兼容性检查（最高优先级）
    # 如果识别文本包含电流电压数值，而映射条目也包含，则必须有交集
    all_text_numbers = set()
    for text in all_texts:
        if text:
            all_text_numbers.update(re.findall(r'\d+[AV]', text.upper()))
    key_numbers = set(re.findall(r'\d+[AV]', llm_key.upper()))
    
    # 如果两边都有数字但没有交集，则不匹配
    if all_text_numbers and key_numbers and not (all_text_numbers & key_numbers):
        return False, None, score, (
            f"验证失败：电流电压数值不匹配 "
            f"(识别文本中的数值={all_text_numbers}, 映射条目中的数值={key_numbers})"
        )

    # 验证规则1：必须有至少一个完整单词匹配（长度>=3）
    has_word_match = len(all_meaningful_words) > 0

    # 验证规则2：检查是否有电流电压数字匹配
    has_number_match = bool(all_text_numbers & key_numbers)

    # 验证规则3：检查是否有连续3个字母以上的匹配（更严格）
    has_strong_consecutive_match = False
    for text in all_texts:
        if not text:
            continue
        eng_text = _extract_english(text)
        eng_key = _extract_english(llm_key)
        if len(eng_text) >= 3 and len(eng_key) >= 3:
            if _has_consecutive_match(text, llm_key, min_len=3):
                has_strong_consecutive_match = True
                break

    # 最终验证：
    # 至少满足以下条件之一：
    # 1. 有完整单词匹配 AND (有数字匹配 或 有强连续匹配)
    # 2. 有精确字段匹配（score中已包含 +8 或 +6）
    has_exact_match = any(
        (id_text and text == id_text.upper()) or 
        (specification and text == specification.upper())
        for text in all_texts
    )
    
    is_valid = (
        (has_word_match and (has_number_match or has_strong_consecutive_match)) or
        has_exact_match
    )

    if not is_valid:
        return False, None, score, (
            f"验证失败：识别文本与映射条目'{llm_key}'无有效匹配 "
            f"(单词匹配={has_word_match}, 数字匹配={has_number_match}, "
            f"强连续匹配={has_strong_consecutive_match}, 精确匹配={has_exact_match}, score={score})"
        )

    # 分数阈值检查
    if score < 6:
        return False, None, score, f"验证失败：匹配分数过低（score={score}）"

    return True, llm_key, score, "验证通过"


def _find_best_mapping_match(
    component_mapping: dict,
    all_texts: list,
    id_text: str = '',
    specification: str = '',
) -> tuple:
    """在映射表中查找最佳匹配。

    Returns:
        tuple: (matched_key: str or None, best_score: int)
    """
    if not component_mapping or not all_texts:
        return None, 0

    best_key = None
    best_score = 0

    for mapping_key in component_mapping:
        normalized_key = _normalize_component_text(mapping_key)
        key_words = set(normalized_key.split())

        # 收集有意义的公共词
        all_meaningful_words = set()
        score = 0
        
        for text in all_texts:
            if not text:
                continue
            normalized_text = _normalize_component_text(text)
            text_words = set(normalized_text.split())

            common_words = key_words & text_words
            meaningful_words = {w for w in common_words if len(w) >= 3}
            if meaningful_words:
                score += len(meaningful_words) * 2
                all_meaningful_words.update(meaningful_words)

            if _has_consecutive_match(normalized_text, normalized_key):
                score += 5

            if id_text and text == id_text.upper():
                score += 8
            if specification and text == specification.upper():
                score += 6

        # 验证映射表字段值与识别文本的匹配度
        entry = component_mapping[mapping_key]
        for field in ['line1', 'line2', 'line3', 'line4']:
            field_value = entry.get(field, '').upper()
            if field_value and field_value not in ('NULL', '无', ''):
                for text in all_texts:
                    if text and _has_consecutive_match(_normalize_component_text(text), field_value):
                        score += 3

        # 验证规则0：电流电压数值兼容性检查（最高优先级）
        all_text_numbers = set()
        for text in all_texts:
            if text:
                all_text_numbers.update(re.findall(r'\d+[AV]', text.upper()))
        key_numbers = set(re.findall(r'\d+[AV]', mapping_key.upper()))
        
        # 如果两边都有数字但没有交集，则跳过此映射条目
        if all_text_numbers and key_numbers and not (all_text_numbers & key_numbers):
            continue

        # 严格验证规则
        has_word_match = len(all_meaningful_words) > 0
        has_number_match = bool(all_text_numbers & key_numbers)

        # 检查强连续匹配（3个字母以上）
        has_strong_consecutive_match = False
        for text in all_texts:
            if not text:
                continue
            eng_text = _extract_english(text)
            eng_key = _extract_english(mapping_key)
            if len(eng_text) >= 3 and len(eng_key) >= 3:
                if _has_consecutive_match(text, mapping_key, min_len=3):
                    has_strong_consecutive_match = True
                    break

        # 检查精确匹配
        has_exact_match = any(
            (id_text and text == id_text.upper()) or 
            (specification and text == specification.upper())
            for text in all_texts
        )

        # 最终验证条件
        is_valid = (
            (has_word_match and (has_number_match or has_strong_consecutive_match)) or
            has_exact_match
        )

        if is_valid and score > best_score and score >= 6:
            best_score = score
            best_key = mapping_key

    return best_key, best_score


def process_job_pipeline(ctx: AppContext, job_id: str) -> None:
    """Process a job through the pipeline.

    Resumes from current status. If the job is in `waiting_slot_review` or
    `waiting_component_review`, the pipeline picks up from the saved slot
    summary and runs component / OCR / Excel without re-running YOLO.
    """
    job_row = get_job(ctx, job_id)
    if job_row is None:
        return

    current_status = job_row.get("status", "")

    # 如果之前的任务仍在进行中，则拒绝重新进入
    in_flight_prefixes = ("processing_", "uploaded", "annotating", "queued")
    if current_status.startswith(in_flight_prefixes):
        logger.info(f"pipeline {job_id} already in-flight (status={current_status}); skipping")
        return

    try:
        # 仅在新状态开始时标记为 processing_export
        if current_status not in ("waiting_slot_review", "waiting_component_review", "completed"):
            update_job(ctx, job_id, status="processing_export", error_message=None)

        from ..services.roi_service import export_rois_and_manifest
        manifest_path = export_rois_and_manifest(ctx, job_row)
        job_row = get_job(ctx, job_id)
        if job_row is None:
            return
        if job_row.get("pipeline_mode", "real") == "mock":
            run_mock_pipeline(ctx, job_row, manifest_path)
        else:
            run_real_pipeline(ctx, job_row, manifest_path)
    except Exception as exc:
        tb = traceback.format_exc()
        logger.error(tb)
        update_job(ctx, job_id, status="failed")


def run_mock_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Run mock pipeline for testing."""
    mock_delay = max(0, int(ctx.config["pipeline"]["mock_delay_ms"])) / 1000.0
    from .mock_data_service import build_enhanced_mock_pipeline_contract
    pipeline_payload = build_enhanced_mock_pipeline_contract(ctx, job_row, manifest_path)
    pipeline_cfg = ctx.config["pipeline"]

    update_job(ctx, job_row["job_id"], status="processing_slot_yolo", error_message=None)
    time.sleep(mock_delay)
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / pipeline_cfg["slot_summary_filename"]
    write_json(slot_summary_path, pipeline_payload["slot_summary"])

    update_job(ctx, job_row["job_id"], status="processing_component_yolo", slot_summary_path=str(slot_summary_path))
    time.sleep(mock_delay)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / pipeline_cfg["component_summary_filename"]
    write_json(component_summary_path, pipeline_payload["component_summary"])

    update_job(ctx, job_row["job_id"], status="processing_ocr", component_summary_path=str(component_summary_path))
    time.sleep(mock_delay)
    ocr_summary_path = ctx.artifact_dir(job_row, "ocr") / pipeline_cfg["ocr_summary_filename"]
    write_json(ocr_summary_path, pipeline_payload["ocr_summary"])

    update_job(ctx, job_row["job_id"], status="processing_excel", ocr_summary_path=str(ocr_summary_path))
    time.sleep(mock_delay)
    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / pipeline_cfg["excel_filename"]
    pipeline_result_path = excel_dir / pipeline_cfg["pipeline_result_filename"]
    
    from ..core.utils import write_simple_xlsx
    write_simple_xlsx(excel_path, pipeline_payload["excel_rows"])
    write_json(pipeline_result_path, pipeline_payload["pipeline_result"])

    update_job(
        ctx,
        job_row["job_id"],
        status="completed",
        excel_path=str(excel_path),
        error_message=None,
    )


def build_mock_pipeline_contract(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build mock pipeline contract for testing."""
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    job_meta = contract_job_meta(job_row)
    source_manifest_path = artifact_relpath(ctx, job_row, manifest_path)
    roi_entries = manifest_payload.get("rois") or []

    slot_roi_results = []
    component_roi_results = []
    ocr_roi_results = []
    pipeline_roi_results = []
    excel_rows = []

    for roi_position, roi in enumerate(roi_entries, start=1):
        page_index = int(roi["page_index"])
        roi_index = int(roi["roi_index"])
        roi_id = str(roi["roi_id"])
        roi_png_path = str(roi["roi_png_path"])
        image_name = Path(roi_png_path).name
        slot_count = 2 + ((roi_index + page_index) % 2)

        slot_records = []
        component_slot_results = []
        ocr_slot_results = []
        pipeline_slot_results = []

        for slot_index in range(1, slot_count + 1):
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            component_id = roi_position * 100 + slot_index
            recognized_code = f"#{page_index + 1}{roi_index}{chr(64 + min(slot_index, 26))}"
            matched_name = f"MOCK-COMP-{page_index + 1}-{roi_index}-{slot_index}"

            if slot_index == 1:
                slot_category = "correct"
                confidence = round(0.9 - roi_position * 0.03, 4)
            else:
                slot_category = "error"
                confidence = 0.0

            slot_records.append({
                "slot_index": slot_index,
                "bbox": {"x0": 32 + (slot_index - 1) * 172, "y0": 28, "x1": 164 + (slot_index - 1) * 172, "y1": 226},
                "slot_category": slot_category,
                "ocr_status": "ok" if slot_category == "correct" else "rejected",
                "recognized_code": recognized_code if slot_category == "correct" else "",
                "confidence": confidence,
                "status": slot_category,
                "failure_reason": "" if slot_category == "correct" else "ocr_no_valid_id",
                "component_count": 2 + slot_index,
                "classification_reasons": f"mock_slot_{slot_category}",
            })

            component_slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "component_count": 2 + slot_index,
                "detections": [
                    {
                        "detection_id": f"{slot_id}_det_001",
                        "bbox_2d": [32.0, 28.0, 70.0, 52.0],
                        "bbox_px": [32, 28, 70, 52],
                        "score": 0.9821,
                    },
                    {
                        "detection_id": f"{slot_id}_det_002",
                        "bbox_2d": [86.0, 58.0, 154.0, 170.0],
                        "bbox_px": [86, 58, 154, 170],
                        "score": 0.9413,
                    },
                ],
            })

            ocr_slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "ocr_status": "ok" if slot_category == "correct" else "rejected",
                "recognized_code": recognized_code if slot_category == "correct" else "",
                "matched_name": matched_name if slot_category == "correct" else "",
                "confidence": confidence,
                "review_required": slot_category != "correct",
            })

            pipeline_slot_results.append({
                "status": "success",
                "image_path": roi_png_path,
                "slot_id": slot_id,
                "total_components": 2 + slot_index,
                "results": [],
            })

            if slot_category == "correct":
                excel_rows.append({
                    "employee_id": job_row["employee_id"],
                    "job_id": job_row["job_id"],
                    "roi_id": roi_id,
                    "page_index": page_index + 1,
                    "slot_index": slot_index,
                    "recognized_code": recognized_code,
                    "matched_name": matched_name,
                    "confidence": confidence,
                    "status": "selected",
                    "component_count": 2 + slot_index,
                    "source_manifest": source_manifest_path,
                })

        slot_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "image_name": image_name,
            "candidate_count_raw": slot_count + 1,
            "candidate_count_final": slot_count,
            "slot_like_count": slot_count,
            "correct_count": sum(1 for r in slot_records if r["slot_category"] == "correct"),
            "cantake_count": 0,
            "error_count": sum(1 for r in slot_records if r["slot_category"] == "error"),
            "recognized_count": sum(1 for r in slot_records if r["slot_category"] == "correct"),
            "failed_count": sum(1 for r in slot_records if r["slot_category"] == "error"),
            "debug_path": None,
            "records": slot_records,
        })

        component_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "slot_results": component_slot_results,
        })

        ocr_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "roi_png_path": roi_png_path,
            "slot_results": ocr_slot_results,
        })

        pipeline_roi_results.append({
            "roi_id": roi_id,
            "page_index": page_index,
            "page_number": int(roi["page_number"]),
            "roi_index": roi_index,
            "image_path": roi_png_path,
            "slot_results": pipeline_slot_results,
        })

    total_slots = sum(len(r["records"]) for r in slot_roi_results)
    recognized_slots = sum(r["recognized_count"] for r in slot_roi_results)
    review_slots = sum(r["error_count"] for r in slot_roi_results)

    return {
        "slot_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "slot_summary",
            "stage": "slot_yolo",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "recognized_count": recognized_slots,
                "review_count": review_slots,
                "failed_count": total_slots - recognized_slots,
            },
            "roi_results": slot_roi_results,
        },
        "component_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "detection_count_total": sum(len(s["detections"]) for r in component_roi_results for s in r["slot_results"]),
            },
            "roi_results": component_roi_results,
        },
        "ocr_summary": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "ocr_summary",
            "stage": "ocr_context_binding",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "selected_count": recognized_slots,
                "review_required_count": review_slots,
            },
            "roi_results": ocr_roi_results,
        },
        "pipeline_result": {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "pipeline_result",
            "job": job_meta,
            "source_manifest_path": source_manifest_path,
            "summary": {
                "roi_count": len(roi_entries),
                "slot_count_total": total_slots,
                "exported_count": len(excel_rows),
                "review_required_count": review_slots,
            },
            "export": {
                "exported_count": len(excel_rows),
                "manual_review_messages": [],
                "output_file": artifact_paths["excel_path"],
            },
            "roi_results": pipeline_roi_results,
        },
        "excel_rows": excel_rows,
    }


def run_real_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Run real pipeline with actual models."""
    current_status = job_row.get("status", "")
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]

    if current_status not in ("waiting_component_review", "completed"):
        update_job(ctx, job_row["job_id"], status="processing_slot_yolo", error_message=None)
        slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
        write_json(slot_summary_path, slot_summary)
        
        slot_backend_error = slot_summary.get("slot_backend_error") or (slot_summary.get("notes") and any("model" in note.lower() or "backend" in note.lower() for note in slot_summary["notes"]))
        
        if slot_backend_error:
            generate_demo_excel(ctx, job_row, manifest_path)
            update_job(
                ctx,
                job_row["job_id"],
                status="pending_slot_detection",
                manifest_path=str(manifest_path),
                slot_summary_path=str(slot_summary_path),
                error_message="Slot detection skipped: YOLO model not available. Using demo data for Excel export.",
            )
            return
        
        update_job(
            ctx,
            job_row["job_id"],
            status="waiting_slot_review",
            manifest_path=str(manifest_path),
            slot_summary_path=str(slot_summary_path),
            error_message=None,
        )
        return
    
    import json
    slot_summary_path = ctx.artifact_dir(job_row, "slot_yolo") / ctx.config["pipeline"]["slot_summary_filename"]
    
    if current_status == "waiting_component_review":
        if not slot_summary_path.exists():
            slot_summary = run_real_slot_pipeline(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
        
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

        update_job(
            ctx,
            job_row["job_id"],
            status="processing_component_yolo",
            manifest_path=str(manifest_path),
            slot_summary_path=str(slot_summary_path),
            error_message=None,
        )
    else:
        if not slot_summary_path.exists():
            slot_summary = _build_slot_summary_from_db(ctx, job_row, manifest_path)
            write_json(slot_summary_path, slot_summary)
        
        with open(slot_summary_path, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    component_summary = run_real_component_pipeline(ctx, job_row, manifest_path, slot_summary)
    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    write_json(component_summary_path, component_summary)

    update_job(
        ctx,
        job_row["job_id"],
        status="processing_excel",
        component_summary_path=str(component_summary_path),
        error_message=None,
    )

    ocr_summary_path = ctx.artifact_dir(job_row, "ocr") / ctx.config["pipeline"]["ocr_summary_filename"]
    write_json(ocr_summary_path, {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "ocr_summary",
        "stage": "ocr",
        "notes": ["OCR skipped: Using MiniMax M3 for component extraction directly"],
        "roi_results": [],
    })

    generate_excel(ctx, job_row, manifest_path, slot_summary, component_summary)

    excel_path = ctx.artifact_dir(job_row, "excel") / ctx.config["pipeline"]["excel_filename"]

    update_job(
        ctx,
        job_row["job_id"],
        status="completed",
        component_summary_path=str(component_summary_path),
        ocr_summary_path=str(ocr_summary_path),
        excel_path=str(excel_path),
        error_message=None,
    )


def _get_component_api_service(config: dict, api_provider: str):
    """根据配置创建元件检测API服务."""
    from .minimax_api_service import create_minimax_service
    from .doubao_api_service import create_doubao_service

    if api_provider == "minimax":
        return create_minimax_service(config)
    else:
        return create_doubao_service(config)


def _detect_single_slot(api_service, crop_path: Path, component_mapping: dict, slot_id: str) -> dict:
    """辅助函数：检测单个仓位的元件（用于并行处理）."""
    result = api_service.extract_components_from_image(
        crop_path, component_mapping=component_mapping, use_keys_only=True
    )
    return {"slot_id": slot_id, **result}


def run_real_component_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict) -> dict[str, Any]:
    """Run component detection pipeline using Doubao Seed 1.6 Vision (default) or MiniMax M3."""
    from .component_mapping_loader import load_component_mapping

    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)

    roi_results = []
    runtime_notes = []
    component_backend_error = None

    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]
    
    api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
    logger.info(f"[{api_provider.upper()}] Starting component detection pipeline for job: {job_row['job_id']}")

    component_mapping = {}
    try:
        mapping_path = Path(ctx.config.get("pipeline", {}).get("component_mapping_path", "config/元件映射表.md"))
        logger.info(f"Mapping Component mapping config path: {mapping_path}")
        if not mapping_path.is_absolute():
            mapping_path = ctx.base_dir / mapping_path
        logger.info(f"Mapping Component mapping absolute path: {mapping_path}")
        logger.info(f"Mapping Component mapping path exists: {mapping_path.exists()}")
        component_mapping = load_component_mapping(mapping_path)
        logger.info(f"Mapping Loaded {len(component_mapping)} component mapping entries")
        runtime_notes.append(f"Loaded {len(component_mapping)} component mapping entries")
        if component_mapping:
            first_entry = list(component_mapping.keys())[0]
            logger.info(f"Mapping First mapping entry: {first_entry}")
    except Exception as exc:
        logger.error(f"Mapping Failed to load component mapping: {exc}")
        runtime_notes.append(f"Failed to load component mapping: {exc}")

    try:
        logger.info(f"[{api_provider.upper()}] Creating API service...")
        api_service = _get_component_api_service(ctx.config, api_provider)
        logger.info(f"[{api_provider.upper()}] API service created successfully")
        runtime_notes.append(f"Using {api_provider} for component extraction")
    except Exception as exc:
        component_backend_error = f"{api_provider} service initialization failed: {exc}"
        logger.error(f"[{api_provider.upper()}] Error: {component_backend_error}")
        runtime_notes.append(component_backend_error)
        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": contract_job_meta(job_row),
            "source_manifest_path": str(manifest_path),
            "summary": {
                "roi_count": 0,
                "slot_count_total": 0,
                "detection_count_total": 0,
            },
            "roi_results": [],
            "component_backend_error": component_backend_error,
            "notes": runtime_notes,
        }

    total_slots = sum(len(r.get("records", [])) for r in slot_summary.get("roi_results", []))
    processed_slots = 0
    
    slot_tasks = []
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        roi_png_path = str(roi_entry["roi_png_path"])
        roi_index = roi_entry.get("roi_index", 0)

        for slot_record in roi_entry.get("records", []):
            slot_id = f"{roi_id}_slot_{slot_record['slot_index']:03d}"
            slot_crop_path = slot_record.get("slot_crop_path", "")
            
            if slot_crop_path:
                crop_abs_path = ctx.resolve_job_root(job_row) / slot_crop_path
                if crop_abs_path.exists():
                    slot_tasks.append({
                        "roi_id": roi_id,
                        "roi_png_path": roi_png_path,
                        "roi_index": roi_index,
                        "slot_id": slot_id,
                        "slot_record": slot_record,
                        "crop_abs_path": crop_abs_path,
                    })
    
    provider_name = "MiniMax" if api_provider == "minimax" else "Doubao"
    
    results = {}
    
    # 从配置读取批大小，默认为4
    batch_size = int(ctx.config.get("pipeline", {}).get("component_batch_size", 4))
    
    if api_provider == "doubao":
        total = len(slot_tasks)
        total_batches = (total + batch_size - 1) // batch_size
        
        logger.info(f"Doubao 开始批量检测: 共 {total} 个仓位，分为 {total_batches} 批，每批 {batch_size} 个")
        
        # 分批处理
        for batch_idx in range(total_batches):
            start = batch_idx * batch_size
            end = min(start + batch_size, total)
            batch_tasks = slot_tasks[start:end]
            
            logger.info(f"Doubao 批次 {batch_idx + 1}/{total_batches}: 处理第 {start + 1}-{end} 个仓位")
            
            # 使用线程池并行处理当前批次
            with ThreadPoolExecutor(max_workers=batch_size) as executor:
                future_to_slot = {}
                for task in batch_tasks:
                    slot_id = task["slot_id"]
                    crop_path = task["crop_abs_path"]
                    future = executor.submit(
                        _detect_single_slot, api_service, crop_path, component_mapping, slot_id
                    )
                    future_to_slot[future] = slot_id
                
                # 收集当前批次的结果
                for future in as_completed(future_to_slot):
                    slot_id = future_to_slot[future]
                    try:
                        slot_result = future.result()
                        # 填充映射详情
                        filled = api_service.fill_mapping_details({slot_id: slot_result}, component_mapping)
                        slot_result = filled.get(slot_id, slot_result)
                        results[slot_id] = slot_result
                    except Exception as exc:
                        logger.error(f"Doubao 批次 {batch_idx + 1} 仓位 {slot_id} 检测异常: {exc}")
                        results[slot_id] = {"slot_id": slot_id, "error": str(exc), "components": []}
            
            logger.info(f"Doubao 批次 {batch_idx + 1}/{total_batches} 完成")
            # 批次间短暂延迟，避免API限流
            if batch_idx < total_batches - 1:
                time.sleep(1)
        
        logger.info(f"Doubao 批量检测完成: 共 {total} 个仓位")
    else:
        image_paths = [task["crop_abs_path"] for task in slot_tasks]
        slot_ids = [task["slot_id"] for task in slot_tasks]
        logger.info(f"[{provider_name}] Starting parallel processing of {len(slot_tasks)} slots with {4} workers...")
        results_list = api_service.extract_components_batch(image_paths, component_mapping=component_mapping, max_workers=4)
        results = {slot_ids[i]: {"slot_id": slot_ids[i], **results_list[i]} for i in range(len(slot_ids))}
    
    roi_results_dict = {}
    
    for task in slot_tasks:
        roi_id = task["roi_id"]
        roi_png_path = task["roi_png_path"]
        roi_index = task["roi_index"]
        slot_id = task["slot_id"]
        slot_record = task["slot_record"]
        
        component_detections = []
        
        try:
            logger.info(f"[{provider_name}] Processing slot {processed_slots + 1}/{total_slots}: {slot_id}")
            
            if slot_id not in results:
                logger.warning(f"[{provider_name}] No result for {slot_id}")
                processed_slots += 1
                continue
                
            result = results[slot_id]
            
            if "error" in result:
                logger.error(f"[{provider_name}] Error for {slot_id}: {result['error']}")
                runtime_notes.append(f"{provider_name} failed for {slot_id}: {result['error']}")
            else:
                components = result.get("components", [])
                logger.info(f"[{provider_name}] Success for {slot_id}: detected {len(components)} components")
                
                for idx, comp in enumerate(components):
                    id_text = comp.get("id_text", "").strip()
                    line_name = comp.get("line_name", "").strip()
                    specification = comp.get("specification", "").strip()
                    line1 = comp.get("line1", "").strip()
                    line2 = comp.get("line2", "").strip()
                    line3 = comp.get("line3", "").strip()
                    line4 = comp.get("line4", "").strip()
                    matched_mapping_key = comp.get("matched_mapping_key", "").strip()
                    top_left_corner = comp.get("top_left_corner", "").strip()
                    top_right_corner = comp.get("top_right_corner", "").strip()
                    review_reason = comp.get("review_reason", "").strip()

                    # 构建所有识别文本列表
                    all_texts = [id_text, line_name, specification, line1, line2, line3, line4]
                    all_texts = [t.strip().upper() for t in all_texts if t and t.strip()]
                    
                    matched_key = None
                    best_score = 0
                    
                    # 步骤1：验证 LLM 返回的 matched_mapping_key
                    if component_mapping and matched_mapping_key:
                        is_valid, validated_key, score, reason = _validate_llm_mapping_match(
                            matched_mapping_key, component_mapping, all_texts, id_text, specification
                        )
                        if is_valid:
                            matched_key = validated_key
                            best_score = score
                            logger.info(f"[{api_provider}] Mapping Match LLM返回的匹配验证通过: matched_key='{matched_key}', score={score}")
                        else:
                            logger.warning(f"[{api_provider}] Mapping Match LLM返回的匹配验证失败: {reason}")
                            logger.info(f"[{api_provider}] Mapping Match 将尝试模糊匹配作为回退")
                    
                    # 步骤2：如果没有有效匹配，执行模糊匹配
                    if component_mapping and not matched_key:
                        matched_key, best_score = _find_best_mapping_match(
                            component_mapping, all_texts, id_text, specification
                        )
                        if matched_key:
                            logger.info(f"[{api_provider}] Mapping Match 模糊匹配找到结果: matched_key='{matched_key}', score={best_score}")
                        else:
                            logger.info(f"[{api_provider}] Mapping Match 模糊匹配未找到匹配")
                    
                    # 步骤3：使用匹配结果填充元件信息
                    if matched_key:
                        mapping_entry = component_mapping[matched_key]
                        map_line1 = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
                        map_line2 = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
                        map_line3 = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
                        map_line4 = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")
                        logger.info(f"[{api_provider}] Mapping Match Found match for '{matched_key}': line1='{map_line1}', line2='{map_line2}', line3='{map_line3}', line4='{map_line4}'")
                        
                        # 电流电压数值替换
                        current_match = re.search(r'(\d+A)', specification)
                        if current_match:
                            actual_current = current_match.group(1)
                            map_line1 = re.sub(r'\d+A', actual_current, map_line1)
                            map_line3 = re.sub(r'\d+A', actual_current, map_line3)
                        
                        line1 = map_line1
                        line2 = map_line2
                        line3 = map_line3
                        line4 = map_line4
                        if not review_reason:
                            review_reason = f"已在元件映射表中找到匹配（文字信息：{matched_key}）"
                    else:
                        logger.info(f"[{api_provider}] Mapping Match No match found for id_text='{id_text}', line_name='{line_name}', specification='{specification}'")
                        if not review_reason:
                            review_reason = "未匹配到"

                    if specification and not line1:
                        line1 = specification

                    if not top_left_corner:
                        top_left_corner = id_text

                    if not specification and not id_text and not line1:
                        logger.info(f"Filter Skipping completely empty component")
                        continue

                    component_detections.append({
                        "detection_id": f"{slot_id}_det_{idx:03d}",
                        "bbox_2d": [0.0, 0.0, 0.0, 0.0],
                        "bbox_px": [0, 0, 0, 0],
                        "score": comp.get("confidence", 0.8),
                        "id_text": id_text,
                        "line_name": line_name,
                        "description": comp.get("description", ""),
                        "specification": specification,
                        "line1": line1,
                        "line2": line2,
                        "line3": line3,
                        "line4": line4,
                        "top_left_corner": top_left_corner,
                        "top_right_corner": top_right_corner,
                        "review_reason": review_reason,
                    })
        except Exception as exc:
            logger.error(f"[{provider_name}] Exception for {slot_id}: {exc}")
            runtime_notes.append(f"Component extraction failed for {slot_id}: {exc}")
        
        processed_slots += 1

        if roi_id not in roi_results_dict:
            roi_results_dict[roi_id] = {
                "roi_id": roi_id,
                "page_index": task.get("page_index", 0),
                "page_number": task.get("page_number", 1),
                "roi_index": roi_index,
                "roi_png_path": roi_png_path,
                "slot_results": [],
            }
        
        roi_results_dict[roi_id]["slot_results"].append({
            "slot_id": slot_id,
            "slot_index": slot_record["slot_index"],
            "component_count": len(component_detections),
            "detections": component_detections,
        })

    roi_results = list(roi_results_dict.values())
    
    for roi_result in roi_results:
        partial_result = {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "artifact_type": "component_summary",
            "stage": "component_yolo",
            "job": contract_job_meta(job_row),
            "source_manifest_path": str(manifest_path),
            "summary": {
                "roi_count": len(roi_results),
                "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
                "detection_count_total": sum(len(s["detections"]) for r in roi_results for s in r["slot_results"]),
            },
            "roi_results": roi_results,
            "component_backend_error": component_backend_error,
            "notes": runtime_notes,
            "is_complete": False,
        }
        write_json(component_summary_path, partial_result)
        logger.info(f"[{provider_name}] Saved partial results for ROI {roi_result['roi_index']}")

    total_detections = sum(len(s["detections"]) for r in roi_results for s in r["slot_results"])

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "component_summary",
        "stage": "component_yolo",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
            "detection_count_total": total_detections,
        },
        "roi_results": roi_results,
        "component_backend_error": component_backend_error,
        "notes": runtime_notes,
    }


def run_real_ocr_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict) -> dict[str, Any]:
    """Run real OCR pipeline with context binding."""
    runtime_notes = []
    inference_device = _resolve_inference_device()

    try:
        from ..modules.fusion_ocr.ocr_runner import build_ocr, run_ocr
        from pathlib import Path
        det_model_path = Path(ctx.config["models"]["ocr_det_model"])
        rec_model_path = Path(ctx.config["models"]["ocr_rec_model"])
        ocr = build_ocr(det_model_path, rec_model_path, device=inference_device)
    except Exception as exc:
        runtime_notes.append(f"OCR init failed: {exc}")
        ocr = None

    roi_results = []
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry["roi_id"])
        roi_png_path = str(roi_entry["roi_png_path"])
        image_path = ctx.resolve_job_root(job_row) / roi_png_path

        slot_results = []
        for slot_record in roi_entry.get("records", []):
            slot_id = f"{roi_id}_slot_{slot_record['slot_index']:03d}"
            bbox = slot_record.get("bbox", {})
            x0, y0, x1, y1 = bbox.get("x0", 0), bbox.get("y0", 0), bbox.get("x1", 0), bbox.get("y1", 0)

            recognized_code = ""
            matched_name = ""
            confidence = 0.0
            ocr_status = "not_run"

            if ocr and x1 > x0 and y1 > y0:
                try:
                    import cv2
                    import numpy as np
                    image = cv2.imread(str(image_path))
                    if image is None:
                        image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                    
                    if image is not None:
                        slot_crop = image[y0:y1, x0:x1]
                        if slot_crop.size > 0:
                            import tempfile
                            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                                temp_path = Path(f.name)
                            cv2.imwrite(str(temp_path), slot_crop)
                            ocr_result = run_ocr(ocr, temp_path)
                            temp_path.unlink()
                            
                            if ocr_result.get("status") == "success":
                                texts = ocr_result.get("rec_texts", [])
                                scores = ocr_result.get("rec_scores", [])
                                for text, score in zip(texts, scores):
                                    if score > confidence:
                                        recognized_code = text
                                        confidence = score
                                ocr_status = "ok" if recognized_code else "rejected"
                except Exception as exc:
                    runtime_notes.append(f"OCR failed for {slot_id}: {exc}")
                    ocr_status = "error"

            slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_record["slot_index"],
                "ocr_status": ocr_status,
                "recognized_code": recognized_code,
                "matched_name": matched_name,
                "confidence": confidence,
                "review_required": ocr_status not in ("ok", "not_run"),
            })

        roi_results.append({
            "roi_id": roi_id,
            "page_index": roi_entry.get("page_index", 0),
            "page_number": roi_entry.get("page_number", 1),
            "roi_index": roi_entry.get("roi_index", 0),
            "roi_png_path": roi_png_path,
            "slot_results": slot_results,
        })

    selected_count = sum(1 for r in roi_results for s in r["slot_results"] if s["ocr_status"] == "ok")
    review_required_count = sum(1 for r in roi_results for s in r["slot_results"] if s["review_required"])

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "ocr_summary",
        "stage": "ocr_context_binding",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": sum(len(r["slot_results"]) for r in roi_results),
            "selected_count": selected_count,
            "review_required_count": review_required_count,
        },
        "roi_results": roi_results,
        "notes": runtime_notes,
    }


def generate_excel(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict) -> None:
    """Generate Excel from pipeline results using MiniMax M3 component extraction data.
    
    Note: This function now prioritizes reading corrected_component_summary.json if it exists,
    so that user-edited changes are reflected in the exported Excel.
    """
    from ..core.utils import write_simple_xlsx, write_json, read_json

    component_yolo_dir = ctx.artifact_dir(job_row, "component_yolo")
    corrected_path = component_yolo_dir / "corrected_component_summary.json"
    
    if corrected_path.exists():
        logger.info("Excel Using corrected component summary: %s", corrected_path)
        try:
            component_summary = read_json(corrected_path)
        except Exception as exc:
            logger.error("Excel Failed to read corrected component summary: %s", exc)
    
    """
    Excel field mapping based on user requirements:
    - sequence_number: slot number (id_text)
    - line1: English name line 1
    - line2: English name line 2
    - line3: Chinese name line 1
    - line4: Chinese name line 2
    - top_left_corner: top-left corner slot number
    - top_right_corner: top-right corner line name
    - review_reason: review reason
    """

    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]

    excel_rows = []
    sequence_counter = 1

    for roi_entry in component_summary.get("roi_results", []):
        for slot_result in roi_entry.get("slot_results", []):
            for detection in slot_result.get("detections", []):
                line1 = detection.get("line1", "").strip()
                line2 = detection.get("line2", "").strip()
                line3 = detection.get("line3", "").strip()
                line4 = detection.get("line4", "").strip()
                top_left_corner = detection.get("top_left_corner", "").strip()
                top_right_corner = detection.get("top_right_corner", "").strip()
                review_reason = detection.get("review_reason", "").strip()

                # 跳过未匹配到元件的项
                if "未匹配到" in review_reason:
                    continue

                if not top_left_corner:
                    top_left_corner = detection.get("id_text", "").strip()

                excel_rows.append({
                    "sequence_number": sequence_counter,
                    "line1": line1,
                    "line2": line2,
                    "line3": line3,
                    "line4": line4,
                    "top_left_corner": top_left_corner,
                    "top_right_corner": top_right_corner,
                    "review_reason": review_reason,
                })
                sequence_counter += 1

    if not excel_rows:
        for i in range(1, 11):
            label = "ACB" if i % 2 == 1 else "MCCB"
            id_text = f"#{i}{chr(64 + i)}"
            line_name = f"LINE-{chr(64 + i)}"
            
            excel_rows.append({
                "sequence_number": i,
                "line1": f"{id_text} {label}",
                "line2": "",
                "line3": "",
                "line4": "",
                "top_left_corner": id_text,
                "top_right_corner": line_name,
                "review_reason": "",
            })

    review_required_count = 0

    write_simple_xlsx(excel_path, excel_rows)

    pipeline_result = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "pipeline_result",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(slot_summary.get("roi_results", [])),
            "slot_count_total": sum(len(r["records"]) for r in slot_summary.get("roi_results", [])),
            "exported_count": len(excel_rows),
            "review_required_count": review_required_count,
        },
        "export": {
            "exported_count": len(excel_rows),
            "manual_review_messages": [],
            "output_file": str(excel_path),
        },
        "roi_results": [],
    }
    write_json(pipeline_result_path, pipeline_result)

    update_job(
        ctx,
        job_row["job_id"],
        excel_path=str(excel_path),
    )


def generate_demo_excel(ctx: AppContext, job_row: Any, manifest_path: Path) -> None:
    """Generate demo Excel file when real models are not available."""
    manifest_payload = read_json(manifest_path, {}) or {}
    roi_entries = manifest_payload.get("rois") or []
    
    excel_rows = []
    for roi_position, roi in enumerate(roi_entries, start=1):
        page_index = int(roi["page_index"])
        roi_index = int(roi["roi_index"])
        roi_id = str(roi["roi_id"])
        slot_count = 2 + ((roi_index + page_index) % 3)
        
        for slot_index in range(1, slot_count + 1):
            slot_id = f"{roi_id}_slot_{slot_index:03d}"
            recognized_code = f"#{page_index + 1}{roi_index}{chr(64 + min(slot_index, 26))}"
            matched_name = f"ACB-INCOMING-{page_index + 1}-{roi_index + 1}-{slot_index}"
            
            excel_rows.append({
                "sequence_number": len(excel_rows) + 1,
                "line1": f"{recognized_code} - {matched_name}",
                "line2": "",
                "line3": f"LINE-{page_index + 1}-{chr(65 + roi_index)}",
                "line4": "",
                "top_left_corner": f"TL-{page_index + 1}-{slot_index}",
                "top_right_corner": f"TR-{page_index + 1}-{slot_index}",
                "review_reason": "",
            })
    
    if not excel_rows:
        for i in range(1, 11):
            excel_rows.append({
                "sequence_number": i,
                "line1": f"#{i}A - ACB-INCOMING-{i}",
                "line2": "",
                "line3": f"LINE-{i}-A",
                "line4": "",
                "top_left_corner": f"TL-1-{i}",
                "top_right_corner": f"TR-1-{i}",
                "review_reason": "",
            })
    
    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]
    
    from ..core.utils import write_simple_xlsx
    write_simple_xlsx(excel_path, excel_rows)
    
    pipeline_result = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "pipeline_result",
        "job": contract_job_meta(job_row),
        "source_manifest_path": str(manifest_path),
        "summary": {
            "roi_count": len(roi_entries),
            "slot_count_total": len(excel_rows),
            "exported_count": len(excel_rows),
            "review_required_count": 0,
        },
        "export": {
            "exported_count": len(excel_rows),
            "manual_review_messages": [],
            "output_file": str(excel_path),
        },
        "roi_results": [],
    }
    write_json(pipeline_result_path, pipeline_result)


def _build_slot_summary_from_db(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build slot summary from manually annotated ROIs when YOLO detection was skipped."""
    from ..repositories import list_rois
    from ..core.context import contract_artifact_paths, contract_job_meta, artifact_relpath
    
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    job_meta = contract_job_meta(job_row)
    
    roi_entries = manifest_payload.get("rois") or []
    roi_results = []
    total_slots = 0
    recognized_slots = 0
    
    for roi in roi_entries:
        roi_id = str(roi["roi_id"])
        roi_png_path = str(roi["roi_png_path"])
        
        roi_results.append({
            "roi_id": roi_id,
            "page_index": int(roi["page_index"]),
            "page_number": int(roi["page_number"]),
            "roi_index": int(roi["roi_index"]),
            "roi_png_path": roi_png_path,
            "image_name": Path(roi_png_path).name,
            "candidate_count_raw": 1,
            "candidate_count_final": 1,
            "slot_like_count": 1,
            "correct_count": 1,
            "cantake_count": 0,
            "error_count": 0,
            "recognized_count": 1,
            "failed_count": 0,
            "debug_path": "",
            "records": [{
                "slot_index": 1,
                "bbox": {"x0": 0, "y0": 0, "x1": 100, "y1": 100},
                "slot_category": "correct",
                "ocr_status": "not_run",
                "recognized_code": "",
                "confidence": 1.0,
                "status": "detected",
                "failure_reason": "",
                "component_count": 0,
                "classification_reasons": "manual_annotation",
                "slot_crop_path": roi_png_path,
                "label_crop_path": "",
                "source_backend": "manual",
                "source_model": "",
                "source_label": "manual",
            }],
        })
        total_slots += 1
        recognized_slots += 1
    
    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "slot_summary",
        "stage": "slot_yolo",
        "job": job_meta,
        "source_manifest_path": artifact_relpath(ctx, job_row, manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": total_slots,
            "recognized_count": recognized_slots,
            "review_count": 0,
            "failed_count": total_slots - recognized_slots,
        },
        "artifacts": {
            "manifest_path": artifact_paths["manifest_path"],
            "slot_summary_path": artifact_paths["slot_summary_path"],
        },
        "notes": ["Slot summary generated from manual annotations"],
        "roi_results": roi_results,
    }


def run_real_slot_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Run real slot detection pipeline."""
    slot_summary = build_real_slot_summary(ctx, job_row, manifest_path)
    return slot_summary


def build_real_slot_summary(ctx: AppContext, job_row: Any, manifest_path: Path) -> dict[str, Any]:
    """Build real slot summary from YOLO detection."""
    manifest_payload = read_json(manifest_path, {}) or {}
    artifact_paths = contract_artifact_paths(ctx, job_row)
    inference_device = _resolve_inference_device()
    slot_model, slot_model_path, slot_backend_error = load_slot_yolo_model(ctx, device=inference_device)

    total_slots = 0
    recognized_slots = 0
    roi_results = []
    runtime_notes = []
    if slot_backend_error:
        runtime_notes.append(slot_backend_error)
    if inference_device == "cpu":
        runtime_notes.append("Running slot YOLO on CPU (FORCE_CPU or no CUDA available)")

    for roi in manifest_payload.get("rois") or []:
        roi_id = str(roi["roi_id"])
        image_path = ctx.resolve_job_root(job_row) / roi["roi_png_path"]
        slot_crop_dir = ctx.artifact_dir(job_row, "slot_yolo") / "crops" / roi_id
        debug_dir = ctx.artifact_dir(job_row, "slot_yolo") / "debug"
        ensure_dir(slot_crop_dir)
        ensure_dir(debug_dir)

        slot_records = []
        candidate_count_raw = 0
        candidate_count_final = 0
        debug_path = ""

        try:
            import cv2
            import numpy as np
        except Exception as exc:
            runtime_notes.append(f"cv2/numpy import failed: {exc}")
            image = None
        else:
            try:
                image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is None:
                    image = cv2.imread(str(image_path))
            except Exception as exc:
                runtime_notes.append(f"Failed to read ROI image via cv2: {exc}")
                image = None

        if image is None:
            try:
                from PIL import Image
                import io
                with open(str(image_path), "rb") as f:
                    image_data = f.read()
                pil_image = Image.open(io.BytesIO(image_data))
                image = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)
            except Exception as exc:
                runtime_notes.append(f"Failed to read ROI image via PIL: {exc}")
                image = None

        if image is None:
            runtime_notes.append(f"Failed to read ROI image: {image_path}")
        elif slot_model is None:
            runtime_notes.append("Slot YOLO model not loaded")
        else:
            height, width = image.shape[:2]
            try:
                prediction = slot_model.predict(
                    source=image,
                    conf=float(ctx.config["pipeline"].get("slot_confidence", 0.25)),
                    imgsz=int(ctx.config["pipeline"].get("slot_imgsz", 1280)),
                    max_det=int(ctx.config["pipeline"].get("slot_max_det", 120)),
                    device=inference_device,
                    verbose=False,
                    save=False,
                )[0]
            except Exception as exc:
                runtime_notes.append(f"Slot YOLO predict failed: {exc}")
                prediction = None

            boxes = getattr(prediction, "boxes", []) if prediction is not None else []
            names = getattr(slot_model, "names", {}) or {}
            detections = []
            for box in boxes:
                cls_idx = int(box.cls.item())
                score = float(box.conf.item())
                x0, y0, x1, y1 = [float(value) for value in box.xyxy[0].tolist()]
                bbox_px = [
                    max(0, min(width, int(round(x0)))),
                    max(0, min(height, int(round(y0)))),
                    max(0, min(width, int(round(x1)))),
                    max(0, min(height, int(round(y1)))),
                ]
                if bbox_px[2] <= bbox_px[0] or bbox_px[3] <= bbox_px[1]:
                    continue
                detections.append({
                    "score": score,
                    "bbox_px": bbox_px,
                    "class_index": cls_idx,
                    "label": str(names.get(cls_idx, cls_idx)),
                })

            candidate_count_raw = len(detections)
            
            # 去重处理
            slot_dedup_cfg = ((ctx.config.get("dedup") or {}).get("slot") or {})
            if bool(slot_dedup_cfg.get("enabled", True)):
                from ..modules.fusion_ocr import deduplicate_slots
                dedup_result = deduplicate_slots(
                    detections,
                    iou_threshold=float(slot_dedup_cfg.get("iou_threshold", 0.60)),
                    containment_threshold=float(slot_dedup_cfg.get("containment_threshold", 0.85)),
                )
                detections = dedup_result.kept

            detections = sort_detections_reading_order(detections)
            candidate_count_final = len(detections)

            try:
                debug_image = image.copy()
                for slot_index, det in enumerate(detections, start=1):
                    x0, y0, x1, y1 = det["bbox_px"]
                    cv2.rectangle(debug_image, (x0, y0), (x1, y1), (0, 180, 0), 2)
                    cv2.putText(
                        debug_image,
                        f"{slot_index:03d} {det['score']:.2f}",
                        (x0, max(18, y0 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.55,
                        (0, 120, 0),
                        2,
                    )
                debug_abs = debug_dir / f"{roi_id}.png"
                cv2.imwrite(str(debug_abs), debug_image)
                debug_path = artifact_relpath(ctx, job_row, debug_abs)
            except Exception:
                debug_path = ""

            for slot_index, det in enumerate(detections, start=1):
                x0, y0, x1, y1 = det["bbox_px"]
                slot_id = f"{roi_id}_slot_{slot_index:03d}"
                crop_abs = slot_crop_dir / f"{slot_id}.png"
                crop = image[y0:y1, x0:x1]
                cv2.imwrite(str(crop_abs), crop)
                total_slots += 1
                recognized_slots += 1

                slot_records.append({
                    "slot_index": slot_index,
                    "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                    "slot_category": "correct",
                    "ocr_status": "not_run",
                    "recognized_code": "",
                    "confidence": float(det["score"]),
                    "status": "detected",
                    "failure_reason": "",
                    "component_count": 0,
                    "classification_reasons": f"slot_yolo_label:{det['label']}",
                    "slot_crop_path": artifact_relpath(ctx, job_row, crop_abs),
                    "label_crop_path": "",
                    "source_backend": "ultralytics_yolo",
                    "source_model": slot_model_path.name if slot_model_path else "",
                    "source_label": det["label"],
                })

        roi_results.append({
            "roi_id": roi_id,
            "page_index": int(roi["page_index"]),
            "page_number": int(roi["page_number"]),
            "roi_index": int(roi["roi_index"]),
            "roi_png_path": roi["roi_png_path"],
            "image_name": Path(image_path).name,
            "candidate_count_raw": candidate_count_raw,
            "candidate_count_final": candidate_count_final,
            "slot_like_count": candidate_count_final,
            "correct_count": len(slot_records),
            "cantake_count": 0,
            "error_count": 0 if slot_records else 1,
            "recognized_count": len(slot_records),
            "failed_count": 0 if slot_records else 1,
            "debug_path": debug_path,
            "records": slot_records,
        })

    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "artifact_type": "slot_summary",
        "stage": "slot_yolo",
        "job": contract_job_meta(job_row),
        "source_manifest_path": artifact_relpath(ctx, job_row, manifest_path),
        "summary": {
            "roi_count": len(roi_results),
            "slot_count_total": total_slots,
            "recognized_count": recognized_slots,
            "review_count": 0,
            "failed_count": total_slots - recognized_slots,
        },
        "artifacts": {
            "manifest_path": artifact_paths["manifest_path"],
            "slot_summary_path": artifact_paths["slot_summary_path"],
        },
        "mode": "real",
        "slot_backend": "ultralytics_yolo",
        "model_path": str(slot_model_path) if slot_model_path else "",
        "slot_backend_error": slot_backend_error,
        "notes": runtime_notes,
        "roi_results": roi_results,
    }


def load_slot_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load slot YOLO model."""
    logger.info(f"YOLO Loading slot YOLO model...")
    raw_path = str(ctx.config["models"].get("slot_yolo_model") or "").strip()
    if not raw_path:
        logger.error(f"YOLO Error: models.slot_yolo_model is not configured.")
        return None, None, "models.slot_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    logger.info(f"YOLO Slot YOLO model path: {model_path}")
    if not model_path.exists():
        logger.error(f"YOLO Error: Slot YOLO model does not exist: {model_path}")
        return None, model_path, f"Slot YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    logger.info(f"YOLO Slot YOLO inference device: {resolved_device}")
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                logger.info(f"YOLO CUDA not available, falling back to CPU")
        except Exception:
            resolved_device = "cpu"
            logger.info(f"YOLO CUDA check failed, falling back to CPU")

    try:
        from ultralytics import YOLO
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to import ultralytics: {exc}")
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        logger.info(f"YOLO Loading YOLO model from: {model_path}")
        model = YOLO(str(model_path))
        logger.info(f"YOLO Slot YOLO model loaded successfully")
        try:
            model.to(resolved_device)
            logger.info(f"YOLO Slot YOLO model moved to {resolved_device}")
        except Exception as exc:
            logger.warning(f"YOLO warn: failed to move slot YOLO to {resolved_device}: {exc}")
        return model, model_path, None
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to load slot YOLO model: {exc}")
        return None, model_path, f"Failed to load slot YOLO model: {exc}"


def load_component_yolo_model(ctx: AppContext, device: str | None = None) -> tuple[Any | None, Path | None, str | None]:
    """Load component YOLO model."""
    logger.info(f"YOLO Loading component YOLO model...")
    raw_path = str(ctx.config["models"].get("component_yolo_model") or "").strip()
    if not raw_path:
        logger.error(f"YOLO Error: models.component_yolo_model is not configured.")
        return None, None, "models.component_yolo_model is not configured."

    model_path = resolve_config_path(ctx.base_dir, raw_path)
    logger.info(f"YOLO Component YOLO model path: {model_path}")
    if not model_path.exists():
        logger.error(f"YOLO Error: Component YOLO model does not exist: {model_path}")
        return None, model_path, f"Component YOLO model does not exist: {model_path}"

    resolved_device = _resolve_inference_device(device)
    logger.info(f"YOLO Component YOLO inference device: {resolved_device}")
    if resolved_device.startswith("cuda") and str(os.getenv("FORCE_CPU", "")).lower() not in {"1", "true", "yes", "on"}:
        try:
            import torch
            if not torch.cuda.is_available():
                resolved_device = "cpu"
                logger.info(f"YOLO CUDA not available, falling back to CPU")
        except Exception:
            resolved_device = "cpu"
            logger.info(f"YOLO CUDA check failed, falling back to CPU")

    try:
        from ultralytics import YOLO
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to import ultralytics: {exc}")
        return None, model_path, f"Failed to import ultralytics: {exc}"

    try:
        logger.info(f"YOLO Loading YOLO model from: {model_path}")
        model = YOLO(str(model_path))
        logger.info(f"YOLO Component YOLO model loaded successfully")
        try:
            model.to(resolved_device)
            logger.info(f"YOLO Component YOLO model moved to {resolved_device}")
        except Exception as exc:
            logger.warning(f"YOLO warn: failed to move component YOLO to {resolved_device}: {exc}")
        return model, model_path, None
    except Exception as exc:
        logger.error(f"YOLO Error: Failed to load component YOLO model: {exc}")
        return None, model_path, f"Failed to load component YOLO model: {exc}"


def sort_detections_reading_order(detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort detections by reading order (top-to-bottom, left-to-right)."""
    if not detections:
        return []
    heights = [max(1, int(det["bbox_px"][3]) - int(det["bbox_px"][1])) for det in detections]
    median_height = sorted(heights)[len(heights) // 2]
    row_tol = max(20, int(median_height * 0.45))

    def key(det: dict[str, Any]) -> tuple[int, int, int]:
        x0, y0, _x1, y1 = [int(v) for v in det["bbox_px"]]
        cy = (y0 + y1) // 2
        return (cy // row_tol, x0, y0)

    return sorted(detections, key=key)
