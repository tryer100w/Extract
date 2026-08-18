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

# Redis 键: component_detection_id → component_mapping_id 的精确映射,
# 用于"覆盖元件映射表"时绕过 LLM 文字差异,直接定位唯一映射行
_COMP_MAPPING_REDIS_KEY = "cabinet_extra:component_detection_to_mapping:v1"
_COMP_MAPPING_REDIS_TTL = 3600  # 1 小时,失效可由下次 save 时重建
from app.repositories import get_job, update_job


def _record_detection_mapping_link(
    ctx, det_db_id: int | None, mapping_id: int | None
) -> None:
    """在 Redis 写入 component_detections.id → component_mappings.id 的精确键值对.

    入参:
      - det_db_id: component_detections 表的主键 (整数)
      - mapping_id: 检测阶段已经匹配到的 component_mappings 表主键 (整数)

    写入前不再做任何反查/匹配: 检测阶段 fill_mapping_details 已经直接通过
    component_mapping dict[text_info] 完成匹配, 该 dict 来自 mapping_repository.load_all,
    每条 entry 自带 id, 即 mapping_id。Redis 仅承担 (det_db_id, mapping_id) 这对键值的
    持久化, 供审核"覆盖元件映射表"按 DB 主键精确锁定唯一 mapping 行。

    检测_id 为空 / Redis 不可用 / 写入异常: 仅记警告日志, 不抛异常.
    """
    if not det_db_id or not mapping_id:
        return
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return
        key = f"{_COMP_MAPPING_REDIS_KEY}:{int(det_db_id)}"
        redis_client.setex(key, _COMP_MAPPING_REDIS_TTL, str(int(mapping_id)))
    except Exception as e:
        logger.warning(
            "写入 component_detections.id→component_mappings.id Redis 键值对失败: "
            "det_db_id=%s mapping_id=%s err=%s",
            det_db_id, mapping_id, e,
        )


def _lookup_detection_mapping_id(ctx, comp_detection_db_id: int | str | None) -> int | None:
    """从 Redis 查 component_detections.id 对应的 component_mappings.id.

    入参: component_detections 的数据库主键 (整数或可转 int 的字符串).
    命中即返回 mapping_id; 失败或键缺失返回 None.
    """
    if comp_detection_db_id is None or comp_detection_db_id == "":
        return None
    try:
        db_id = int(comp_detection_db_id)
    except (TypeError, ValueError):
        return None
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return None
        key = f"{_COMP_MAPPING_REDIS_KEY}:{db_id}"
        raw = redis_client.get(key)
        if raw is None:
            return None
        return int(raw)
    except Exception as e:
        logger.warning(
            "读 component_detections.id→component_mappings.id Redis 映射失败: "
            "db_id=%s err=%s",
            db_id, e,
        )
        return None


def _record_detection_mapping_link_bulk(
    ctx,
    items: "list[tuple[int, int]] | list[tuple[int | None, int | None]]",
) -> int:
    """批量写入 component_detections.id → component_mappings.id 键值对.

    items 中每个元素是 (det_db_id, mapping_id); 任一为 None/0 跳过.
    检测阶段同时能拿到 (DB 主键, 已匹配到的 mapping 主键) 时直接调用此函数批量写入,
    不再做文本反查/匹配. 返回成功写入的键数.
    """
    if not items:
        return 0
    redis_client = ctx.redis
    if redis_client is None:
        return 0
    written = 0
    for det_db_id, mapping_id in items:
        if not det_db_id or not mapping_id:
            continue
        try:
            redis_client.setex(
                f"{_COMP_MAPPING_REDIS_KEY}:{int(det_db_id)}",
                _COMP_MAPPING_REDIS_TTL,
                str(int(mapping_id)),
            )
            written += 1
        except Exception as e:
            logger.warning(
                "批量写 detection→mapping Redis 失败: "
                "det_db_id=%s mapping_id=%s err=%s",
                det_db_id, mapping_id, e,
            )
    return written
from app.utils import build_detection_id
from app.services.component import (
    is_meter_detection,
    normalize_jobs_style,
    read_component_summary,
    resolve_final_style,
    resolve_job_dir_by_id,
)
from app.services.component.io import (
    read_slot_bbox_map,
    read_slot_crop_map,
    read_slot_summary,
)
from app.services.component.style import STYLE_VALUES, style_matches_base
from app.services.component.text import correct_slot_code, normalize_component_text
from app.services.jobs.excel_export import generate_excel
from app.services.jobs.log import Step, add_job_log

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
        # 每条 comp 命中 component_mappings 后, 把 component_mappings.id 透传到 comp dict,
        # 检测/保存阶段会拿到 component_detections.id 后, 按 (det_db_id, mapping_id) 一对直接写 Redis。
        # doubao 路径的匹配发生在 fill_mapping_details, 它已把 comp["mapping_id"] 写好;
        # 非 doubao 路径在本函数内匹配命中时再覆盖。未命中的 comp 不带 mapping_id(为 None)。
        try:
            mapping_id_for_redis: int | None = (
                int(comp.get("mapping_id"))
                if comp.get("mapping_id") is not None
                else None
            )
        except (TypeError, ValueError):
            mapping_id_for_redis = None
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
                # 该 mapping_entry 来自 mapping_repository.load_all, 自带 id 字段;
                # 这里直接取, 不再走任何文本反查或单独的 SQL 查询.
                try:
                    mapping_id_for_redis = int(mapping_entry.get("id")) if mapping_entry.get("id") is not None else None
                except (TypeError, ValueError):
                    mapping_id_for_redis = None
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
                    review_reason = "已在元件映射表中找到匹配"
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
            # 当匹配上 component_mappings 后, 把对应行的 DB 主键透出给下游。
            # 下游(save_component_review / 检测阶段 bulk_upsert_returning_ids)拿到
            # component_detections.id 后, 即可 (det_db_id, mapping_id) 一对直接写 Redis。
            # 这样 Redis 不参与任何文本反查, 仅承担持久化键值对。
            "mapping_id": mapping_id_for_redis,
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
    detection_db_id_map: dict | None = None,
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
        # 解析 comp 的 DB 主键: detection_db_id_map[detection_id(字符串)] → DB id
        # 由 get_component_review_data 从 component_detections 表加载后传入.
        det_id_str = str(det.get("detection_id", "") or "")
        comp_db_id: int | None = None
        if det_id_str and isinstance(detection_db_id_map, dict):
            comp_db_id = detection_db_id_map.get(det_id_str)
        components.append({
            "id": comp_db_id,  # component_detections.id(DB 主键), 审核覆盖时反查 Redis 唯一映射行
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
            # 用于 _overwrite_component_mapping 的 target_key 计算
            "matched_mapping_key": det.get("matched_mapping_key", "") or "",
            # 匹配到的 component_mappings.id（fill_mapping_details 阶段写入 det），
            # 审核保存时前端原样回传, 后端可再以 (component_detections.id, mapping_id)
            # 一对直接写 Redis, 不依赖 matched_mapping_key 反查。
            "mapping_id": det.get("mapping_id"),
            # 该 component 在 component_detections 表里的唯一 id (由 save 时 build_detection_id 生成)
            # 前端在保存时会原样回传,后端用 Redis 中"detection_id→mapping_id"映射定位唯一映射行
            "detection_id": det_id_str,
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
    detection_db_id_map: dict | None = None,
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
            detection_db_id_map=detection_db_id_map,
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
      2) 从 component_detections 表加载 detection_id → DB 主键 id 的映射,
         用于把 comp["id"] 写入返回结果, 审核覆盖时前端回传给后端做 Redis 反查.
      3) 读 jobs.style 基色
      4) 遍历 rois → 对每个 roi 调用 _assemble_roi_with_components 装配
      5) component_summary 为空时退化用 slot_summary 占位
    """
    try:
        component_summary = read_component_summary(ctx, job_id)
        slot_summary = read_slot_summary(ctx, job_id)

        jobs_style = "白底黑字"
        try:
            with ctx.session() as session:
                job_row = get_job(session, job_id)
                # detection_id(字符串) → component_detections.id(DB 主键) 映射, 供
                # _build_slot_view 把 comp["id"] 填进返回 dict, 前端保存时回传即能
                # 走 Redis "覆盖元件映射表" 精确路径。
                try:
                    rows = session.execute(
                        __import__('sqlalchemy').text(
                            "SELECT id, detection_id FROM cabinet_extra.component_detections "
                            "WHERE job_id = :jid"
                        ),
                        {"jid": job_id},
                    ).mappings().all()
                    detection_db_id_map: dict[str, int] = {
                        str(r["detection_id"]): int(r["id"]) for r in rows
                    }
                except Exception as map_exc:
                    logger.warning(
                        "get_component_review_data 读 component_detections 失败: %s", map_exc
                    )
                    detection_db_id_map = {}
            if job_row:
                jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))
        except Exception as db_exc:
            logger.warning(f"get_component_review_data 读 jobs.style 失败,使用默认: {db_exc}")
            detection_db_id_map = {}

        slot_bbox_map = read_slot_bbox_map(slot_summary)
        slot_crop_map = read_slot_crop_map(slot_summary)

        component_roi_results = component_summary.get("roi_results", [])
        # 把 slot_summary.records 索引为 (roi_id, slot_index) -> record, 用于补全
        # "有 component_summary 但未检测出元件的 slot" —— 这些 slot 在 component_summary
        # 里没有对应 slot_result,如果不补全,前端刷新后只看到有元件的 slot。
        slot_summary_records_index: dict[tuple[str, int], dict] = {}
        for roi_entry in slot_summary.get("roi_results", []) or []:
            roi_id_s = str(roi_entry.get("roi_id", ""))
            for rec in roi_entry.get("records", []) or []:
                try:
                    slot_summary_records_index[(roi_id_s, int(rec.get("slot_index") or 0))] = rec
                except (TypeError, ValueError):
                    continue

        if component_roi_results:
            rois = []
            for roi_entry in component_roi_results:
                roi_view = _assemble_roi_with_components(
                    roi_entry, slot_bbox_map, slot_crop_map, jobs_style, job_id,
                    detection_db_id_map=detection_db_id_map,
                )
                roi_id = roi_view["roi_id"]
                existing_slot_indexes = {int(s.get("slot_index") or 0) for s in roi_view.get("slots", [])}
                # 用 slot_summary 补全未在 component_summary 中出现的 slot
                for (ridx, sidx), rec in slot_summary_records_index.items():
                    if ridx != roi_id or sidx in existing_slot_indexes:
                        continue
                    empty_view = _build_empty_slot_view(
                        roi_id, rec, slot_bbox_map, slot_crop_map, job_id
                    )
                    if empty_view is not None:
                        roi_view.setdefault("slots", []).append(empty_view)
                if roi_view.get("slots"):
                    roi_view["slots"].sort(key=lambda s: int(s.get("slot_index") or 0))
                    rois.append(roi_view)
            # 还有可能 component_summary 完全没收录某个 ROI,但 slot_summary 有
            covered_rids = {r["roi_id"] for r in rois}
            for roi_entry in slot_summary.get("roi_results", []) or []:
                rid = str(roi_entry.get("roi_id", ""))
                if rid in covered_rids:
                    continue
                image_url = f"/api/jobs/{job_id}/artifacts/{str(roi_entry.get('roi_png_path', '') or '')}"
                slots = [
                    _build_empty_slot_view(rid, rec, slot_bbox_map, slot_crop_map, job_id)
                    for rec in roi_entry.get("records", []) or []
                ]
                if slots:
                    rois.append({
                        "roi_id": rid,
                        "roi_index": roi_entry.get("roi_index", 1),
                        "image_url": image_url,
                        "slots": slots,
                    })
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


def _overwrite_component_mapping(
    ctx: AppContext,
    rois: list,
    target_keys: list[str] | None = None,
) -> dict[str, Any]:
    """把审核后的(line1-line4)回写到 component_mappings 表.

    匹配规则: 按 matched_mapping_key > id_text > specification 顺序在映射表中查找对应 text_info。
    - 命中则用前端编辑后的 line1-line4 覆盖映射项,空字符串视为"保留原值"。
    - 映射 key 不存在时跳过(不创建新条目,避免误把单次审核结果固化为全局映射)。
    - 多个 component 命中同一映射项时,后写的覆盖前写,只算 1 次。
    - 失败仅记录日志,不抛错(主流程不应被覆盖失败打断)。

    target_keys 限制只覆盖哪些 mapping key(只允许本次编辑 component 的目标 key)。
    - None / []：向后兼容旧调用方,会覆盖 rois 中所有 component 的 mapping key。
    - 非空：仅对集合内的 key 做覆盖(避免"只编辑 1 个 component 却覆盖全 job")。

    Returns: {"keys": [实际被更新的映射项 text_info 列表(去重)],
              "count": 实际被 update 的行数(去重后)}
    """
    overwritten: list[str] = []
    overwritten_count: int = 0  # 实际被 update 的行数(去重后)
    if not rois:
        return {"keys": overwritten, "count": overwritten_count}

    try:
        from app.repositories import mapping_repository as _map_repo
    except Exception:
        return {"keys": overwritten, "count": overwritten_count}

    # 把 target_keys 转成 set,快速查;为 None/[] 时允许全量覆盖(向后兼容)
    target_filter: set[str] | None = (
        {str(k).strip() for k in target_keys if k}
        if target_keys else None
    )

    # 收集要覆盖的 component,优先用 Redis 中"detection_id→mapping_id"做精确匹配,
    # 找不到 mapping_id 时退回文本模糊匹配(target_key 候选)。
    # entries:
    #   - {"mapping_id": int, "text_info": str, "fields": dict} - 通过 Redis 精确得到
    #   - {"target_key": str, "fields": dict} - 文本匹配路径
    updates: list[dict] = []
    seen_mapping_ids: set[int] = set()
    seen_target_keys: set[str] = set()

    for roi_entry in rois or []:
        for slot in roi_entry.get("slots") or []:
            for comp in slot.get("components") or []:
                # 优先用 __edited__ 标记:前端在编辑元件时会置 true,后端只覆盖
                # 用户本次编辑的 component,不会误覆盖全 job。
                if not comp.get("__edited__", False):
                    continue
                review_reason = str(comp.get("review_reason", "") or "").strip()
                if "未匹配到" in review_reason:
                    continue
                # 取前端编辑后的 line1-line4,空值保留原值(以 None 占位)
                fields: dict[str, str] = {}
                for fname in ("line1", "line2", "line3", "line4"):
                    v = comp.get(fname, "")
                    fields[fname] = "" if v is None else str(v)

                # 路径 1: 通过 detection_id 查 Redis 拿 mapping_id
                det_id = str(comp.get("detection_id") or "").strip()
                if det_id:
                    mapping_id = _lookup_detection_mapping_id(ctx, det_id)
                    if mapping_id and mapping_id not in seen_mapping_ids:
                        seen_mapping_ids.add(mapping_id)
                        # 若传了 target_keys 过滤且不是 mapping_id 形式,跳过
                        if target_filter is not None and all(
                            not k.startswith("__comp__:") for k in target_filter
                        ):
                            # target_filter 不含 detection 标记,继续过滤
                            pass
                        # 尝试直接从 mapping_id 拿 row
                        try:
                            with ctx.session() as session:
                                from app.models.orm import ComponentMapping as _Cm
                                obj = session.get(_Cm, int(mapping_id))
                                if obj:
                                    updates.append({
                                        "mapping_id": int(obj.id),
                                        "text_info": str(obj.text_info),
                                        "fields": fields,
                                    })
                                    continue
                        except Exception as e:
                            logger.warning(
                                "_overwrite_component_mapping 通过 mapping_id 直查失败: "
                                "det_id=%s mapping_id=%s err=%s",
                                det_id, mapping_id, e,
                            )

                # 路径 2: 文本模糊匹配
                matched = str(comp.get("matched_mapping_key", "") or "").strip()
                key_candidates = [
                    matched,
                    str(comp.get("id_text", "") or "").strip(),
                    str(comp.get("specification", "") or "").strip(),
                ]
                target_key = next((k for k in key_candidates if k), "")
                if not target_key:
                    continue
                if target_key in seen_target_keys:
                    continue
                # 若传了 target_keys 过滤,跳过不在白名单里的 key
                if target_filter is not None and target_key not in target_filter:
                    continue
                seen_target_keys.add(target_key)
                updates.append({"target_key": target_key, "fields": fields})

    if not updates:
        return {"keys": overwritten, "count": overwritten_count}

    # 在事务中:对每个 entry,直接 UPDATE component_mappings。
    from app.models.orm import ComponentMapping

    try:
        with ctx.session() as session:
            for entry in updates:
                fields = entry["fields"]
                row = None
                # 路径 1: 已通过 detection_id 查到 mapping_id
                if "mapping_id" in entry:
                    obj = session.get(ComponentMapping, entry["mapping_id"])
                    if obj is not None:
                        row = {
                            "id": obj.id,
                            "text_info": obj.text_info,
                            "line1": obj.line1 or "",
                            "line2": obj.line2 or "",
                            "line3": obj.line3 or "",
                            "line4": obj.line4 or "",
                        }
                else:
                    # 路径 2: 文本模糊匹配
                    key = entry["target_key"]
                    row = _map_repo.get_by_text(session, key)
                    if not row:
                        # 文本不匹配时,尝试以下几类宽松匹配(避免 LLM/人工编辑引入的差异):
                        #   1) 大小写无关精确匹配 (ilike 'key')
                        #   2) 以 key 开头的行 (ilike 'key%'),适配 'BBC' vs 'BBC.'
                        #   3) 去除末尾标点(. , ;)后再匹配
                        from sqlalchemy import select as _select
                        obj = None
                        for pattern in (key, f"{key}%"):
                            stmt = _select(ComponentMapping).where(
                                ComponentMapping.text_info.ilike(pattern)
                            )
                            obj = session.execute(stmt).scalar_one_or_none()
                            if obj is not None:
                                break
                        if obj is None:
                            stripped = key.rstrip(".,; ")
                            if stripped and stripped != key:
                                for pattern in (stripped, f"{stripped}%"):
                                    stmt = _select(ComponentMapping).where(
                                        ComponentMapping.text_info.ilike(pattern)
                                    )
                                    obj = session.execute(stmt).scalar_one_or_none()
                                    if obj is not None:
                                        break
                        if obj is None:
                            continue
                        row = {
                            "id": obj.id,
                            "text_info": obj.text_info,
                            "line1": obj.line1 or "",
                            "line2": obj.line2 or "",
                            "line3": obj.line3 or "",
                            "line4": obj.line4 or "",
                        }
                # 空值保留原值
                new_line1 = fields["line1"] or row.get("line1", "")
                new_line2 = fields["line2"] or row.get("line2", "")
                new_line3 = fields["line3"] or row.get("line3", "")
                new_line4 = fields["line4"] or row.get("line4", "")
                updated = _map_repo.update(
                    session,
                    int(row["id"]),
                    row["text_info"],
                    new_line1,
                    new_line2,
                    new_line3,
                    new_line4,
                )
                if updated:
                    # 去重:同一 mapping key 被多个 component 命中时只算 1 条
                    text_info = updated.get("text_info", entry.get("target_key", ""))
                    if text_info and text_info not in overwritten:
                        overwritten.append(text_info)
                        overwritten_count += 1
            session.commit()
    except Exception as exc:
        logger.warning(
            "_overwrite_component_mapping 失败(已回滚): entries=%d err=%s",
            len(updates), exc,
        )
        try:
            # ctx.session 已 try/except,无法访问 session;仅日志告警
            pass
        except Exception:
            pass
        return {"keys": [], "count": 0}

    # 写后失效 Redis 缓存,确保下次 load_component_mapping 命中新值
    try:
        from app.services.component.mapping_service import _invalidate_cache
        _invalidate_cache(ctx)
    except Exception:
        pass

    return {"keys": overwritten, "count": overwritten_count}


# 2026-08 重构：save_component_review 真实实现已迁至 jobs/service.py
# 本模块仅保留旧 import 路径 ``from app.services.component.review import save_component_review``
# 的兼容 shim（使用 PEP 562 模块级 __getattr__ 避免与 jobs.service 的循环导入）。
def __getattr__(name):  # PEP 562 lazy module attribute
    if name in ("save_component_review", "save_component_review_async"):
        from app.services.jobs import service as _jobs_service
        value = getattr(_jobs_service, name)
        # 缓存到模块上,避免后续重复走 __getattr__
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
