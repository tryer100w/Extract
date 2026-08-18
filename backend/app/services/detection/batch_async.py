"""多仓位并发检测（async 入口）.

``detect_multiple_slots`` 内部使用 ``asyncio.gather`` + ``Semaphore(batch_size)``
并发调用 ``api_service.extract_components_from_image_async``，让出事件循环；
仓号无效的仓位通过 ``detect_single_slot``（同步）单独重试。
"""
from __future__ import annotations

import asyncio
import re
import time

from app.core.context import AppContext
from app.core.exceptions import BadRequestError, DatabaseError, NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job
from app.services.component import resolve_job_dir_by_id
from app.services.component.api_factory import _get_component_api_service
from app.services.component.io import read_slot_summary
from app.services.component.text import correct_slot_code
from app.services.component.style import normalize_jobs_style, resolve_final_style

# 重试入口是同步函数，本模块内直接 import 避免 asyncio.to_thread 内 lazy import。
from .single_slot import detect_single_slot

logger = get_logger(__name__)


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

        from app.services.component.mapping_service import load_component_mapping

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

                # 把每个 comp 的 detection → mapping 键值对写入 Redis,
                # 供审核"覆盖元件映射表"按 DB 主键精确锁定唯一 mapping 行。
                # 走 to_thread 让出事件循环,避免阻塞同 worker 的其它 HTTP 请求。
                # 写入所需的 mapping_id 直接来自 comp.mapping_id (由 fill_mapping_details 之前
                # 通过 component_mapping dict[text_info] 命中, 整段不再做文本反查)。
                try:
                    from app.repositories.component_detection_repository import (
                        bulk_upsert,
                        delete_by_slot,
                        fetch_ids_by_detection_ids,
                    )
                    from app.services.component.review import _record_detection_mapping_link_bulk
                    from app.utils import build_detection_id as _build_det_id_m

                    def _write_links():
                        detection_rows = []
                        comp_mapping_id_per_detection: list[int | None] = []
                        detection_id_strs: list[str] = []
                        for idx, comp in enumerate(components or []):
                            if not isinstance(comp, dict):
                                continue
                            det_id = _build_det_id_m(slot_id, idx, job_id)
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
                            detection_id_strs.append(det_id)
                            mid = comp.get("mapping_id")
                            try:
                                comp_mapping_id_per_detection.append(
                                    int(mid) if mid is not None else None
                                )
                            except (TypeError, ValueError):
                                comp_mapping_id_per_detection.append(None)
                        if not detection_rows:
                            return 0
                        with ctx.session() as session:
                            delete_by_slot(session, job_id, slot_id, commit=False)
                            bulk_upsert(session, detection_rows)
                        # 用单独的 session 取主键, 避免与原事务 commit/rollback 时机冲突
                        with ctx.session() as session:
                            detection_id_to_db_id = fetch_ids_by_detection_ids(
                                session, detection_id_strs
                            )
                        links_to_write: list[tuple[int, int]] = []
                        for det_id, mid in zip(detection_id_strs, comp_mapping_id_per_detection):
                            db_id = detection_id_to_db_id.get(det_id)
                            if db_id and mid:
                                links_to_write.append((int(db_id), int(mid)))
                        return _record_detection_mapping_link_bulk(ctx, links_to_write)

                    written = await asyncio.to_thread(_write_links)
                    if written:
                        logger.info(
                            "detect_multiple_slots 写 detection→mapping Redis: "
                            "slot=%s links=%d", slot_id, written,
                        )
                except Exception as link_exc:
                    logger.warning(
                        "detect_multiple_slots 写 detection→mapping Redis 失败: "
                        "slot=%s err=%s",
                        slot_id, link_exc,
                    )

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