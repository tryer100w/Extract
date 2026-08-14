"""仓位检测与元件识别模块。

承载从 job_service / yolo_runners 中拆出的检测编排职责：
- 单个/批量仓位元件检测：detect_single_slot / detect_multiple_slots
- 全任务元件识别流水线：run_real_component_pipeline（Doubao 视觉 API 批量识别 + 映射填充）
- 仓位/元件检测历史结果：get_slot_result_data / get_component_result_data

依赖方向：本模块 → component_match / component_review / component_mapping_service / core（单向，不反向依赖 job_service / pipeline_service）。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from app.core.context import (
    AppContext,
    contract_job_meta,
)
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.models.database import PIPELINE_SCHEMA_VERSION
from app.utils import write_json, build_detection_id
from app.repositories import get_job
from app.services.component_match import (
    _get_component_api_service,
    correct_slot_code,
    simplify_specification,
    resolve_job_dir_by_id,
    read_component_summary,
    read_slot_summary,
)
from app.services.component_review import (
    _process_detected_components,
    resolve_final_style,
    normalize_jobs_style,
)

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


def detect_single_slot(
    ctx: AppContext,
    job_id: str,
    roi_index: int,
    slot_index: int,
) -> dict:
    """检测单个仓位，返回 processed_components."""
    try:
        job_dir = resolve_job_dir_by_id(ctx, job_id)

        # 统一使用 read_slot_summary 读取（优先 corrected_slot_summary.json，与前端审核数据源一致）
        slot_summary = read_slot_summary(ctx, job_id)
        if not slot_summary.get("roi_results"):
            raise NotFoundError(message="仓位摘要不存在")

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
            logger.error(
                f"detect_single_slot API service 初始化失败 provider={api_provider}: "
                f"{type(exc).__name__}: {exc}",
                exc_info=True,
            )
            return {
                "data": {
                    "status": "ok",
                    "roi_index": roi_index,
                    "slot_index": slot_index,
                    "slot_id": f"roi_{roi_index}_slot_{slot_index:03d}",
                    "components": [],
                    "error": f"API service initialization failed: {exc}",
                }
            }

        from app.services.component_mapping_service import load_component_mapping

        component_mapping = load_component_mapping(ctx)

        # 读取 jobs.style 基色,供 _process_detected_components 翻译最终 style 用
        jobs_style = "白底黑字"
        try:
            with ctx.session() as session:
                job_row = get_job(session, job_id)
            if job_row:
                jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))
        except Exception as db_exc:
            logger.warning(f"detect_single_slot 读 jobs.style 失败,使用默认: {db_exc}")

        # slot_id 使用 slot_summary 的真实 roi_id(全格式,如 page_001_roi_001_slot_002),
        # 保证与 component_review 的 bbox_map join 对齐;找不到 roi 时回退短格式.
        roi_id_full = ""
        for roi_entry in slot_summary.get("roi_results", []):
            if roi_entry.get("roi_index") == roi_index:
                roi_id_full = str(roi_entry.get("roi_id") or "").strip()
                break
        slot_id = (
            f"{roi_id_full}_slot_{slot_index:03d}"
            if roi_id_full
            else f"roi_{roi_index}_slot_{slot_index:03d}"
        )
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
                    extra_hint=extra_hint, jobs_style=jobs_style,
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
                            "slot_id": slot_id,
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
                    slot_annotation = '无'
                slot_common_code = str(slot_result.get("slot_common_code", "") or "").strip()
                processed_components, any_invalid = _process_detected_components(
                    components, component_mapping, api_provider, slot_annotation, jobs_style,
                    slot_common_code=slot_common_code,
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
            slot_common_code = str(result.get("slot_common_code", "") or "").strip()
            processed_components, _ = _process_detected_components(
                components, component_mapping, api_provider, slot_annotation, jobs_style,
                slot_common_code=slot_common_code,
            )

        logger.info(f"detect_single_slot 检测完成 {slot_id}, 共 {len(processed_components)} 个元件")

        # 同步回写 DB（与 component_summary.json 增量更新并行）:
        # - 删除该 slot 旧 component_detections 行（覆盖被过滤掉的旧 DPA/MPA 等）；
        # - bulk_upsert 当前过滤后的元件明细。
        # 不再依赖审核端"先读到旧数据再过滤"的链路，前端审核页 DB 路径立即生效。
        try:
            from app.repositories.component_detection_repository import (
                bulk_upsert as _bulk_upsert_detections,
                delete_by_slot as _delete_detections_by_slot,
            )
            from app.utils import build_detection_id as _build_det_id

            detection_rows = []
            for idx, comp in enumerate(processed_components):
                detection_rows.append({
                    "job_id": job_id,
                    "slot_id": slot_id,
                    "detection_id": _build_det_id(slot_id, idx, job_id),
                    "score": comp.get("score", 0),
                    "id_text": comp.get("id_text", ""),
                    "specification": comp.get("specification", ""),
                    "line1": comp.get("line1", ""),
                    "line2": comp.get("line2", ""),
                    "line3": comp.get("line3", ""),
                    "line4": comp.get("line4", ""),
                    "top_left_corner": comp.get("top_left_corner", ""),
                    "top_right_corner": comp.get("top_right_corner", ""),
                    "review_reason": comp.get("review_reason", ""),
                    "style": comp.get("style", "白底黑字"),
                })
            with ctx.session() as session:
                # delete 与 upsert 共用一个事务:任一步骤失败整体回滚,
                # 避免 delete 已生效但 upsert 失败导致该 slot 数据凭空消失。
                _delete_detections_by_slot(session, job_id, slot_id, commit=False)
                _bulk_upsert_detections(session, detection_rows)
            logger.info(
                "detect_single_slot 回写 DB: slot=%s detections=%d",
                slot_id, len(detection_rows),
            )
        except Exception as db_exc:
            logger.warning(
                "detect_single_slot 回写 DB 失败(事务已回滚, 旧数据保留): slot=%s err=%s",
                slot_id, db_exc,
            )

        return {
            "data": {
                "status": "ok",
                "roi_index": roi_index,
                "slot_index": slot_index,
                "slot_id": slot_id,
                "components": processed_components,
                "slot_annotation": slot_annotation,
                # 公共仓号（LLM 顶层 slot_common_code），MQ 路径下供 mq_consumer 写入 Redis 缓存
                "slot_common_code": slot_common_code,
            }
        }

    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service detect_single_slot failed: {exc}", exc_info=True)
        raise DatabaseError(message=str(exc))


def detect_one_slot(
    ctx: AppContext,
    job_id: str,
    roi_index: int,
    slot_index: int,
) -> dict[str, Any]:
    """MQ consumer 友好的纯同步入口.

    与 detect_single_slot 的差异:
    - 严格同步(不依赖线程池/MQ);
    - 抛出未捕获的异常(由 consumer 捕获并写 component_detection_tasks.error_message),
      而不是封装为 DatabaseError(便于区分业务/系统错误).

    返回结构:
      {
        "slot_id": "roi_{roi_index}_slot_{slot_index}",
        "roi_index": int,
        "slot_index": int,
        "components": [...],     # 已 mapping 的元件列表
        "elapsed_sec": float,
      }
    """
    import time as _time

    started = _time.monotonic()
    result = detect_single_slot(ctx, job_id, roi_index, slot_index)
    elapsed = _time.monotonic() - started
    # detect_single_slot 顶层 data.data 形如 {status, slot_id, components, ...} 或直接是 dict,
    # slot_id 优先取内部真实全格式(如 page_001_roi_001_slot_002),保证写库命名空间与 slot_summary 一致.
    inner = (result.get("data") or {}) if isinstance(result.get("data"), dict) else {}
    slot_id = result.get("slot_id") or inner.get("slot_id") or f"roi_{roi_index}_slot_{slot_index}"
    # 同时兼容两种情况,优先取 data 字段的 components,再回退到 processed_components,
    # 最后从顶层 components 取.
    components = (
        inner.get("components")
        or result.get("processed_components")
        or result.get("components")
        or []
    )
    # 补充 slot_annotation / slot_common_code（detect_single_slot 内部已有,
    # 但 detect_one_slot 返回值之前漏了这两个字段,导致 MQ consumer 写 Redis/json 时取不到）
    slot_annotation = str(
        inner.get("slot_annotation") or result.get("slot_annotation") or ""
    ).strip()
    slot_common_code = str(
        inner.get("slot_common_code") or result.get("slot_common_code") or ""
    ).strip()
    return {
        "slot_id": slot_id,
        "roi_index": int(roi_index),
        "slot_index": int(slot_index),
        "components": components,
        "slot_annotation": slot_annotation,
        "slot_common_code": slot_common_code,
        "elapsed_sec": round(elapsed, 3),
    }


async def detect_multiple_slots(
    ctx: AppContext,
    job_id: str,
    slots_to_detect: list,
    batch_size: int = 4,
) -> dict:
    """批量检测多个仓位（async 入口 + AsyncOpenAI），返回 results 列表.

    改造要点:
      - 内部 `detect_one_async` 为 async 协程, 通过 `await api_service.extract_components_from_image_async`
        调用豆包 async 客户端, 不再阻塞事件循环;
      - 原 `loop.run_in_executor` 替换为 `await asyncio.gather`, 整体并发数仍由 batch_size 控制
        (超过 batch_size 时通过切片分批 await, 保持与旧实现相同的并发上限);
      - 业务语义保持不变: 仓号校正、top_left_corner 回退链、DPA/MPA/CVM/DPM 过滤、
        仓号无效重试、日志格式都保持一致;
      - 单仓位重试 (`retry_one_async`) 走 `detect_single_slot` (同步 service) 时
        用 `await asyncio.to_thread` 包装, 避免同步豆包 HTTP 阻塞事件循环;
      - 后台调用方 (`mq_consumer` / `BackgroundTasks`) 不经此入口, 不受影响.
    """
    if not slots_to_detect:
        return {"data": {"results": []}}

    try:
        # 批次开始时间，用于统计整批检测耗时
        batch_start_ts = time.time()
        job_dir = resolve_job_dir_by_id(ctx, job_id)

        # 统一使用 read_slot_summary 读取（优先 corrected_slot_summary.json，与前端审核数据源一致）
        slot_summary = read_slot_summary(ctx, job_id)
        if not slot_summary.get("roi_results"):
            raise NotFoundError(message="仓位摘要不存在")

        slot_crop_map = {}
        for roi_entry in slot_summary.get("roi_results", []):
            roi_idx = roi_entry.get("roi_index", 0)
            for record in roi_entry.get("records", []):
                slot_idx = record.get("slot_index", 0)
                crop_path = record.get("slot_crop_path", "")
                if crop_path:
                    slot_crop_map[f"{roi_idx}_{slot_idx}"] = crop_path

        api_provider = ctx.config.get("pipeline", {}).get("component_api_provider", "doubao").lower()
        # 当前函数由事件循环直接调用, 用 async 客户端避免豆包同步 HTTP 阻塞 loop
        api_service = _get_component_api_service(ctx.config, api_provider, use_async=True)

        from app.services.component_mapping_service import load_component_mapping

        component_mapping = load_component_mapping(ctx)

        # 读取 jobs.style 基色,供 detect_one_async 内联注入最终 style
        jobs_style = "白底黑字"
        try:
            with ctx.session() as session:
                job_row = get_job(session, job_id)
            if job_row:
                jobs_style = normalize_jobs_style(job_row.get("style", "白底黑字"))
        except Exception as db_exc:
            logger.warning(f"detect_multiple_slots 读 jobs.style 失败,使用默认: {db_exc}")

        async def detect_one_async(slot_info):
            """单仓位 async 检测: 仅豆包 API 调用走 await, 其它路径处理仍是同步 CPU 计算."""
            # 单仓位检测开始时间，用于统计每个仓位的 API 耗时
            slot_start_ts = time.time()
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
            logger.info(f"detect_multiple_slots 开始检测 {slot_id}, provider={api_provider}")

            try:
                if api_provider == "doubao":
                    result = await api_service.extract_components_from_image_async(
                        crop_abs_path, component_mapping=component_mapping, use_keys_only=True,
                        jobs_style=jobs_style,
                    )
                    if "error" in result:
                        logger.error(
                            f"detect_multiple_slots 检测 {slot_id} API 失败"
                            f"（耗时 {time.time() - slot_start_ts:.1f}s）: {result['error']}"
                        )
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
                            comp["top_left_corner"] = correct_slot_code(comp["top_left_corner"])
                        if comp.get("id_text"):
                            comp["id_text"] = correct_slot_code(comp["id_text"])

                    # top_left_corner 回退链:
                    # 1) 不规范时回退为 id_text;
                    # 2) 仍不规范时, 用仓位公共仓号 slot_common_code 兜底, 并标记 is_fallback=True
                    #    (供下方 DPA/MPA/CVM/DPM 过滤分支精准识别"无独立仓号"的仪表元件)
                    any_invalid = False
                    slot_common_code_multi = str(slot_result.get("slot_common_code", "") or "").strip()
                    slot_common_norm_m = correct_slot_code(slot_common_code_multi) if slot_common_code_multi else ""
                    for comp in components:
                        tlc = comp.get("top_left_corner", "").strip()
                        # 档位 1: 回退为 id_text
                        if not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc):
                            comp["top_left_corner"] = comp.get("id_text", "")
                        tlc = comp.get("top_left_corner", "").strip()
                        # 档位 2: 仍不规范时, 用公共仓号兜底, 标记 is_fallback
                        is_fallback = False
                        if (
                            (not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc))
                            and slot_common_norm_m
                            and re.match(r'^#\d+[A-Za-z]$', slot_common_norm_m)
                        ):
                            comp["top_left_corner"] = slot_common_norm_m
                            is_fallback = True
                        comp["is_fallback"] = is_fallback
                        tlc = comp.get("top_left_corner", "").strip()
                        if not tlc or not re.match(r'^#\d+[A-Za-z]$', tlc):
                            any_invalid = True

                    slot_annotation = str(slot_result.get("slot_annotation", "") or "").strip()
                    if not slot_annotation:
                        slot_annotation = '无'

                    # DPA/MPA/CVM/DPM 仪表元件过滤：元件 top_left_corner 等于该仓位公共仓号
                    # （slot_common_norm_m）时直接过滤，不再要求 is_fallback——与
                    # _process_detected_components / detect_multiple_slots 单图路径
                    # 行为对齐。
                    # 判定 meter 类型时只用 id_text / matched_mapping_key（类型字段）,
                    # 二者都空时才回退到 LLM 描述字段(line3='多功能電路分析表' 等),
                    # 避免非 meter 元件被描述里的 'CVM' 等字样误判。
                    if slot_common_norm_m:
                        kept_multi = []
                        for comp in components:
                            _type_id = (
                                (comp.get("id_text", "") or "").strip().upper() + " " +
                                (comp.get("matched_mapping_key", "") or "").strip().upper()
                            )
                            _is_meter = any(
                                re.search(r'(?<![A-Z0-9])' + re.escape(t) + r'(?![A-Z0-9])', _type_id)
                                for t in ("DPA", "MPA", "CVM", "DPM")
                            )
                            if not _is_meter and not _type_id.strip():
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
                            tlc = (comp.get("top_left_corner", "") or "").strip()
                            if (
                                _is_meter
                                and tlc == slot_common_norm_m
                            ):
                                logger.info(
                                    f"detect_multiple_slots(多图批) 过滤仓号等于公共仓号的仪表元件: "
                                    f"slot={slot_id} tlc={tlc} id={comp.get('id_text')} "
                                    f"matched={comp.get('matched_mapping_key', '')} common={slot_common_norm_m}"
                                )
                                continue
                            kept_multi.append(comp)
                        components = kept_multi

                    # 仓号无效：不占用当前协程原地重试，标记后由批量检测统一调用单仓位检测重试
                    if any_invalid:
                        logger.info(f"detect_multiple_slots {slot_id} 仓号无效，标记待重试（不占用当前协程）")
                        return {
                            "roi_index": roi_idx,
                            "slot_index": slot_idx,
                            "slot_id": slot_id,
                            "components": components,
                            "slot_annotation": slot_annotation,
                            "slot_common_code": slot_common_code_multi,
                            "retry_required": True,
                        }
                else:
                    # 非 doubao provider 走同步客户端, 用 to_thread 让出事件循环,
                    # 避免 httpx.Client / requests 阻塞 loop.
                    result = await asyncio.to_thread(
                        api_service.extract_components_from_image,
                        crop_abs_path, component_mapping,
                    )
                    if "error" in result:
                        logger.error(
                            f"detect_multiple_slots 检测 {slot_id} API 失败"
                            f"（耗时 {time.time() - slot_start_ts:.1f}s）: {result['error']}"
                        )
                        return {
                            "roi_index": roi_idx,
                            "slot_index": slot_idx,
                            "error": result["error"],
                            "components": [],
                        }
                    components = result.get("components", [])
                    slot_annotation = '无'
                    slot_common_code_multi = str(result.get("slot_common_code", "") or "").strip()

                    # 仓号校正
                    for comp in components:
                        if comp.get("top_left_corner"):
                            comp["top_left_corner"] = correct_slot_code(comp["top_left_corner"])
                        if comp.get("id_text"):
                            comp["id_text"] = correct_slot_code(comp["id_text"])

                    # top_left_corner 回退链 (local_glm 分支):
                    # 1) 不规范时回退为 id_text;
                    # 2) 仍不规范时, 用仓位公共仓号 slot_common_code 兜底, 并标记 is_fallback=True.
                    slot_common_norm_local = correct_slot_code(slot_common_code_multi) if slot_common_code_multi else ""
                    for comp in components:
                        tlc = comp.get("top_left_corner", "").strip()
                        # 档位 1: 回退为 id_text
                        if not tlc or not re.match(r'^\u0023\d+[A-Za-z]$', tlc):
                            comp["top_left_corner"] = comp.get("id_text", "")
                        tlc = comp.get("top_left_corner", "").strip()
                        # 档位 2: 仍不规范时, 用公共仓号兜底, 标记 is_fallback
                        is_fallback = False
                        if (
                            (not tlc or not re.match(r'^\u0023\d+[A-Za-z]$', tlc))
                            and slot_common_norm_local
                            and re.match(r'^\u0023\d+[A-Za-z]$', slot_common_norm_local)
                        ):
                            comp["top_left_corner"] = slot_common_norm_local
                            is_fallback = True
                        comp["is_fallback"] = is_fallback

                    # DPA/MPA/CVM/DPM 仪表元件过滤：top_left_corner 等于公共仓号时跳过
                    # 判定 meter 类型时只用 id_text / matched_mapping_key（类型字段）,
                    # 二者都空时才回退到 LLM 描述字段(line3='多功能電路分析表' 等),
                    # 避免非 meter 元件被描述里的 'CVM' 等字样误判。
                    if slot_common_norm_local:
                        kept = []
                        for comp in components:
                            # 方案 B: 仅过滤仓号来自公共仓号兜底 (is_fallback=True) 的元件
                            if not comp.get("is_fallback"):
                                kept.append(comp)
                                continue
                            _type_id = (
                                (comp.get("id_text", "") or "").strip().upper() + " " +
                                (comp.get("matched_mapping_key", "") or "").strip().upper()
                            )
                            _is_meter = any(
                                re.search(r'(?<![A-Z0-9])' + re.escape(t) + r'(?![A-Z0-9])', _type_id)
                                for t in ("DPA", "MPA", "CVM", "DPM")
                            )
                            if not _is_meter and not _type_id.strip():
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
                            tlc = (comp.get("top_left_corner", "") or "").strip()
                            if _is_meter and tlc == slot_common_norm_local:
                                logger.info(
                                    f"detect_multiple_slots 过滤仓号等于公共仓号的仪表元件: slot={slot_id} "
                                    f"tlc={tlc} id={comp.get('id_text')} matched={comp.get('matched_mapping_key', '')} common={slot_common_norm_local}"
                                )
                                continue
                            kept.append(comp)
                        components = kept

                # 白底颜色标记：作为独立 'style' 字段，不再追加到 review_reason
                # 最终 style 由 jobs.style 基色 + slot_annotation 是否含三角+R 翻译得到
                if slot_annotation:
                    final_style = resolve_final_style(jobs_style, slot_annotation)
                    for comp in components:
                        # 反向剥离 review_reason 中残留的历史白底标签（兼容旧数据）
                        reason = comp.get("review_reason", "") or ""
                        for legacy_tag in ('白底红字', '白底橘字', '白底黑字', '红底白字', '黑底白字'):
                            if reason.endswith(legacy_tag):
                                reason = reason[: -len(legacy_tag)].rstrip('；').rstrip()
                            elif legacy_tag in reason:
                                reason = reason.replace('；' + legacy_tag, '').replace(legacy_tag, '').strip()
                        comp["review_reason"] = reason
                        # 注入最终 style（4 枚举之一）
                        comp["style"] = final_style

                # 单仓位检测成功：输出识别结果摘要（元件数 + 耗时）
                logger.info(
                    f"detect_multiple_slots 检测完成 {slot_id}: 成功识别 {len(components)} 个元件，"
                    f"耗时 {time.time() - slot_start_ts:.1f}s"
                )

                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "slot_id": slot_id,
                    "components": components,
                    "slot_annotation": slot_annotation,
                    "slot_common_code": slot_common_code_multi,
                }
            except Exception as e:
                logger.error(
                    f"detect_multiple_slots 检测 {slot_id} 异常"
                    f"（耗时 {time.time() - slot_start_ts:.1f}s）: {e}"
                )
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "error": str(e),
                    "components": [],
                }

        async def retry_one_async(slot_info):
            """对仓号无效的仓位调用单仓位检测进行重试（单仓位检测自带仓号重试循环）.

            detect_single_slot 是同步函数（含豆包同步 HTTP 调用）,
            用 asyncio.to_thread 包装以让出事件循环.
            """
            roi_idx = slot_info["roi_index"]
            slot_idx = slot_info["slot_index"]
            slot_id = f"roi_{roi_idx}_slot_{slot_idx:03d}"
            logger.info(f"detect_multiple_slots 单仓位重试 {slot_id}")
            try:
                single = await asyncio.to_thread(
                    detect_single_slot, ctx, job_id, roi_idx, slot_idx
                )
                data = single.get("data", {})
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "slot_id": slot_id,
                    "components": data.get("components", []),
                    "slot_annotation": data.get("slot_annotation", ""),
                    "slot_common_code": data.get("slot_common_code", ""),
                    "error": data.get("error", ""),
                }
            except Exception as e:
                logger.error(f"detect_multiple_slots 单仓位重试 {slot_id} 异常: {e}")
                return {
                    "roi_index": roi_idx,
                    "slot_index": slot_idx,
                    "slot_id": slot_id,
                    "components": [],
                    "error": str(e),
                }

        total_slots = len(slots_to_detect)
        # 本批待检测仓位明细（用于日志追踪批次边界与仓位范围）
        batch_slot_ids = [f"roi_{s['roi_index']}_slot_{s['slot_index']:03d}" for s in slots_to_detect]
        logger.info(
            f"detect_multiple_slots 开始批量检测: 共 {total_slots} 个仓位"
            f"[{', '.join(batch_slot_ids)}]，批内最大并发 {min(batch_size, total_slots)}，provider={api_provider}"
        )

        # 并发上限与旧实现保持一致: 用 Semaphore 限制 batch_size 路并发,
        # 内部全部 await detect_one_async 让出事件循环, 单 worker 下其它 HTTP 请求可并发.
        concurrency = max(1, min(batch_size, total_slots))
        sem = asyncio.Semaphore(concurrency)

        async def _guarded(s):
            async with sem:
                return await detect_one_async(s)

        all_results = await asyncio.gather(*[_guarded(s) for s in slots_to_detect])

        # 仓号无效的仓位：不阻塞批次主流程，之后单独调用单仓位检测重试（最多 batch_size 并发）
        retry_slots = [r for r in all_results if r.get("retry_required")]
        if retry_slots:
            retry_slot_ids = [r.get("slot_id", "") for r in retry_slots]
            logger.info(
                f"detect_multiple_slots 有 {len(retry_slots)} 个仓位仓号无效"
                f"（{', '.join(retry_slot_ids)}），调用单仓位检测重试"
            )
            retry_concurrency = max(1, min(batch_size, len(retry_slots)))
            retry_sem = asyncio.Semaphore(retry_concurrency)

            async def _retry_guarded(r):
                async with retry_sem:
                    return await retry_one_async(r)

            retry_results = await asyncio.gather(
                *[_retry_guarded(r) for r in retry_slots]
            )

            retry_map = {f"{r['roi_index']}_{r['slot_index']}": r for r in retry_results}
            for idx, r in enumerate(all_results):
                if r.get("retry_required"):
                    key = f"{r['roi_index']}_{r['slot_index']}"
                    replaced = retry_map.get(key)
                    if replaced:
                        all_results[idx] = replaced
                    else:
                        # 兜底：重试结果缺失时转为失败，避免将 retry_required 标记返回给前端
                        all_results[idx] = {
                            "roi_index": r["roi_index"],
                            "slot_index": r["slot_index"],
                            "slot_id": r.get("slot_id", ""),
                            "components": [],
                            "error": "单仓位重试失败：重试结果缺失",
                        }

        success_count = sum(1 for r in all_results if not r.get("error"))
        # 批次完成摘要：成功率 + 整批耗时 + 失败仓位明细
        failed_slot_ids = [
            r.get("slot_id") or f"roi_{r['roi_index']}_slot_{r['slot_index']:03d}"
            for r in all_results if r.get("error")
        ]
        batch_elapsed = time.time() - batch_start_ts
        logger.info(
            f"detect_multiple_slots 批次完成: 成功 {success_count}/{total_slots}，"
            f"耗时 {batch_elapsed:.1f}s，失败仓位: {', '.join(failed_slot_ids) if failed_slot_ids else '无'}"
        )

        return {"data": {"results": all_results}}

    except (NotFoundError, BadRequestError, DatabaseError):
        raise
    except Exception as exc:
        logger.error(f"Service detect_multiple_slots failed: {exc}", exc_info=True)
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
        from app.services.component_mapping_service import load_component_mapping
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
            from app.services.slot_common_code_cache import put_slot_common_code
            _code = str(result.get("slot_common_code", "") or "").strip()
            if _code:
                put_slot_common_code(ctx, job_row["job_id"], slot_id, _code)
        except Exception as _exc:
            logger.warning("同步 slot_common_code 到 Redis 失败: %s", _exc)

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
