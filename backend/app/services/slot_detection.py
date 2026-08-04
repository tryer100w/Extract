"""仓位检测模块。

承载从 job_service 中拆出的仓位检测相关职责：
- 单个/批量仓位元件检测：detect_single_slot / detect_multiple_slots
- 仓位/元件检测历史结果：get_slot_result_data / get_component_result_data

依赖方向：本模块 → component_match / component_review / core / component_mapping_service（单向，不反向依赖 job_service）。
"""
from __future__ import annotations

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor

from app.core.context import AppContext
from app.core.exceptions import (
    BadRequestError,
    DatabaseError,
    NotFoundError,
)
from app.core.logger import get_logger
from app.services.component_match import (
    _get_component_api_service,
    _correct_slot_code,
    resolve_job_dir_by_id,
    read_component_summary,
    read_slot_summary,
)
from app.services.component_review import _process_detected_components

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

        from app.services.component_mapping_service import load_component_mapping

        component_mapping = load_component_mapping(ctx)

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

        from app.services.component_mapping_service import load_component_mapping

        component_mapping = load_component_mapping(ctx)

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
