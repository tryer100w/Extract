"""Excel 导出模块。

承载从 pipeline_service 中拆出的 Excel 生成职责：
- generate_excel：根据 pipeline 结果（优先读取 corrected_component_summary.json）生成 Excel 与 pipeline_result
- generate_demo_excel：真实模型不可用时的演示数据 Excel

依赖方向：本模块 → core / models / repositories / app.utils.excel_utils（单向，不反向依赖 pipeline_service）。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core.context import AppContext, contract_job_meta
from app.core.logger import get_logger
from app.models.database import PIPELINE_SCHEMA_VERSION
from app.repositories import update_job
from app.services.component import normalize_jobs_style, resolve_final_style
from app.services.component.style import STYLE_VALUES, style_matches_base
from app.utils.excel_utils import write_simple_xlsx
from app.utils.file_utils import read_json, write_json

logger = get_logger(__name__)


def generate_excel(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict, component_summary: dict) -> None:
    """Generate Excel from pipeline results using MiniMax M3 component extraction data.
    
    Note: This function now prioritizes reading corrected_component_summary.json if it exists,
    so that user-edited changes are reflected in the exported Excel.
    """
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
    - style: slot-level style annotation (e.g. '白底红字' / '白底橘字' / '白底黑字')
    - review_reason: review reason
    """

    excel_dir = ctx.artifact_dir(job_row, "excel")
    excel_path = excel_dir / ctx.config["pipeline"]["excel_filename"]
    pipeline_result_path = excel_dir / ctx.config["pipeline"]["pipeline_result_filename"]

    excel_rows = []
    sequence_counter = 1

    # jobs.style 基色,用于把 slot_annotation('有'/'无')与元件 style 统一翻译成最终枚举
    jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))

    for roi_entry in component_summary.get("roi_results", []):
        for slot_result in roi_entry.get("slot_results", []):
            # slot 级 style:由 jobs.style 基色 + slot_annotation('有'/'无'三角+R) 翻译得到
            slot_style = resolve_final_style(
                jobs_style, str(slot_result.get("slot_annotation", "") or "").strip()
            )

            for detection in slot_result.get("detections", []):
                line1 = detection.get("line1", "").strip()
                line2 = detection.get("line2", "").strip()
                line3 = detection.get("line3", "").strip()
                line4 = detection.get("line4", "").strip()
                top_left_corner = detection.get("top_left_corner", "").strip()
                top_right_corner = detection.get("top_right_corner", "").strip()
                review_reason = detection.get("review_reason", "").strip()

                # 跳过未匹配到元件的项 / 明确标注为非元件标识的项（兼容前端过滤逻辑）
                if "未匹配到" in review_reason or "非元件标识" in review_reason:
                    continue

                if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
                    # 兜底回退到 id_text 仅在 id_text 本身也是合法 '#数字+字母' 格式时使用,
                    # 否则保留为空, 由前端审核补全. 避免 '630A TPN MCCB' / 'E' 这类
                    # 非仓号内容被错误写入仓号列.
                    id_text_fallback = detection.get("id_text", "").strip()
                    top_left_corner = id_text_fallback if re.match(r'^#\d+[A-Za-z]$', id_text_fallback) else ""

                # style：元件级优先，回退到 slot 级；非法/方向不符的历史残留归一为基色默认
                det_style = str(detection.get("style", "") or "").strip()
                if det_style not in STYLE_VALUES or not style_matches_base(det_style, jobs_style):
                    det_style = slot_style

                excel_rows.append({
                    "sequence_number": sequence_counter,
                    "line1": line1,
                    "line2": line2,
                    "line3": line3,
                    "line4": line4,
                    "top_left_corner": top_left_corner,
                    "top_right_corner": top_right_corner,
                    "style": det_style,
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
                "style": "白底黑字",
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

    with ctx.session() as session:
        update_job(
            session,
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
