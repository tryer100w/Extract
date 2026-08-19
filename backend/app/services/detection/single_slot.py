"""单仓位同步检测入口.

承载:
- ``detect_single_slot``：完整同步流程（含仓号重试循环 + DB 回写）。
- ``detect_one_slot``：MQ consumer 友好的纯同步入口（在 ``detect_single_slot`` 上加 timing + 字段归一化）。
"""
from __future__ import annotations

import time
from typing import Any

from app.core.context import AppContext
from app.core.exceptions import BadRequestError, DatabaseError, NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job
from app.services.component import resolve_job_dir_by_id
from app.services.component.api_factory import _get_component_api_service
from app.services.component.io import read_slot_summary
from app.services.component.review import _process_detected_components
from app.services.component.style import normalize_jobs_style
from app.services.jobs.log import Step, add_job_log

logger = get_logger(__name__)


def detect_single_slot(
    ctx: AppContext,
    job_id: str,
    roi_index: int,
    slot_index: int,
) -> dict:
    """检测单个仓位，返回 processed_components."""
    add_job_log(
        ctx, job_id, Step.DETECT_SLOT_START,
        f"detect_slot start roi={roi_index} slot={slot_index}",
        log_level="INFO",
    )
    result_holder: dict = {}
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
            result_holder["payload"] = {
                "data": {
                    "status": "ok",
                    "roi_index": roi_index,
                    "slot_index": slot_index,
                    "slot_id": f"roi_{roi_index}_slot_{slot_index:03d}",
                    "components": [],
                    "error": f"API service initialization failed: {exc}",
                }
            }
            return result_holder["payload"]

        from app.services.component.mapping_service import load_component_mapping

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
                    result_holder["payload"] = {
                        "data": {
                            "status": "ok",
                            "roi_index": roi_index,
                            "slot_index": slot_index,
                            "slot_id": slot_id,
                            "components": [],
                            "error": result["error"],
                        }
                    }
                    return result_holder["payload"]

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
                result_holder["payload"] = {
                    "data": {
                        "status": "ok",
                        "roi_index": roi_index,
                        "slot_index": slot_index,
                        "components": [],
                        "error": result["error"],
                    }
                }
                return result_holder["payload"]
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
        # - bulk_upsert 当前过滤后的元件明细(RETURNING 主键)。
        # 不再依赖审核端"先读到旧数据再过滤"的链路，前端审核页 DB 路径立即生效。
        try:
            from app.repositories.component_detection_repository import (
                bulk_upsert as _bulk_upsert_detections,
                delete_by_slot as _delete_detections_by_slot,
                fetch_ids_by_detection_ids,
            )
            from app.utils import build_detection_id as _build_det_id
            from app.services.component.review import (
                _record_detection_mapping_link_bulk,
            )

            detection_rows = []
            # 收集每条 comp 的 mapping_id(_process_detected_components 已经把匹配到的
            # component_mappings.id 直接写到 comp dict, 这里原样透传, 不再做反查)。
            comp_mapping_id_per_detection: list[int | None] = []
            for idx, comp in enumerate(processed_components):
                det_id = _build_det_id(slot_id, idx, job_id)
                detection_rows.append({
                    "job_id": job_id,
                    "slot_id": slot_id,
                    "detection_id": det_id,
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
                mid = comp.get("mapping_id")
                try:
                    comp_mapping_id_per_detection.append(int(mid) if mid is not None else None)
                except (TypeError, ValueError):
                    comp_mapping_id_per_detection.append(None)

            with ctx.session() as session:
                # delete 与 bulk_upsert 共用一个事务:任一步骤失败整体回滚,
                # 避免 delete 已生效但 upsert 失败导致该 slot 数据凭空消失。
                _delete_detections_by_slot(session, job_id, slot_id, commit=False)
                _bulk_upsert_detections(session, detection_rows)

            # 在事务外完成 (det_db_id, mapping_id) → Redis 键值对的写入。
            # returned 顺序与 detection_rows 一致; 命中时 mapping_id 直接来自 comp,
            # 整个过程没有任何文本反查或额外的 SQL 查询。
            links_to_write = []
            # 用新 session 取主键, 避免 RETURNING 在 commit 后 cursor 关闭。
            with ctx.session() as session:
                detection_id_to_db_id = fetch_ids_by_detection_ids(
                    session, [r["detection_id"] for r in detection_rows]
                )
            links_to_write: list[tuple[int, int]] = []
            for det_id, mid in zip(
                [r["detection_id"] for r in detection_rows],
                comp_mapping_id_per_detection,
            ):
                db_id = detection_id_to_db_id.get(det_id)
                if db_id and mid:
                    links_to_write.append((int(db_id), int(mid)))

            if links_to_write:
                try:
                    written = _record_detection_mapping_link_bulk(ctx, links_to_write)
                    logger.info(
                        "detect_single_slot 写 detection→mapping Redis: "
                        "slot=%s links=%d",
                        slot_id, written,
                    )
                except Exception as redis_exc:
                    logger.warning(
                        "detect_single_slot 写 detection→mapping Redis 失败: "
                        "slot=%s err=%s", slot_id, redis_exc,
                    )
            logger.info(
                "detect_single_slot 回写 DB: slot=%s detections=%d injected_id=%d",
                slot_id, len(detection_rows), injected_id_count,
            )
        except Exception as db_exc:
            logger.warning(
                "detect_single_slot 回写 DB 失败(事务已回滚, 旧数据保留): slot=%s err=%s",
                slot_id, db_exc,
            )

        result_holder["payload"] = {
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
        return result_holder["payload"]

    except (NotFoundError, BadRequestError, DatabaseError) as exc:
        # 业务异常:对外抛 AppException,JobLog 写一条 ERROR 供排错
        add_job_log(
            ctx, job_id, Step.DETECT_SLOT_FAILED,
            f"detect_slot failed roi={roi_index} slot={slot_index}: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        raise
    except Exception as exc:
        logger.error(f"Service detect_single_slot failed: {exc}", exc_info=True)
        add_job_log(
            ctx, job_id, Step.DETECT_SLOT_FAILED,
            f"detect_slot failed roi={roi_index} slot={slot_index}: {type(exc).__name__}: {exc}",
            log_level="ERROR",
        )
        raise DatabaseError(message=str(exc))
    finally:
        # 正常完成路径在 result_holder 里塞了 payload; 早退/失败路径可能没塞。
        payload = result_holder.get("payload")
        if payload:
            data_block = payload.get("data") or {}
            comps = data_block.get("components") or []
            err = data_block.get("error")
            add_job_log(
                ctx, job_id, Step.DETECT_SLOT_DONE,
                f"detect_slot done roi={roi_index} slot={slot_index} "
                f"components={len(comps)} err={'none' if not err else err[:80]}",
                log_level="INFO" if not err else "WARNING",
            )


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
    started = time.monotonic()
    result = detect_single_slot(ctx, job_id, roi_index, slot_index)
    elapsed = time.monotonic() - started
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