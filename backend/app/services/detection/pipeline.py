"""检测流水线入口 + 历史结果读取.

承载:
- ``run_real_component_pipeline``：全任务元件识别流水线（豆包视觉 API 批量识别 + 映射填充）。
- ``get_slot_result_data`` / ``get_component_result_data``：历史仓位/元件结果读取（供路由层）。

依赖：component_match._get_component_api_service / correct_slot_code / simplify_specification /
     resolve_job_dir_by_id / read_slot_summary / read_component_summary；
     component_review._process_detected_components / resolve_final_style / normalize_jobs_style；
     job_log.Step / add_job_log；slot_common_code_cache.put_slot_common_code；
     component_detection_repository（bulk_upsert / delete_by_slot）。
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from app.core.context import AppContext, contract_job_meta
from app.core.exceptions import BadRequestError, DatabaseError, NotFoundError
from app.core.logger import get_logger
from app.models.database import PIPELINE_SCHEMA_VERSION
from app.repositories import get_job
from app.utils import build_detection_id, write_json

# 公共契约：来自 component_match 的"读取 job 产物"与"映射匹配"工具函数。
# 2026-08 重构后 component_match.py 变为 shim，符号仍可 import；新代码请直接
# import app.services.component.{text,io} 或 app.services.component_mapping_service。
from app.services.component import read_component_summary
from app.services.component.api_factory import _get_component_api_service
from app.services.component.io import read_slot_summary
from app.services.component.text import correct_slot_code, simplify_specification
from app.services.component.review import (
    _process_detected_components,
    normalize_jobs_style,
    resolve_final_style,
)
from app.services.jobs.log import Step, add_job_log

logger = get_logger(__name__)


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


def run_real_component_pipeline(ctx: AppContext, job_row: Any, manifest_path: Path, slot_summary: dict) -> dict[str, Any]:
    """Run component detection pipeline using Doubao Seed 1.6 Vision (default) or MiniMax M3."""
    roi_results = []
    runtime_notes = []
    component_backend_error = None

    component_summary_path = ctx.artifact_dir(job_row, "component_yolo") / ctx.config["pipeline"]["component_summary_filename"]

    api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
    logger.info(f"[{api_provider.upper()}] Starting component detection pipeline for job: {job_row['job_id']}")

    component_mapping = {}
    try:
        from app.services.component.mapping_service import load_component_mapping
        component_mapping = load_component_mapping(ctx)
        logger.info(f"Mapping Loaded {len(component_mapping)} component mapping entries")
        runtime_notes.append(f"Loaded {len(component_mapping)} component mapping entries")
        if component_mapping:
            first_entry = list(component_mapping.keys())[0]
            logger.info(f"Mapping First mapping entry: {first_entry}")
    except Exception as exc:
        logger.error(f"Mapping Failed to load component mapping: {exc}")
        runtime_notes.append(f"Failed to load component mapping: {exc}")

    # 读取 jobs.style 基色,供下游落库时翻译最终 style（jobs.style 已经由 create_job 写入,
    # job_row 是上游传来的行字典,直接 .get 即可,无需再开 DB session）
    pipeline_jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))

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

    provider_name = "Doubao"

    results = {}

    if api_provider == "doubao":
        total = len(slot_tasks)
        # 单次 API 调用最多识别的图片数，默认4（图片不够时按实际数量）
        max_images_per_request = int(ctx.config.get("pipeline", {}).get("component_batch_size", 4))
        # 并行调用 API 的线程数
        parallel_workers = 4

        # 将仓位按每 max_images_per_request 个一组切分，每组对应一次多图 API 调用
        groups = [
            slot_tasks[i:i + max_images_per_request]
            for i in range(0, total, max_images_per_request)
        ]

        logger.info(
            f"Doubao 开始批量检测: 共 {total} 个仓位，"
            f"单次调用最多 {max_images_per_request} 张图，共 {len(groups)} 组，并行线程数 {parallel_workers}"
        )

        def process_group(group_tasks: list) -> dict:
            """处理一组仓位：单次 API 调用识别该组所有图片."""
            image_paths = [task["crop_abs_path"] for task in group_tasks]
            slot_ids = [task["slot_id"] for task in group_tasks]
            try:
                return api_service.extract_components_multi_slot(
                    image_paths,
                    slot_ids,
                    component_mapping=component_mapping,
                    max_images_per_request=max_images_per_request,
                    jobs_style=pipeline_jobs_style,
                )
            except Exception as exc:
                logger.error(f"Doubao 多图组检测异常: {exc}")
                return {sid: {"slot_id": sid, "error": str(exc), "components": []} for sid in slot_ids}

        # 使用线程池并行处理各组（并行数=parallel_workers）
        with ThreadPoolExecutor(max_workers=parallel_workers) as executor:
            future_to_group = {
                executor.submit(process_group, group): group for group in groups
            }
            for future in as_completed(future_to_group):
                try:
                    group_results = future.result()
                    # 填充映射详情（line1-line4）
                    filled = api_service.fill_mapping_details(group_results, component_mapping)
                    results.update(filled)
                except Exception as exc:
                    logger.error(f"Doubao 并行组处理异常: {exc}")
                    for task in future_to_group[future]:
                        slot_id = task["slot_id"]
                        results.setdefault(
                            slot_id, {"slot_id": slot_id, "error": str(exc), "components": []}
                        )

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

            # 读取 slot 级注解（'有'/'无'三角+R 标志）。无值时强制默认'无'，确保下游每条 review_reason 都有颜色标记
            slot_annotation = str(result.get("slot_annotation", "") or "").strip()
            if not slot_annotation:
                slot_annotation = '无'

            if "error" in result:
                logger.error(f"[{provider_name}] Error for {slot_id}: {result['error']}")
                runtime_notes.append(f"{provider_name} failed for {slot_id}: {result['error']}")
            else:
                # 重试循环：仓号不符合 '#数字+字母' 格式时重新检测（仅 doubao，最大 3 次）
                MAX_SLOT_RETRY = 3 if provider_name == "doubao" else 0
                for retry_attempt in range(MAX_SLOT_RETRY + 1):
                    if retry_attempt > 0:
                        if provider_name == "doubao":
                            logger.info(f"[{provider_name}] 仓号无效，重试 {slot_id} (第 {retry_attempt}/{MAX_SLOT_RETRY} 次)")
                            single_result = api_service.extract_components_from_image(
                                crop_abs_path, component_mapping=component_mapping, use_keys_only=True,
                                extra_hint="请注意：该仓位右下角的'#+数字+字母'（如#3B、#12A）为该仓位的仓号，必须正确识别并填写到每个元件的 top_left_corner。",
                            )
                            single_wrapped = {slot_id: {"slot_id": slot_id, **single_result}}
                            filled_single = api_service.fill_mapping_details(single_wrapped, component_mapping)
                            result = filled_single.get(slot_id, single_result)
                        else:
                            break

                    components = result.get("components", [])
                    if retry_attempt == 0:
                        logger.info(f"[{provider_name}] Success for {slot_id}: detected {len(components)} components")

                    slot_detections = []
                    slot_code_invalid = False

                    for idx, comp in enumerate(components):
                        id_text = comp.get("id_text", "").strip()
                        line_name = comp.get("line_name", "").strip()
                        specification = comp.get("specification", "").strip()
                        line1 = comp.get("line1", "").strip()
                        line2 = comp.get("line2", "").strip()
                        line3 = comp.get("line3", "").strip()
                        line4 = comp.get("line4", "").strip()
                        top_left_corner = comp.get("top_left_corner", "").strip()
                        # 线路名字段暂时不使用，强制清空
                        top_right_corner = ""
                        review_reason = comp.get("review_reason", "").strip()

                        # 仓号校正：修正数字与字母混淆（如 #3O->#30、#7I->#71、#1B->IB）
                        id_text = correct_slot_code(id_text)
                        top_left_corner = correct_slot_code(top_left_corner)

                        # 规格型号精简：用精简结果覆盖原 specification（用于后续匹配、line1 填充与输出）
                        simplified_spec = simplify_specification(specification)
                        if simplified_spec:
                            specification = simplified_spec

                        # 线路名字段暂时不使用，已在上方强制清空

                        # 回退逻辑（与单仓位 _process_detected_components 保持一致）：
                        # fill_mapping_details 已完成映射匹配与 line1-4 填充，此处仅做字段清理与回退
                        if specification and not line1:
                            line1 = specification

                        # top_left_corner 回退链 (pipeline 路径):
                        # 1) 不规范时回退为 id_text;
                        # 2) 仍不规范时, 用仓位公共仓号 slot_common_code 兜底, 并标记 _pipeline_is_fallback=True.
                        # 与 _process_detected_components / get_component_review_data 保持一致：
                        # 公共仓号同样经 correct_slot_code 归一化后再与 top_left_corner 对比，
                        # 避免因大小写或数字/字母混淆（如 #13g、#13O）导致过滤失效。
                        _pipeline_slot_common = correct_slot_code(
                            (result.get("slot_common_code", "") or "").strip()
                        )
                        # 档位 1: 回退为 id_text
                        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
                            top_left_corner = id_text
                        # 档位 2: 仍不规范时, 用公共仓号兜底, 标记 _pipeline_is_fallback
                        _pipeline_is_fallback = False
                        if (
                            (not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner))
                            and _pipeline_slot_common
                            and re.match(r'^#\d+[A-Za-z]$', _pipeline_slot_common)
                        ):
                            top_left_corner = _pipeline_slot_common
                            _pipeline_is_fallback = True

                        # 仓号回退后仍无效 → 标记该槽位需重试
                        if not top_left_corner or not re.match(r'^#\d+[A-Za-z]$', top_left_corner):
                            slot_code_invalid = True

                        # DPA/MPA/CVM/DPM 仪表元件过滤：
                        # 元件的 top_left_corner 等于该仓位公共仓号（slot_common_code）时跳过
                        # （只是回退为公共仓号，没有独立仓号）
                        # 判定 meter 类型时只用 id_text / matched_mapping_key（类型字段）,
                        # 二者都空时才回退到 LLM 描述字段(line3='多功能電路分析表' 等),
                        # 避免非 meter 元件被描述里的 'CVM' 等字样误判。
                        _type_id = (
                            ((comp.get("id_text", "") or id_text) + " " +
                             (comp.get("matched_mapping_key", "") or "")).strip().upper()
                        )
                        _is_meter = any(
                            re.search(r'(?<![A-Z0-9])' + re.escape(t) + r'(?![A-Z0-9])', _type_id)
                            for t in ("DPA", "MPA", "CVM", "DPM")
                        )
                        if not _is_meter and not _type_id:
                            _spec_blob = " ".join(
                                (comp.get(k, "") or "").strip().upper()
                                for k in ("specification", "line1", "line2", "line3", "line4")
                            )
                            if (
                                "电路分析" in _spec_blob
                                or "POWER ANALYZER" in _spec_blob
                                or "MULTI-FUNCTION POWER" in _spec_blob
                            ):
                                _is_meter = True
                        # 与 _process_detected_components / get_component_review_data 保持一致：
                        # 公共仓号同样经 correct_slot_code 归一化后再与 top_left_corner 对比，
                        # 避免因大小写或数字/字母混淆（如 #13g、#13O）导致过滤失效。
                        # 去掉 _pipeline_is_fallback 前置——只要 tlc 等于公共仓号就过滤，
                        # 与 MQ 共用的 _process_detected_components / detect_multiple_slots 行为对齐。
                        if (
                            _pipeline_slot_common
                            and top_left_corner == _pipeline_slot_common
                            and _is_meter
                        ):
                            logger.info(
                                f"pipeline 过滤仓号等于公共仓号的仪表元件: slot={slot_id} "
                                f"id_text={id_text} spec={specification} matched={comp.get('matched_mapping_key', '')} "
                                f"common={_pipeline_slot_common}"
                            )
                            continue

                        # 白底颜色标记：作为独立 'style' 字段，不再追加到 review_reason
                        # 最终 style 由 jobs.style 基色 + slot_annotation 是否含三角+R 翻译得到
                        final_pipeline_style = resolve_final_style(pipeline_jobs_style, slot_annotation)
                        # 反向剥离 review_reason 中残留的历史白底标签（兼容旧数据）
                        for legacy_tag in ('白底红字', '白底橘字', '白底黑字', '红底白字', '黑底白字'):
                            if review_reason.endswith(legacy_tag):
                                review_reason = review_reason[: -len(legacy_tag)].rstrip('；').rstrip()
                            elif legacy_tag in review_reason:
                                review_reason = review_reason.replace('；' + legacy_tag, '').replace(legacy_tag, '').strip()

                        if not specification and not id_text and not line1:
                            logger.info(f"Filter Skipping completely empty component")
                            continue

                        slot_detections.append({
                            "detection_id": build_detection_id(slot_id, idx, job_row["job_id"]),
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
                            "style": final_pipeline_style,
                            # 匹配到的 component_mappings.id（fill_mapping_details 阶段已写入 comp），
                            # 供后续写 (component_detections.id → component_mappings.id) Redis 键值对。
                            "mapping_id": comp.get("mapping_id"),
                            # 仓号是否经 slot_common_code 兜底（True 表示该元件没有独立仓号），
                            # 供下游 Excel 标注、DPA/MPA/CVM/DPM 仪表过滤等精准处理。
                            "is_fallback": _pipeline_is_fallback,
                        })

                    if not slot_code_invalid:
                        break

                if slot_code_invalid and provider_name == "doubao":
                    logger.warning(f"[{provider_name}] {slot_id} 重试 {MAX_SLOT_RETRY} 次后仓号仍无效，使用最终结果")

                component_detections = slot_detections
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
            "slot_annotation": slot_annotation,
            # 公共仓号（LLM 顶层 slot_common_code）必须写入 component_summary.json，
            # 否则前端审核读取时拿不到该值, DPA/MPA/CVM/DPM 过滤分支永远不触发。
            "slot_common_code": str(result.get("slot_common_code", "") or "").strip(),
        })
        # 同步写入 Redis 缓存, DB 路径下读取时可直接合并（DB 没存这个字段）。
        try:
            from app.services.jobs.slot_common_code_cache import put_slot_common_code
            _code = str(result.get("slot_common_code", "") or "").strip()
            if _code:
                put_slot_common_code(ctx, job_row["job_id"], slot_id, _code)
        except Exception as _exc:
            logger.warning("同步 slot_common_code 到 Redis 失败: %s", _exc)

        # component_detections.id → component_mappings.id 一级缓存写入:
        # 供审核"覆盖元件映射表"按 DB 主键精确锁定唯一 mapping 行。
        # 写入所需的 (det_db_id, mapping_id) 直接来自 detection_rows RETURNING 主键 + comp.mapping_id,
        # 整段不再做文本反查或额外的 SQL 查询。
        try:
            from app.repositories.component_detection_repository import (
                bulk_upsert,
                delete_by_slot,
                fetch_ids_by_detection_ids,
            )
            from app.services.component.review import _record_detection_mapping_link_bulk
            from app.utils import build_detection_id as _build_det_id_p

            detection_rows_p = []
            detection_id_strs_p: list[str] = []
            comp_mapping_id_per_detection_p: list[int | None] = []
            for idx, det in enumerate(slot_detections or []):
                if not isinstance(det, dict):
                    continue
                det_id = str(det.get("detection_id") or "").strip()
                if not det_id:
                    det_id = _build_det_id_p(slot_id, idx, job_row["job_id"])
                detection_rows_p.append({
                    "job_id": job_row["job_id"],
                    "slot_id": slot_id,
                    "detection_id": det_id,
                    "score": det.get("score", 0),
                    "id_text": det.get("id_text", ""),
                    "specification": det.get("specification", ""),
                    "line1": det.get("line1", ""),
                    "line2": det.get("line2", ""),
                    "line3": det.get("line3", ""),
                    "line4": det.get("line4", ""),
                    "top_left_corner": det.get("top_left_corner", ""),
                    "top_right_corner": det.get("top_right_corner", ""),
                    "review_reason": det.get("review_reason", ""),
                    "style": det.get("style", "白底黑字"),
                })
                detection_id_strs_p.append(det_id)
                mid = det.get("mapping_id")
                try:
                    comp_mapping_id_per_detection_p.append(
                        int(mid) if mid is not None else None
                    )
                except (TypeError, ValueError):
                    comp_mapping_id_per_detection_p.append(None)
            if detection_rows_p:
                with ctx.session() as session:
                    delete_by_slot(session, job_row["job_id"], slot_id, commit=False)
                    bulk_upsert(session, detection_rows_p)
                # 用新 session 取主键, 避免原事务 commit 关闭 cursor
                with ctx.session() as session:
                    detection_id_to_db_id = fetch_ids_by_detection_ids(
                        session, detection_id_strs_p
                    )
                links_to_write: list[tuple[int, int]] = []
                for det_id, mid in zip(detection_id_strs_p, comp_mapping_id_per_detection_p):
                    db_id = detection_id_to_db_id.get(det_id)
                    if db_id and mid:
                        links_to_write.append((int(db_id), int(mid)))
                if links_to_write:
                    _record_detection_mapping_link_bulk(ctx, links_to_write)
        except Exception as link_exc:
            logger.warning(
                "同步 detection→mapping Redis 失败: slot=%s err=%s",
                slot_id, link_exc,
            )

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