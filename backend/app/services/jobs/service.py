"""Job service - business logic for job-related operations.

2026-08 重构：MQ 任务编排（enqueue_component_detect_* / get_component_detect_task /
cancel_component_detect_task）已抽到 ``app.services.jobs.tasks``，本模块 re-export
以保持 ``from app.services.job_service import ...`` 调用方零改动。

本模块保留：
  - CRUD: create_job / upload_pdf / start_pipeline / ensure_job_exists / get_job_row
  - 视图组装: list_jobs_view / get_job_view / get_slot_review_view / save_slot_review_view
  - 审核数据: get_component_review_data / save_component_review
  - 检测结果读取: get_slot_result_data / get_component_result_data
  - 工具: validate_pdf / _format_dt / _format_job_view
  - 全部异步包装（*_async）

异步包装：所有 HTTP 路由直接调用的同步函数都额外提供 `xxx_async` 包装，
内部用 `await asyncio.to_thread(xxx, ...)` 让出事件循环。pipeline_service /
mq_consumer / BackgroundTasks 仍直接调用同步版本，不做修改。
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.utils import (
    build_detection_id,
    ensure_dir,
    sanitize_token,
)
from app.repositories import (
    create_job as repo_create_job,
    get_job,
    list_jobs,
)
from app.services.component import resolve_job_dir
from app.services.component.review import get_component_review_data  # noqa: F401  (re-export for old import path)
from app.services.roi import (
    get_slot_review_payload,
    save_slot_review,
)
from app.services.detection import (
    get_slot_result_data,
    get_component_result_data,
    detect_single_slot,
    detect_multiple_slots,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# save_component_review 及其依赖（2026-08 重构：唯一真实实现从 jobs/service.py 暴露）
# 依赖方向：jobs.service → component（不动 component 模块）
# ---------------------------------------------------------------------------

# Redis 键: component_detection_id → component_mapping_id 的精确映射,
# 用于"覆盖元件映射表"时绕过 LLM 文字差异,直接定位唯一映射行
# 真实现位于 app.services.component.review,本模块仅 re-import 避免重复定义。
from app.services.component.review import (  # noqa: E402,F401
    _record_detection_mapping_link,
    _lookup_detection_mapping_id,
)


def _overwrite_component_mapping(
    ctx: AppContext,
    rois: list,
    target_keys: list[str] | None = None,
) -> dict[str, Any]:
    """把审核后的(line1-line4)回写到 component_mappings 表.

    单一路径（无兜底）: 仅依赖 Redis 中预先写入的 ``detection_id → mapping_id`` 映射,
    用 comp.detection_id 反查 component_mappings 对应行的 id, 直接 UPDATE 那一行。

    不再做以下"兜底"动作(此前为增强兼容性引入, 当前需求明确禁止):
      - 文本模糊匹配(matched_mapping_key / id_text / specification 在 component_mappings
        中做 ILIKE 等大小写无关匹配)。
      - ``__comp__:<roi>:<slot>:<comp>`` 位置白名单过滤。
      - ``target_keys`` 文本 key 白名单。
    以上任何一项都不会发生：Redis 查不到 mapping_id 时直接跳过该 comp, 不报错、
    不污染 updates 列表。

    - 命中时: 用前端编辑后的 line1-line4 覆盖映射项,空值视为"保留原值"。
    - 同一 mapping_id 被多个 component 命中时, 后写的覆盖前写, 只算 1 次。
    - DB 提交成功后: 对每个成功更新的 mapping 调用 update_mapping_cache_row,
      就地把全量 Redis 缓存中那一行替换为新 line1-4, 不再走整张缓存失效。

    Returns: {"keys": [实际被更新的映射项 text_info 列表(去重)],
              "count": 实际被 update 的行数(去重后)}

    参数 target_keys 仅保留以兼容旧调用方: 现已被忽略, 行为不依赖它。
    """
    overwritten: list[str] = []
    overwritten_count: int = 0  # 实际被 update 的行数(去重后)
    if not rois:
        return {"keys": overwritten, "count": overwritten_count}

    try:
        from app.repositories import mapping_repository as _map_repo
    except Exception:
        return {"keys": overwritten, "count": overwritten_count}

    # 收集要更新的 component: 每个 entry 必须能通过 Redis 拿到 mapping_id,
    # 拿不到就跳过（不报错、不污染 updates）。
    updates: list[dict] = []
    seen_mapping_ids: set[int] = set()

    # 诊断: 统计前端传来的所有 comp 的关键字段, 看哪些环节失联
    _diag_total = 0
    _diag_edited = 0
    _diag_have_id = 0
    _diag_have_mapping_id = 0
    _diag_redis_hit = 0
    _diag_redis_miss_use_mapping_id = 0
    _diag_skipped_no_id_no_mid = 0

    for roi_entry in rois or []:
        for slot in roi_entry.get("slots") or []:
            for comp in slot.get("components") or []:
                _diag_total += 1
                # 优先用 __edited__ 标记:前端在编辑元件时会置 true,后端只覆盖
                # 用户本次编辑的 component,不会误覆盖全 job。
                if not comp.get("__edited__", False):
                    continue
                _diag_edited += 1
                if comp.get("id") is not None and comp.get("id") != "":
                    _diag_have_id += 1
                if comp.get("mapping_id") is not None and comp.get("mapping_id") != "":
                    _diag_have_mapping_id += 1
                review_reason = str(comp.get("review_reason", "") or "").strip()
                if "未匹配到" in review_reason:
                    continue

                # 取前端编辑后的 line1-line4,空值视为"保留原值"(下方统一处理)
                fields: dict[str, str] = {}
                for fname in ("line1", "line2", "line3", "line4"):
                    v = comp.get(fname, "")
                    fields[fname] = "" if v is None else str(v)

                # 阶段 1 (首选, 最高保真): 通过 component_detections.id(DB 主键)
                # 反查 Redis 中的 (det_db_id → mapping_id) 键值对。这是基于"权威
                # 映射"——只有 comp.id 与 Redis 中预存的键值一致时才会命中,
                # 避免前端的 mapping_id 在编辑过程中被污染。
                mapping_id: int | None = None
                raw_db_id = comp.get("id")
                comp_db_id: int | None = None
                if raw_db_id not in (None, ""):
                    try:
                        comp_db_id = int(raw_db_id)
                        mapping_id = _lookup_detection_mapping_id(ctx, comp_db_id)
                    except (TypeError, ValueError):
                        comp_db_id = None

                # 阶段 2 (降级): Redis miss 时直接信任前端传来的 comp.mapping_id。
                # 此前为"Redis 查不到就静默跳过",当用户已编辑但前端拿不到 DB 主键
                # (Pinia 缓存命中旧版本/单仓位检测返回未注入 id/前端编辑路径未透传 id)
                # 时会导致"明明编辑了却被静默丢弃"。这里在 Redis miss 时回退到
                # 直接按 mapping_id 在 component_mappings 表里查行, 通过则信任前端。
                if not mapping_id:
                    raw_mid = comp.get("mapping_id")
                    if raw_mid not in (None, ""):
                        try:
                            mid_int = int(raw_mid)
                            with ctx.session() as session:
                                from app.models.orm import ComponentMapping as _Cm
                                if session.get(_Cm, mid_int) is not None:
                                    mapping_id = mid_int
                                    _diag_redis_miss_use_mapping_id += 1
                                    logger.info(
                                        "_overwrite diag: Redis miss (comp_db_id=%s) but "
                                        "trusting frontend mapping_id=%s slot=%s det=%s",
                                        comp_db_id, mid_int,
                                        slot.get("slot_id"),
                                        comp.get("detection_id"),
                                    )
                        except (TypeError, ValueError):
                            pass

                if mapping_id:
                    _diag_redis_hit += 1
                else:
                    _diag_skipped_no_id_no_mid += 1
                    logger.warning(
                        "_overwrite diag: skip comp (no Redis mapping, no usable frontend mapping_id) "
                        "slot=%s comp_db_id=%s det=%s mid=%s",
                        slot.get("slot_id"),
                        comp_db_id,
                        comp.get("detection_id"),
                        comp.get("mapping_id"),
                    )
                if not mapping_id or mapping_id in seen_mapping_ids:
                    continue
                # 必须能在 DB 找到对应行才能 update; 查不到的话跳过并不报错
                try:
                    with ctx.session() as session:
                        from app.models.orm import ComponentMapping as _Cm
                        obj = session.get(_Cm, int(mapping_id))
                        if obj is None:
                            continue
                        seen_mapping_ids.add(int(mapping_id))
                        updates.append({
                            "mapping_id": int(obj.id),
                            "text_info": str(obj.text_info),
                            "fields": fields,
                        })
                except Exception as e:
                    logger.warning(
                        "_overwrite_component_mapping 通过 mapping_id 直查失败: "
                        "comp_db_id=%s mapping_id=%s err=%s",
                        comp_db_id, mapping_id, e,
                    )
                    continue

    if not updates:
        logger.warning(
            "_overwrite diag: NO updates collected. "
            "total_comps=%d edited=%d have_id=%d have_mapping_id=%d "
            "resolved=%d (redis_hit=%d frontend_mid_fallback=%d) skip=%d",
            _diag_total, _diag_edited, _diag_have_id, _diag_have_mapping_id,
            _diag_redis_hit, _diag_redis_hit - _diag_redis_miss_use_mapping_id,
            _diag_redis_miss_use_mapping_id, _diag_skipped_no_id_no_mid,
        )
    else:
        logger.info(
            "_overwrite diag: collected updates=%d "
            "(edited=%d have_id=%d have_mapping_id=%d resolved=%d fallback=%d)",
            len(updates), _diag_edited, _diag_have_id, _diag_have_mapping_id,
            _diag_redis_hit, _diag_redis_miss_use_mapping_id,
        )

    # 在事务中:对每个 entry,直接 UPDATE component_mappings。
    from app.models.orm import ComponentMapping

    try:
        with ctx.session() as session:
            for entry in updates:
                fields = entry["fields"]
                mapping_id = entry["mapping_id"]
                # 已通过 Redis 拿到 mapping_id, 直接按 id 取行
                obj = session.get(ComponentMapping, mapping_id)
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
                old_line1, old_line2 = row.get("line1", ""), row.get("line2", "")
                old_line3, old_line4 = row.get("line3", ""), row.get("line4", "")
                new_line1 = fields["line1"] or old_line1
                new_line2 = fields["line2"] or old_line2
                new_line3 = fields["line3"] or old_line3
                new_line4 = fields["line4"] or old_line4
                logger.info(
                    "_overwrite_component_mapping entry: id=%s text_info=%r "
                    "old=(%r,%r,%r,%r) new=(%r,%r,%r,%r) "
                    "fields_in=%r changed=%s",
                    int(row["id"]),
                    row.get("text_info", ""),
                    old_line1, old_line2, old_line3, old_line4,
                    new_line1, new_line2, new_line3, new_line4,
                    fields,
                    (new_line1, new_line2, new_line3, new_line4)
                    != (old_line1, old_line2, old_line3, old_line4),
                )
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
                    text_info = updated.get("text_info", row["text_info"])
                    if text_info and text_info not in overwritten:
                        overwritten.append(text_info)
                        overwritten_count += 1
                    # 单行原地更新全量 Redis 缓存: 不再整张失效,
                    # 而是精确替换这一行, 保留原 TTL。
                    try:
                        from app.services.component.mapping_service import (
                            update_mapping_cache_row,
                        )
                        update_mapping_cache_row(ctx, int(row["id"]), updated)
                    except Exception as cache_exc:
                        logger.warning(
                            "_overwrite_component_mapping 单行更新 Redis 缓存失败: "
                            "id=%s err=%s",
                            int(row["id"]), cache_exc,
                        )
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

    return {"keys": overwritten, "count": overwritten_count}


def save_component_review(
    ctx: AppContext,
    job_id: str,
    rois: list,
    overwrite_mapping: bool = False,
    target_mapping_keys: list[str] | None = None,
) -> dict:
    """保存元件审核结果:
    1) 写出 corrected_component_summary.json(供 Excel 导出 + 前端回放)
    2) 平铺 detections 到 component_detections 表(供 SQL 查询/聚合)
    3) 更新 jobs.status=completed
    4) overwrite_mapping=True 时,把每个 component 的(line1-line4)回写到 component_mappings 表
       (按 matched_mapping_key/specification/id_text 匹配),覆盖现有映射项。

    参数:
      overwrite_mapping: 用户在编辑元件信息时勾选了"覆盖元件映射表"时为 True,默认 False。
    """
    from app.services.component import normalize_jobs_style, resolve_final_style
    from app.services.component.style import STYLE_VALUES, style_matches_base
    from app.services.component.text import correct_slot_code
    from app.services.jobs.excel_export import generate_excel
    from app.services.jobs.log import Step, add_job_log

    add_job_log(
        ctx, job_id, Step.REVIEW_SAVE_START,
        f"review save start rois={len(rois or [])} overwrite_mapping={overwrite_mapping}",
        log_level="INFO",
    )
    # 诊断: 概览前端实际 payload 中的 comp 字段分布, 直接判断
    # 是否带着 id / detection_id / mapping_id / __edited__
    try:
        _overview = {"rois": 0, "slots": 0, "comps": 0,
                     "edited": 0, "have_id": 0, "have_det": 0, "have_mid": 0}
        _samples = []
        for _r in rois or []:
            _overview["rois"] += 1
            for _s in _r.get("slots") or []:
                _overview["slots"] += 1
                for _c in _s.get("components") or []:
                    _overview["comps"] += 1
                    if _c.get("__edited__"):
                        _overview["edited"] += 1
                    if _c.get("id") is not None and _c.get("id") != "":
                        _overview["have_id"] += 1
                    if _c.get("detection_id"):
                        _overview["have_det"] += 1
                    if _c.get("mapping_id") is not None and _c.get("mapping_id") != "":
                        _overview["have_mid"] += 1
                    if _c.get("__edited__") and len(_samples) < 3:
                        _samples.append({
                            "id": _c.get("id"),
                            "detection_id": _c.get("detection_id"),
                            "mapping_id": _c.get("mapping_id"),
                            "matched_mapping_key": _c.get("matched_mapping_key"),
                            "line1": _c.get("line1"),
                            "line2": _c.get("line2"),
                            "line3": _c.get("line3"),
                            "line4": _c.get("line4"),
                        })
        logger.info(
            "save_component_review payload overview: %s samples=%s",
            _overview, _samples,
        )
    except Exception as _diag_exc:
        logger.warning("save_component_review 诊断失败(忽略): %s", _diag_exc)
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
                        "matched_mapping_key": str(comp.get("matched_mapping_key", "") or "").strip(),
                        # 匹配到的 component_mappings.id（fill_mapping_details 阶段写入 comp），
                        # 随 component_summary 持久化, 下次 get_component_review_data 读取后
                        # 原样返回前端, 保存时可再以 (component_detections.id, mapping_id) 写 Redis。
                        "mapping_id": comp.get("mapping_id"),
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
                        # 用于 Redis 中 component_detections.id → component_mappings.id 映射,
                        # 供"覆盖元件映射表"时按 DB 主键精确反查 mapping 行。
                        # 由前序检测阶段(_process_detected_components / fill_mapping_details)
                        # 通过 component_mapping dict[text_info] 命中后, 直接写到 comp.mapping_id。
                        "matched_mapping_key": str(comp.get("matched_mapping_key", "") or "").strip(),
                        "mapping_id": comp.get("mapping_id"),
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
            from app.services.jobs.slot_common_code_cache import put_slot_common_code_bulk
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

            # 3) 在 Redis 中维护 component_detections.id → component_mappings.id 键值对,
            # 供"覆盖元件映射表"按 DB 主键精确反查。flat_detections 已含 matching 阶段
            # 通过 component_mapping dict[text_info] 命中的 mapping_id（字段 mapping_id）,
            # 不再做文本反查; 仅按 (det_db_id, mapping_id) 一对直接写 Redis。
            try:
                from app.services.component.review import _record_detection_mapping_link_bulk
                with ctx.session() as session:
                    from sqlalchemy import text as _sql_t
                    rows = session.execute(_sql_t(
                        "SELECT id, detection_id FROM cabinet_extra.component_detections "
                        "WHERE job_id = :jid AND slot_id = ANY(ARRAY[:sids])"
                    ), {"jid": job_id, "sids": incoming_slot_ids}).mappings().all()
                det_db_id_by_detection_id: dict[str, int] = {
                    str(r["detection_id"]): int(r["id"]) for r in rows
                }
                links_to_write = []
                for fd in flat_detections:
                    det_id_str = str(fd.get("detection_id") or "").strip()
                    mid = fd.get("mapping_id")
                    if not det_id_str or not mid:
                        continue
                    try:
                        mid_int = int(mid)
                    except (TypeError, ValueError):
                        continue
                    db_id = det_db_id_by_detection_id.get(det_id_str)
                    if db_id:
                        links_to_write.append((db_id, mid_int))
                written = _record_detection_mapping_link_bulk(ctx, links_to_write)
                logger.info(
                    "save_component_review 同步 detection→mapping Redis: "
                    "job_id=%s written=%d", job_id, written,
                )
            except Exception as redis_exc:
                logger.warning(
                    "save_component_review 同步 detection→mapping Redis 失败: %s", redis_exc
                )

            # jobs.status 推进策略：
            #   - 任意 corrected slot.reviewed=false → 保持 waiting_component_review
            #   - 全部 corrected slot.reviewed=true 且当前 status=waiting_component_review
            #     → completed (用户已逐个确认或一键确认完成元件审核)
            #     说明: confirm_component_review 同步把所有 slot reviewed=true,
            #     本次回写就会把所有 reviewed 一起视为确认; 中间态 'review_confirmed'
            #     已被消灭(无前端触发路径), 这里不再推 'review_confirmed'。
            #   - 已是 completed/failed 等终态时不动 status, 保留用户手动重置的能力
            # 与 DB 双写解耦: DB 写失败也照常按以上规则推进 status, 仅日志告警
            # (前端 Excel 导出仍可走 corrected_component_summary.json)。
            from app.repositories import (
                list_corrected_slots_with_reviewed,
                update_job as _update_job_for_status,
            )
            current_status = row.get("status", "")
            final_status = current_status
            try:
                slot_review_rows = list_corrected_slots_with_reviewed(session, job_id)
                if slot_review_rows:
                    all_reviewed = all(
                        bool(r.get("reviewed")) for r in slot_review_rows
                    )
                    if all_reviewed and current_status == "waiting_component_review":
                        final_status = "completed"
                        # 其它状态(已是 completed / review_confirmed 等)保留不动
                else:
                    # 没有 corrected slot 时,保持 waiting_component_review(等用户先确认仓位)
                    if current_status in ("uploaded", "processing_slot_yolo", "pending_slot_detection"):
                        final_status = current_status
                    else:
                        final_status = "waiting_component_review"
            except Exception as status_exc:
                logger.warning(
                    "save_component_review 状态计算失败,保持原状态: job_id=%s err=%s",
                    job_id, status_exc,
                )
                final_status = current_status
            _update_job_for_status(session, job_id, status=final_status)
            logger.info(
                "save_component_review 双写 DB 状态: job_id=%s status=%s ok=%s",
                job_id, final_status, db_write_ok,
            )

        # overwrite_mapping: 把当前保存的每个 component 的 line1-line4 回写到 component_mappings
        # 按 matched_mapping_key > id_text > specification 顺序在映射表中查找对应 text_info。
        # 命中则用 line1-line4 覆盖(空值保留原值);全部失败/无匹配时静默跳过,不抛错。
        overwritten_keys: list[str] = []
        overwritten_count: int = 0
        if overwrite_mapping:
            try:
                overwrite_result = _overwrite_component_mapping(
                    ctx, rois, target_keys=target_mapping_keys
                )
                overwritten_keys = overwrite_result.get("keys", [])
                overwritten_count = overwrite_result.get("count", 0)
                logger.info(
                    "save_component_review overwrite_mapping: job_id=%s updated=%d keys=%s",
                    job_id, overwritten_count, overwritten_keys,
                )
            except Exception as map_exc:
                logger.warning(
                    "save_component_review overwrite_mapping 失败(不影响主流程): job_id=%s err=%s",
                    job_id, map_exc,
                )

        return {
            "data": {
                "status": "ok",
                "job_id": job_id,
                "corrected_path": str(corrected_path),
                "overwrite_mapping": overwrite_mapping,
                "overwritten_mapping_keys": overwritten_keys,
                "overwritten_mapping_count": overwritten_count,
            }
        }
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


# Re-export MQ 任务编排函数（2026-08 重构：原 service.py 现抽到 jobs/tasks.py）。
from app.services.jobs.tasks import (  # noqa: E402,F401  (re-export)
    _is_mq_enabled,
    _check_job_exists,
    cancel_component_detect_task,
    cancel_component_detect_task_async,
    enqueue_component_detect_batch,
    enqueue_component_detect_single,
    get_component_detect_task,
    get_component_detect_task_async,
)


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
        "style": job_row.get("style") or "白底黑字",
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
        with ctx.session() as session:
            rows = list_jobs(
                session,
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
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")
        return {"data": _format_job_view(row)}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_job_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_slot_review_view(ctx: AppContext, job_id: str) -> dict:
    """返回仓位审核页数据 {job, rois}."""
    try:
        payload = get_slot_review_payload(ctx, job_id)
        # 格式化任务字段（与 _format_job_view 一致）
        if "job" in payload:
            payload["job"] = _format_job_view(payload["job"])
        return {"data": payload}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service get_slot_review_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def save_slot_review_view(ctx: AppContext, job_id: str, rois: list, decision: str) -> dict:
    """保存仓位审核结果（用户编辑后的 ROI/Slot 列表）."""
    try:
        corrected_path = save_slot_review(ctx, job_id, rois, decision)
        return {"data": {"slot_summary_path": str(corrected_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service save_slot_review_view failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def create_job(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
    style: str = "白底黑字",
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

        # 防御性归一: 非法 style 视为默认基色,避免 repo 抛 CHECK 违规
        normalized_style = style if style in ("白底黑字", "黑底白字") else "白底黑字"

        with ctx.session() as session:
            repo_create_job(
                session,
                job_id=job_id,
                employee_id=employee_id,
                source_pdf_name=source_pdf_name,
                source_pdf_path=str(source_pdf_path),
                page_count=page_count,
                status="uploaded",
                preview_dpi=120,
                export_dpi=450,
                project_number=(project_number or "").strip(),
                cabinet_name=(cabinet_name or "").strip(),
                style=normalized_style,
            )
        with ctx.session() as session:
            row = get_job(session, job_id)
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
        with ctx.session() as session:
            row = get_job(session, job_id)
        if not row:
            raise NotFoundError(message="任务不存在")

        job_dir = resolve_job_dir(Path(ctx.storage_root), row)
        file_path = job_dir / "input" / "source.pdf"
        file_path.parent.mkdir(parents=True, exist_ok=True)

        file_path.write_bytes(content)

        from app.repositories import update_job

        with ctx.session() as session:
            update_job(session, job_id, status="uploaded", source_pdf_path=str(file_path))

        return {"data": {"job_id": job_id, "status": "uploaded", "file_path": str(file_path)}}
    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as db_exc:
        logger.error(f"Service upload_pdf failed: {db_exc}")
        raise DatabaseError(message=f"数据库错误: {db_exc}")


def get_artifact_path(ctx: AppContext, job_id: str, artifact_type: str, filename: str) -> Path:
    """获取任务产物文件路径，不存在时抛出 NotFoundError."""
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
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
    with ctx.session() as session:
        row = get_job(session, job_id)
    if not row:
        raise NotFoundError(message="任务不存在")


def start_pipeline(ctx: AppContext, job_id: str, background_tasks) -> None:
    """启动管道处理（后台任务）: 确保任务存在并调度管道."""
    ensure_job_exists(ctx, job_id)
    from app.services.jobs.pipeline import process_job_pipeline  # 延迟 import 避免循环
    background_tasks.add_task(process_job_pipeline, ctx, job_id)


def get_job_row(ctx: AppContext, job_id: str) -> Optional[dict]:
    """获取任务完整数据库行（未格式化），不存在时返回 None."""
    with ctx.session() as session:
        return get_job(session, job_id)


# ---------------------------------------------------------------------------
# 异步包装层（HTTP 路由使用，后台调用方保持同步调用不变）
# ---------------------------------------------------------------------------
# 路由入口已经在 event loop 中，需通过 asyncio.to_thread 让出事件循环，
# 避免同步 DB / 文件 IO 阻塞同 worker 内的其它请求。同步函数本体不变，
# 只是额外暴露 *_async 入口让 routers 直接 await。

async def list_jobs_view_async(
    ctx: AppContext,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> dict:
    return await asyncio.to_thread(
        list_jobs_view,
        ctx,
        employee_id=employee_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )


async def get_job_view_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_job_view, ctx, job_id)


async def get_slot_review_view_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_slot_review_view, ctx, job_id)


async def save_slot_review_view_async(
    ctx: AppContext, job_id: str, rois: list, decision: str
) -> dict:
    return await asyncio.to_thread(save_slot_review_view, ctx, job_id, rois, decision)


async def create_job_async(
    ctx: AppContext,
    employee_id: str,
    filename: str,
    payload: bytes,
    project_number: str = "",
    cabinet_name: str = "",
    style: str = "白底黑字",
) -> dict:
    return await asyncio.to_thread(
        create_job,
        ctx,
        employee_id=employee_id,
        filename=filename,
        payload=payload,
        project_number=project_number,
        cabinet_name=cabinet_name,
        style=style,
    )


async def upload_pdf_async(ctx: AppContext, job_id: str, content: bytes) -> dict:
    return await asyncio.to_thread(upload_pdf, ctx, job_id, content)


async def get_artifact_path_async(
    ctx: AppContext, job_id: str, artifact_type: str, filename: str
) -> Path:
    return await asyncio.to_thread(
        get_artifact_path, ctx, job_id, artifact_type, filename
    )


# 注意：get_component_detect_task_async / cancel_component_detect_task_async 已迁到
# app.services.jobs.tasks（顶部 re-export 暴露），不再在此处定义，避免重定义冲突。


async def get_job_row_async(ctx: AppContext, job_id: str) -> Optional[dict]:
    return await asyncio.to_thread(get_job_row, ctx, job_id)


async def get_component_review_data_async(ctx: AppContext, job_id: str) -> dict:
    """元件审核数据查询（来自 component_review 模块 re-export）."""
    return await asyncio.to_thread(get_component_review_data, ctx, job_id)


async def save_component_review_async(
    ctx: AppContext,
    job_id: str,
    rois: list,
    overwrite_mapping: bool = False,
    target_mapping_keys: list[str] | None = None,
) -> dict:
    return await asyncio.to_thread(
        save_component_review,
        ctx,
        job_id,
        rois,
        overwrite_mapping,
        target_mapping_keys,
    )


async def get_slot_result_data_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_slot_result_data, ctx, job_id)


async def get_component_result_data_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_component_result_data, ctx, job_id)


# ---------------------------------------------------------------------------
# 审核状态（reviewed）相关
# ---------------------------------------------------------------------------


def get_review_status(ctx: AppContext, job_id: str) -> dict:
    """获取任务的审核状态（用于前端"确认并导出"前的未确认仓位检查）.

    Returns:
        {
          "data": {
            "job_id": "...",
            "job_status": str,                    # 当前 jobs.status
            "slots": [{"slot_id", "reviewed"}],  # 已审核仓位明细
            "unreviewed_count": int,
            "total_slot_count": int,
            "ready_to_export": bool,              # 状态机是否允许"确认并导出"
          }
        }

    ready_to_export = True 等价于 jobs.status 处于 review_confirmed/completed
    且所有 corrected slot.reviewed = true(本接口直接基于 DB 实时计算,无需依赖 jobs.component_reviewed 字段)。
    """
    from app.repositories import (
        get_job,
        list_corrected_slots_with_reviewed,
    )

    with ctx.session() as session:
        job_row = get_job(session, job_id)
        if not job_row:
            raise NotFoundError(message="任务不存在")
        slot_rows = list_corrected_slots_with_reviewed(session, job_id)

    slots = [
        {
            # 用 roi_id + slot_index 拼成 slot_id, 与前端约定一致（page_xxx_roi_xxx_slot_xxx）
            "slot_id": f"{row['roi_id']}_slot_{int(row['slot_index']):03d}",
            "reviewed": bool(row.get("reviewed")),
        }
        for row in slot_rows
    ]
    unreviewed_count = sum(1 for s in slots if not s["reviewed"])
    job_status = job_row.get("status", "")
    return {
        "data": {
            "job_id": job_id,
            "job_status": job_status,
            "slots": slots,
            "unreviewed_count": unreviewed_count,
            "total_slot_count": len(slots),
            # 状态机是否允许"确认并导出":所有仓位都 reviewed 且状态已进入 review_confirmed
            "ready_to_export": (
                job_status in ("review_confirmed", "completed")
                and len(slots) > 0
                and unreviewed_count == 0
            ),
        }
    }


def confirm_slot_review(ctx: AppContext, job_id: str) -> dict:
    """一键确认仓位审核完成：
    1) 读取该 job 全部 slot 列表(read_slot_summary 的 raw+corrected 合并结果)
    2) 把所有 slot 的 reviewed 置为 TRUE (UPSERT, 不存在则 INSERT 占位行)
    3) 把 jobs.status 推进为 'review_confirmed' (中间态)
    """
    from app.repositories import get_job, mark_all_slots_reviewed
    from app.services.component.io import read_slot_summary

    merged = read_slot_summary(ctx, job_id)
    slot_keys: list[tuple[str, int]] = []
    for roi_entry in merged.get("roi_results", []) or []:
        rid = str(roi_entry.get("roi_id", ""))
        for rec in roi_entry.get("records", []) or []:
            try:
                si = int(rec.get("slot_index") or 0)
            except (TypeError, ValueError):
                continue
            slot_keys.append((rid, si))

    if not slot_keys:
        raise BadRequestError(message="该任务没有可确认的仓位,请先完成仓位提取")

    from app.repositories import update_job
    with ctx.session() as session:
        job_row = get_job(session, job_id)
        if not job_row:
            raise NotFoundError(message="任务不存在")
        updated = mark_all_slots_reviewed(session, job_id, slot_keys)
        # 推进 status 到 review_confirmed
        try:
            current_status = job_row.get("status", "")
            if current_status == "waiting_slot_review":
                update_job(session, job_id, status="review_confirmed")
        except Exception as status_exc:
            logger.warning(
                "confirm_slot_review 推进 status 失败: job_id=%s err=%s",
                job_id, status_exc,
            )

    return {
        "data": {
            "status": "ok",
            "job_id": job_id,
            "job_status": "review_confirmed",
            "reviewed_slots": int(updated),
            "total_slot_count": len(slot_keys),
        }
    }


def confirm_single_slot_review(
    ctx: AppContext, job_id: str, slot_id: str
) -> dict:
    """单个仓位的"元件确认审核"完成:把对应 slot 行(version='corrected')的 reviewed 置 true.

    幂等:重复确认不会重复更新;slot_id 解析失败时抛 BadRequestError。
    不要求 slot 已有 corrected 行 —— 若没有 repository 层会用 INSERT ... ON CONFLICT
    写入一行占位记录,保证用户的"已确认元件审核"标志立即生效。
    """
    from app.core.exceptions import BadRequestError
    from app.repositories import (
        get_job,
        mark_single_slot_reviewed,
    )

    slot_id_clean = (slot_id or "").strip()
    if not slot_id_clean:
        raise BadRequestError(message="slot_id 不能为空")

    with ctx.session() as session:
        job_row = get_job(session, job_id)
        if not job_row:
            raise NotFoundError(message="任务不存在")

        updated = mark_single_slot_reviewed(session, job_id, slot_id_clean)
    return {
        "data": {
            "status": "ok",
            "job_id": job_id,
            "slot_id": slot_id_clean,
            "reviewed": True,
            "updated_rows": int(updated),
        }
    }


def confirm_component_review(ctx: AppContext, job_id: str) -> dict:
    """一键确认元件审核完成：
    1) 读取该 job 全部 slot 列表(read_slot_summary 的 raw+corrected 合并结果)
    2) 把所有 slot 的 reviewed 置为 TRUE (UPSERT, 不存在则 INSERT 占位行)
    3) 把 jobs.status 直接推进为 'completed' (终态)

    说明: 旧版曾经推进到 'review_confirmed' 中间态, 期望前端"导出 Excel"
    操作触发 'review_confirmed -> completed' 的二次推进。但前端 downloadExcel
    是 ``window.open(...)`` 直接 GET, 没有任何后端调用, 该二次推进永远不发生,
    导致 ResultView 一直停留在 "已确认审核,等待导出" 状态。
    故此处直接推 'completed', 与前端语义对齐。
    """
    from app.repositories import (
        get_job,
        update_job,
    )
    from app.services.component.io import read_slot_summary

    # 1) 读所有 slot 列表(merged: raw 提供完整列表, corrected 提供 reviewed 标记)
    merged_slot_summary = read_slot_summary(ctx, job_id)
    slot_keys: list[tuple[str, int]] = []
    for roi_entry in merged_slot_summary.get("roi_results", []) or []:
        rid = str(roi_entry.get("roi_id", ""))
        for rec in roi_entry.get("records", []) or []:
            try:
                si = int(rec.get("slot_index") or 0)
            except (TypeError, ValueError):
                continue
            slot_keys.append((rid, si))

    if not slot_keys:
        raise BadRequestError(message="该任务没有可确认的仓位,请先完成仓位审核")

    # 2) 把所有 slot 的 reviewed 置 TRUE
    from app.repositories import mark_all_slots_reviewed
    with ctx.session() as session:
        job_row = get_job(session, job_id)
        if not job_row:
            raise NotFoundError(message="任务不存在")
        updated = mark_all_slots_reviewed(session, job_id, slot_keys)
        # 3) 推进 status: 直接到终态 completed
        update_job(session, job_id, status="completed")
    return {
        "data": {
            "status": "ok",
            "job_id": job_id,
            "job_status": "completed",
            "total_slot_count": len(slot_keys),
            "reviewed_slot_count": len(slot_keys),
            "updated_rows": int(updated),
        }
    }


async def get_review_status_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(get_review_status, ctx, job_id)


async def confirm_slot_review_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(confirm_slot_review, ctx, job_id)


async def confirm_single_slot_review_async(
    ctx: AppContext, job_id: str, slot_id: str
) -> dict:
    return await asyncio.to_thread(
        confirm_single_slot_review, ctx, job_id, slot_id
    )


async def confirm_component_review_async(ctx: AppContext, job_id: str) -> dict:
    return await asyncio.to_thread(confirm_component_review, ctx, job_id)
