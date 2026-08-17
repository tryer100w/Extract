"""元件审核模块。

承载从 job_service 中拆出的元件审核相关职责：
- 审核数据组装：get_component_review_data / save_component_review
- 检测结果处理：_process_detected_components / _extract_english_simple / _has_consecutive_match_simple

依赖方向：本模块 → component_match / excel_export / core / repositories（单向，不反向依赖 job_service）。
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.repositories import get_job, update_job
from app.utils import build_detection_id
from app.services.component_match import (
    normalize_component_text,
    correct_slot_code,
    is_meter_detection,
    resolve_job_dir_by_id,
    read_component_summary,
    read_slot_summary,
    read_slot_crop_map,
    read_slot_bbox_map,
    STYLE_VALUES,
    normalize_jobs_style,
    style_matches_base,
    resolve_final_style,
)
from app.services.excel_export import generate_excel
from app.services.job_log import Step, add_job_log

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
    jobs_style: str = "白底黑字",
    slot_common_code: str = "",
) -> tuple:
    """处理检测到的元件列表：执行映射匹配、填充字段、格式化输出.

    参数:
      - jobs_style: 用户上传时选择的基色（jobs.style），用于把 LLM 的
        slot_annotation '是否含三角+R' 信号翻译成最终落库枚举。
        合法值: '白底黑字' / '黑底白字',其他视为 '白底黑字'。
      - slot_common_code: 该仓位图片右下角的公共仓号（LLM 顶层字段 slot_common_code）。
        若 DPA/MPA/CVM/DPM 元件的 top_left_corner 与之相同（即只是回退为公共仓号、
        没有独立仓号），则过滤掉不写入结果。

    返回 (processed_components, any_slot_code_invalid)：
    - processed_components: 处理后的元件列表
    - any_slot_code_invalid: 是否有任意元件的仓号回退后仍不符合 '#数字+字母' 格式
    """
    processed_components = []
    any_slot_code_invalid = False
    logger.info(
        "_process_detected_components 入口: api_provider=%s slot_common_code=%r 共 %d 个元件待处理",
        api_provider, slot_common_code, len(components or []),
    )
    for comp in components:
        id_text = correct_slot_code(comp.get("id_text", "").strip())
        line_name = comp.get("line_name", "").strip()
        specification = comp.get("specification", "").strip()
        line1 = comp.get("line1", "").strip()
        line2 = comp.get("line2", "").strip()
        line3 = comp.get("line3", "").strip()
        line4 = comp.get("line4", "").strip()
        top_left_corner = correct_slot_code(comp.get("top_left_corner", "").strip())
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
                    normalized_key = normalize_component_text(mapping_key)
                    key_words = set(normalized_key.split())

                    score = 0
                    for text in all_texts:
                        normalized_text = normalize_component_text(text)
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
                                normalized_text = normalize_component_text(text)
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

        # 仓号回退 2：id_text 仍非 '#数字+字母' 格式时，用仓位公共仓号 slot_common_code 兜底。
        # 这是 LLM prompt 规则 1 中规定的"元件正下方/内部均无仓号时回退到右下角公共仓号"，
        # 旧逻辑缺失此兜底，导致同一仓位内部分元件仓号被写入空字符串。
        # 同时计算归一化后的公共仓号，供下方 DPA 过滤分支复用。
        slot_common_norm = correct_slot_code(slot_common_code.strip()) if slot_common_code else ""
        # 仓号是否经过 slot_common_code 兜底（区别于 LLM 直接识别出或 id_text 回退命中），
        # 用于下方 DPA/MPA/CVM/DPM 过滤分支精准识别"无独立仓号"的仪表元件。
        is_fallback = False
        if (
            (not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner))
            and slot_common_norm
            and re.match(r'^#\d+[A-Za-z]$', slot_common_norm)
        ):
            top_left_corner = slot_common_norm
            is_fallback = True

        # 仓号回退后仍无效（用于触发重试）
        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
            any_slot_code_invalid = True

        # DPA / MPA / CVM / DPM 仪表/电表元件过滤：
        # 统一调用 component_match.is_meter_detection(comp, slot_common_code)
        # 判定并决策是否过滤（避免与 get_component_review_data 重复实现）。
        _is_meter, comp_type_id, _slot_common_norm2, _should_skip = is_meter_detection(
            comp, slot_common_code
        )
        if _should_skip:
            logger.info(
                "过滤仓号等于公共仓号的仪表元件: slot=%s id_text=%s spec=%s matched=%s common=%s",
                top_left_corner, id_text, specification,
                (comp.get("matched_mapping_key", "") or "").strip(),
                _slot_common_norm2,
            )
            continue

        # 白底颜色标记：作为独立 'style' 字段，不再追加到 review_reason
        # 若 review_reason 中残留历史数据中包含 '白底红字/白底橘字/白底黑字' 后缀，
        # 反向剥离以保持数据干净（向前兼容历史 corrected 文件）。
        for legacy_tag in ('白底红字', '白底橘字', '白底黑字', '红底白字', '黑底白字'):
            if review_reason.endswith(legacy_tag):
                review_reason = review_reason[: -len(legacy_tag)].rstrip('；').rstrip()
            elif legacy_tag in review_reason:
                review_reason = review_reason.replace('；' + legacy_tag, '').replace(legacy_tag, '').strip()

        # style 取值: 由 jobs.style 基色 + slot_annotation 是否含三角+R 翻译得到最终枚举
        # (用户上传时已选基色 → 见 jobs_style; 是否翻红字仅看 slot_annotation)
        style_value = resolve_final_style(jobs_style, slot_annotation)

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
            "style": style_value,
            # 仓号是否经 slot_common_code 兜底回退（True 表示该元件没有独立仓号）。
            # 下游 DPA/MPA/CVM/DPM 仪表过滤、Excel 标注等都可根据此标志精准处理。
            "is_fallback": is_fallback,
        })

    return processed_components, any_slot_code_invalid


def _resolve_component_style(
    det_style_raw: Any,
    jobs_style: str,
    slot_style: str,
) -> str:
    """解析单元件最终 style。

    规则：优先使用 detection 自身的 style 字段（已落库为 4 枚举最终值）；
    若缺失/非法/与 jobs.style 基色方向不符（历史残留，如黑底白字任务里的旧'白底红字'），
    则继承 slot 级翻译后的最终值。

    参数：
        - det_style_raw: 单个 detection 的 style 字段（可能是任意值）。
        - jobs_style: 任务级基色（jobs.style，'白底黑字' / '黑底白字'）。
        - slot_style: slot 级翻译后的最终 style。

    返回：合法的 4 枚举之一。
    """
    det_style = str(det_style_raw or "").strip()
    if det_style in STYLE_VALUES and style_matches_base(det_style, jobs_style):
        return det_style
    return slot_style


def _infer_slot_common_code(detections: list) -> str:
    """从 detections 推断该仓位的公共仓号。

    历史 component_summary.json 可能没有 slot_common_code 字段。
    用该仓位里出现频次最高、且符合 '#数字+字母' 格式的 top_left_corner 推断公共仓号。

    参数：
        - detections: 单 slot 下的 detection 列表。

    返回：推断的公共仓号；找不到则返回空串。
    """
    counter: Counter = Counter()
    for det in detections or []:
        tlc = str(det.get("top_left_corner", "") or "").strip()
        if re.match(r'^#\d+[A-Za-z]$', tlc):
            counter[tlc] += 1
    if not counter:
        return ""
    return counter.most_common(1)[0][0]


def _build_slot_view(
    slot_id: str,
    slot_index: int,
    slot_result: dict,
    slot_bbox_map: dict,
    slot_crop_map: dict,
    jobs_style: str,
    roi_id: str,
    x0: int,
    y0: int,
    job_id: str,
) -> dict:
    """装配单个 slot 的前端展示结构。

    负责 4 件事：
      1. slot_style 翻译（LLM 的 slot_annotation + jobs.style 基色 → 最终 4 枚举）。
      2. 公共仓号兜底（优先 slot_result.slot_common_code，缺失则按 tlc 频次推断）。
      3. DPA/MPA/CVM/DPM 仪表过滤（复用 is_meter_detection）。
      4. 单元件 bbox 坐标变换（局部 → 全局）。

    参数：slot_id / slot_index / slot_result（component_summary 单个 slot_result 节点）
    / slot_bbox_map / slot_crop_map / jobs_style / roi_id / x0 / y0 / job_id。

    返回：可直接序列化给前端的 slot view dict。
    """
    slot_key = f"{roi_id}_{slot_index}"
    if slot_key not in slot_bbox_map:
        return None
    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
    slot_crop_path = slot_crop_map.get(slot_key, "")

    slot_annotation = str(slot_result.get("slot_annotation", "") or "").strip()
    slot_style = resolve_final_style(jobs_style, slot_annotation)
    slot_common_code = str(slot_result.get("slot_common_code", "") or "").strip()
    if not slot_common_code:
        slot_common_code = _infer_slot_common_code(slot_result.get("detections", []) or [])

    components: list[dict] = []
    raw_dets = slot_result.get("detections", []) or []
    for det in raw_dets:
        _is_meter_det, _det_type_id, _slot_common_norm3, should_skip = is_meter_detection(
            det, slot_common_code
        )
        if should_skip:
            logger.info(
                "get_component_review_data 过滤仓号等于公共仓号的仪表元件: "
                "slot=%s id=%s tlc=%s common=%s",
                slot_id,
                det.get("id_text", ""),
                det.get("top_left_corner", ""),
                _slot_common_norm3,
            )
            continue

        det_bbox = det.get("bbox_px", [0, 0, 0, 0])
        global_bbox = [
            det_bbox[0] + x0,
            det_bbox[1] + y0,
            det_bbox[2] + x0,
            det_bbox[3] + y0,
        ]
        det_style = _resolve_component_style(det.get("style", ""), jobs_style, slot_style)
        components.append({
            "score": det.get("score", 0),
            "bbox_px": global_bbox,
            "ocr_text": "",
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
            "style": det_style,
        })

    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""
    return {
        "slot_id": slot_id,
        "slot_index": slot_index,
        "bbox_px": slot_bbox,
        "components": components,
        "ocr_text": "",
        "ocr_confidence": 0.0,
        "slot_image_url": slot_image_url,
    }


def _build_empty_slot_view(
    roi_id: str,
    record: dict,
    slot_bbox_map: dict,
    slot_crop_map: dict,
    job_id: str,
) -> dict:
    """当 component_summary 为空、但 slot_summary 有 records 时,
    用占位 (空 components) 装配一个 slot view。供前端展示仓位骨架。"""
    slot_index = record.get("slot_index", 0)
    slot_id = record.get("slot_id", f"{roi_id}_slot_{slot_index:03d}")
    slot_key = f"{roi_id}_{slot_index}"
    slot_bbox = slot_bbox_map.get(slot_key, [0, 0, 0, 0])
    slot_crop_path = slot_crop_map.get(slot_key, "")
    slot_image_url = f"/api/jobs/{job_id}/artifacts/{slot_crop_path}" if slot_crop_path else ""
    return {
        "slot_id": slot_id,
        "slot_index": slot_index,
        "bbox_px": slot_bbox,
        "components": [],
        "ocr_text": "",
        "ocr_confidence": 0.0,
        "slot_image_url": slot_image_url,
    }


def _assemble_roi_with_components(
    roi_entry: dict,
    slot_bbox_map: dict,
    slot_crop_map: dict,
    jobs_style: str,
    job_id: str,
) -> dict:
    """component_summary.roi_results 单节点 → 前端 roi 视图（含 slot 装配 + 坐标变换）。"""
    roi_id = str(roi_entry.get("roi_id", ""))
    image_url = f"/api/jobs/{job_id}/artifacts/{roi_entry.get('roi_png_path', '') or ''}"
    slots: list[dict] = []
    for slot_result in roi_entry.get("slot_results", []) or []:
        slot_id = slot_result.get("slot_id", "")
        slot_index = slot_result.get("slot_index", 0)
        slot_bbox = slot_bbox_map.get(f"{roi_id}_{slot_index}", [0, 0, 0, 0])
        x0, y0 = slot_bbox[0], slot_bbox[1]
        view = _build_slot_view(
            slot_id, slot_index, slot_result,
            slot_bbox_map, slot_crop_map,
            jobs_style, roi_id, x0, y0, job_id,
        )
        if view is not None:
            slots.append(view)
    return {
        "roi_id": roi_id,
        "roi_index": roi_entry.get("roi_index", 1),
        "image_url": image_url,
        "slots": slots,
    }


def get_component_review_data(ctx: AppContext, job_id: str) -> dict:
    """合并元件检测和仓位结果，返回前端审核数据结构（rois/slots/components）。

    编排流程：
      1) DB 优先读 component_summary / slot_summary（MQ 路径只写 DB）
      2) 读 jobs.style 基色
      3) 遍历 rois → 对每个 roi 调用 _assemble_roi_with_components 装配
      4) component_summary 为空时退化用 slot_summary 占位
    """
    try:
        component_summary = read_component_summary(ctx, job_id)
        slot_summary = read_slot_summary(ctx, job_id)

        jobs_style = "白底黑字"
        try:
            with ctx.session() as session:
                job_row = get_job(session, job_id)
            if job_row:
                jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))
        except Exception as db_exc:
            logger.warning(f"get_component_review_data 读 jobs.style 失败,使用默认: {db_exc}")

        slot_bbox_map = read_slot_bbox_map(slot_summary)
        slot_crop_map = read_slot_crop_map(slot_summary)

        component_roi_results = component_summary.get("roi_results", [])
        if component_roi_results:
            rois = [
                _assemble_roi_with_components(
                    roi_entry, slot_bbox_map, slot_crop_map, jobs_style, job_id,
                )
                for roi_entry in component_roi_results
            ]
        else:
            # 退化路径：component_summary 为空, 用 slot_summary.records 占位(空 components)
            rois = []
            for roi_entry in slot_summary.get("roi_results", []) or []:
                roi_id = str(roi_entry.get("roi_id", ""))
                image_url = f"/api/jobs/{job_id}/artifacts/{str(roi_entry.get('roi_png_path', '') or '')}"
                slots = [
                    _build_empty_slot_view(roi_id, rec, slot_bbox_map, slot_crop_map, job_id)
                    for rec in roi_entry.get("records", []) or []
                ]
                rois.append({
                    "roi_id": roi_id,
                    "roi_index": roi_entry.get("roi_index", 1),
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
    """保存元件审核结果:
    1) 写出 corrected_component_summary.json(供 Excel 导出 + 前端回放)
    2) 平铺 detections 到 component_detections 表(供 SQL 查询/聚合)
    3) 更新 jobs.status=completed
    """
    add_job_log(
        ctx, job_id, Step.REVIEW_SAVE_START,
        f"review save start rois={len(rois or [])}",
        log_level="INFO",
    )
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        employee_id = row["employee_id"]
        created_at = row.get("created_at")
        jobs_style = normalize_jobs_style(row.get("style", "白底黑字"))

        job_root = ctx.job_root(employee_id, created_at, job_id)
        component_summary_dir = job_root / "component_yolo"
        comp_path = component_summary_dir / "component_summary.json"

        if comp_path.exists():
            with open(comp_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)
        else:
            component_summary = {}

        # 以 raw component_summary.json 为基底,按 slot_id 索引化;
        # 前端传来的 rois 仅作为"待覆盖项"做局部 merge——避免清空前端没传的 slot。
        # 之前用 component_summary["roi_results"] = [] + 整体重建,
        # 会导致前端没传的 slot 数据丢失(典型场景: 前端审核页因 Pinia 缓存/DB 路径只看到部分 slot)。
        existing_rois = component_summary.get("roi_results", []) or []
        existing_slots_by_id: dict[str, dict] = {}
        for _roi in existing_rois:
            for _slot in _roi.get("slot_results", []) or []:
                _sid = str(_slot.get("slot_id", ""))
                if _sid:
                    existing_slots_by_id[_sid] = _slot

        # 同步收集用于双写到 component_detections 的扁平化记录（仅前端传来的 slot）
        flat_detections: list[dict] = []
        # 跟踪前端传来的 slot_id 集合,用于 DB 增量更新
        incoming_slot_ids: list[str] = []

        for roi_entry in rois:
            roi_id = roi_entry.get("roi_id", "")
            roi_index = roi_entry.get("roi_index", 0)
            roi_png_path = roi_entry.get("roi_png_path", "")

            slot_results = []
            for slot in roi_entry.get("slots", []):
                slot_id = slot.get("slot_id", "")
                slot_index = slot.get("slot_index", 0)

                slot_style = resolve_final_style(jobs_style, str(slot.get("slot_annotation", "") or "").strip())
                slot_common_code_save = str(slot.get("slot_common_code", "") or "").strip()

                detections = []
                for comp in slot.get("components", []):
                    # 剔除未匹配到的元件，不写入 Excel 和更新后的数据文件
                    review_reason = comp.get("review_reason", "")
                    if "未匹配到" in review_reason:
                        continue
                    # DPA/MPA/CVM/DPM 元件过滤：top_left_corner 等于公共仓号则跳过
                    # 判定 meter 类型时只用 id_text / matched_mapping_key,
                    # 二者都空时才回退到 LLM 描述字段(line3='多功能電路分析表' 等)。
                    comp_type_id = (
                        (comp.get("id_text", "") or "").strip().upper() + " " +
                        (comp.get("matched_mapping_key", "") or "").strip().upper()
                    )
                    is_meter_save = any(
                        re.search(r'(?<![A-Z0-9])' + re.escape(t) + r'(?![A-Z0-9])', comp_type_id)
                        for t in ("DPA", "MPA", "CVM", "DPM")
                    )
                    if not is_meter_save and not comp_type_id.strip():
                        spec_blob = " ".join(
                            (comp.get(k, "") or "").strip().upper()
                            for k in ("specification", "line1", "line2", "line3", "line4")
                        )
                        if (
                            "电路分析" in spec_blob
                            or "POWER ANALYZER" in spec_blob
                            or "MULTI-FUNCTION POWER" in spec_blob
                        ):
                            is_meter_save = True
                    comp_tlc = str(comp.get("top_left_corner", "") or "").strip()
                    if slot_common_code_save and is_meter_save:
                        slot_common_norm_save = correct_slot_code(slot_common_code_save)
                        comp_tlc_norm = correct_slot_code(comp_tlc)
                        if comp_tlc_norm and comp_tlc_norm == slot_common_norm_save:
                            logger.info(
                                "save_component_review 过滤仓号等于公共仓号的仪表元件: "
                                "slot=%s id=%s tlc=%s common=%s",
                                slot_id, comp.get("id_text", ""), comp_tlc, slot_common_norm_save,
                            )
                            continue
                    # style 字段：元件级优先，回退到 slot 级；非法/方向不符的历史残留归一为基色默认
                    comp_style = str(comp.get("style", "") or "").strip()
                    if comp_style not in STYLE_VALUES or not style_matches_base(comp_style, jobs_style):
                        comp_style = slot_style
                    detection_id = build_detection_id(slot_id, len(detections), job_id)
                    detection_record = {
                        "detection_id": detection_id,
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
                        "style": comp_style,
                    }
                    detections.append(detection_record)

                    # 平铺用于双写 DB;Excel 导出仅依赖 JSON,DB 字段冗余写即可
                    flat_detections.append({
                        "job_id": job_id,
                        "slot_id": slot_id,
                        "detection_id": detection_id,
                        "score": detection_record["score"],
                        "id_text": detection_record["id_text"],
                        "specification": detection_record["specification"],
                        "line1": detection_record["line1"],
                        "line2": detection_record["line2"],
                        "line3": detection_record["line3"],
                        "line4": detection_record["line4"],
                        "top_left_corner": detection_record["top_left_corner"],
                        "top_right_corner": detection_record["top_right_corner"],
                        "review_reason": detection_record["review_reason"],
                        "style": comp_style,
                    })

                slot_results.append({
                    "slot_id": slot_id,
                    "slot_index": slot_index,
                    "component_count": len(detections),
                    "detections": detections,
                    "slot_annotation": slot_style,
                    "slot_common_code": slot_common_code_save,
                })

                # 标记为"前端传来",从 existing_slots_by_id 中移除（剩下的就是没传的,要保留原状）
                existing_slots_by_id.pop(slot_id, None)
                if slot_id:
                    incoming_slot_ids.append(slot_id)

            component_summary["roi_results"].append({
                "roi_id": roi_id,
                "roi_index": roi_index,
                "roi_png_path": roi_png_path,
                "slot_results": slot_results,
            })

        # 把前端没传的 slot 重新补回 component_summary["roi_results"]（保持原状）
        # 按 roi_id 重新挂回各自 ROI;若原 slot 的 roi_id 找不到对应 ROI 则挂到最后一个 ROI
        if existing_slots_by_id:
            preserved = list(existing_slots_by_id.values())
            last_roi_index = len(component_summary["roi_results"]) - 1
            for preserved_slot in preserved:
                preserved_roi_id = ""  # 旧数据无 roi_id 关联信息,挂到最后一个 ROI
                attached = False
                if preserved_roi_id:
                    for _roi in component_summary["roi_results"]:
                        if _roi.get("roi_id") == preserved_roi_id:
                            _roi.setdefault("slot_results", []).append(preserved_slot)
                            attached = True
                            break
                if not attached and last_roi_index >= 0:
                    component_summary["roi_results"][last_roi_index].setdefault(
                        "slot_results", []
                    ).append(preserved_slot)
            logger.info(
                "save_component_review 保留前端未传入的 slot: job_id=%s preserved=%d",
                job_id, len(preserved),
            )

        component_summary_dir.mkdir(parents=True, exist_ok=True)
        corrected_path = component_summary_dir / "corrected_component_summary.json"
        with open(corrected_path, "w", encoding="utf-8") as f:
            json.dump(component_summary, f, ensure_ascii=False, indent=2)

        # 仓位摘要路径:不再依赖 jobs.slot_summary_path(已删除),直接按约定路径读取
        slot_summary = {}
        slot_summary_dir = job_root / "slot_yolo"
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

        # 同步:把每个 slot 的 slot_common_code 写入 Redis,供 DB 路径读取时合并
        try:
            from app.services.slot_common_code_cache import put_slot_common_code_bulk
            cache_map: dict[str, str] = {}
            for _roi in component_summary.get("roi_results", []) or []:
                for _slot in _roi.get("slot_results", []) or []:
                    _sid = str(_slot.get("slot_id", ""))
                    _code = str(_slot.get("slot_common_code", "") or "").strip()
                    if _sid and _code:
                        cache_map[_sid] = _code
            if cache_map:
                put_slot_common_code_bulk(ctx, job_id, cache_map)
                logger.info(
                    "save_component_review 同步 slot_common_code 到 Redis: job_id=%s slots=%d",
                    job_id, len(cache_map),
                )
        except Exception as cache_exc:
            logger.warning("save_component_review 同步 Redis 失败: %s", cache_exc)

        # 双写:component_detections + jobs.status=completed
        # 仅对前端传来的 slot 做 delete_by_slot + bulk_upsert（增量覆盖）,
        # 不会清空前端没传的 slot 在 DB 里的历史数据——与上面 corrected json 的 merge 策略一致。
        # delete_by_slot(commit=False) 与 bulk_upsert 共用一个事务:任一步骤失败都整体回滚,
        # 避免 delete 已生效但 upsert 失败导致的"slot 数据凭空消失"。
        from app.repositories import (
            bulk_upsert as repo_bulk_upsert,
            delete_by_slot as repo_delete_by_slot,
            update_job as repo_update_job,
        )
        with ctx.session() as session:
            upserted = 0
            db_write_ok = True
            try:
                # 1) 先删前端传来的 slot 旧行(commit=False, 与 bulk_upsert 同事务)
                for _sid in incoming_slot_ids:
                    repo_delete_by_slot(session, job_id, _sid, commit=False)
                # 2) 再 bulk_upsert 新的 flat_detections（内部 commit）
                if flat_detections:
                    upserted = repo_bulk_upsert(session, flat_detections)
                logger.info(
                    "save_component_review 双写 DB(增量): job_id=%s incoming_slots=%d detections=%d",
                    job_id, len(incoming_slot_ids), upserted,
                )
            except Exception as db_exc:
                db_write_ok = False
                # 回滚整个事务(删除 + upsert)，保留 slot 旧数据
                logger.error(
                    "save_component_review 双写 DB 失败(事务已回滚, slot 旧数据保留): "
                    "job_id=%s incoming_slots=%d err=%s",
                    job_id, len(incoming_slot_ids), db_exc,
                )
            # jobs.status=completed 与 DB 写入解耦：失败也照常标记 completed,
            # 仅日志告警（前端 Excel 导出仍可走 corrected_component_summary.json）
            repo_update_job(session, job_id, status="completed")
            logger.info(
                "save_component_review 双写 DB 状态: job_id=%s ok=%s",
                job_id, db_write_ok,
            )

        return {"data": {"status": "ok", "job_id": job_id, "corrected_path": str(corrected_path)}}
    except (NotFoundError, BadRequestError, DatabaseError) as exc:
        add_job_log(
            ctx, job_id, Step.REVIEW_SAVE_FAILED,
            f"review save failed: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        raise
    except Exception as db_exc:
        logger.error(f"Service save_component_review failed: {db_exc}")
        add_job_log(
            ctx, job_id, Step.REVIEW_SAVE_FAILED,
            f"review save failed: {type(db_exc).__name__}: {db_exc}",
            log_level="ERROR",
        )
        raise DatabaseError(message=f"数据库错误: {db_exc}")
    else:
        add_job_log(
            ctx, job_id, Step.REVIEW_SAVE_DONE,
            f"review save done corrected={Path(corrected_path).name}",
            log_level="INFO",
        )
