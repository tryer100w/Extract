"""MQ 消费者 - 元件检测任务(aio-pika 异步版本).

工作流(单条消息):
  1. 解析 JSON payload,获取 task_id/job_id/roi_index/slot_index
  2. mark_running(DB)
  3. 调用 detect_one_slot(ctx, job_id, roi_index, slot_index)
  4. 把结果写 component_detections 表(bulk_upsert,幂等)
  5. mark_succeeded(DB, result_summary)
  6. ACK(message.ack)

失败:
  - 任一异常 → mark_failed(DB, error_message),ACK(防止 poison message 阻塞队列)
  - 如果是 cancelled 任务 → 跳过落库,ACK

并发模型:
  - 每个 message 派发为独立 asyncio.Task(asyncio.create_task),不阻塞 consumer 接收新消息
  - _handle_one 中调 detect_one_slot(同步)走 _detect_executor(default 8 workers),
    单进程内 8 路 LLM 并行,与 detect_multiple_slots(batch_size=4)对齐吞吐
  - _detect_executor 在 start() 入口创建,stop() 时 shutdown(wait=True) 等所有 in-flight 完成
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from app.repositories.component_detection_repository import bulk_upsert
from app.services.component import resolve_job_dir_by_id
from app.services.jobs.log import Step, add_job_log
from app.services.jobs.slot_common_code_cache import put_slot_common_code
from app.services.detection import detect_one_slot
from app.utils import build_detection_id, write_json

from app.core.context import AppContext
from app.core.logger import get_logger
from app.core.mq_dlx import DLXPreconditionFailed, ensure_dlx, get_queue_v2_name
from app.repositories.component_detection_task_repository import (
    get_by_task_id,
    mark_failed,
    mark_running,
    mark_succeeded,
)

logger = get_logger(__name__)


# 单 consumer 进程内允许并行的 LLM 识别 worker 数。
# 默认 8——与 detect_multiple_slots 的 batch_size=4 相比翻倍,显著缩短大批量任务的总耗时。
# 通过环境变量 MQ_DETECT_WORKERS 覆盖,便于按硬件/DOUBAO_RATE_LIMIT 调优。
_DEFAULT_DETECT_WORKERS = 8
_DETECT_WORKERS = max(
    1,
    int(os.getenv("MQ_DETECT_WORKERS", str(_DEFAULT_DETECT_WORKERS))),
)


class ComponentDetectConsumer:
    """元件检测消息消费者(aio-pika 异步)."""

    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self._should_stop = False
        self._stop_event = asyncio.Event()
        # 8 worker 线程池:每个 _handle_one 把 detect_one_slot(同步阻塞)丢到池里,
        # 单进程允许 8 路 LLM 并行调用。等价于 detect_multiple_slots 的 batch_size=8。
        self._detect_executor: Optional[ThreadPoolExecutor] = None
        # in-flight 任务集合,用于 stop() 时 await 所有任务收尾
        self._inflight: set[asyncio.Task] = set()
        # aio-pika queue.iterator() 在没有新消息时是阻塞等待下一条消息,
        # 单纯设 _should_stop 标志不会被 iterator 看到。
        # request_stop 需要主动 cancel iterator 才能让 async for 退出。
        self._iterator: Optional[Any] = None
        # 保存事件循环句柄,request_stop(同步)可以从信号线程跨线程 cancel task
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def request_stop(self, *_args: Any) -> None:
        """供信号处理调用,触发优雅停机.

        aio-pika 的 queue.iterator() 内部用 async for 等待下一条消息,
        不会轮询 _should_stop 标志。这里必须主动 cancel iterator,
        才能让 _consume_loop 跳出 async for 走 finally 路径。

        request_stop 是**同步**方法,被主线程信号处理器调用,而 consumer
        跑在事件循环线程里。cancel task 必须通过 loop.call_soon_threadsafe
        投递回事件循环,否则 RuntimeError("attached to a different loop")。
        """
        logger.info("[mq_consumer] 收到停机信号,准备退出...")
        self._should_stop = True
        self._stop_event.set()
        iterator = self._iterator
        loop = self._loop
        if iterator is None or loop is None:
            return
        # 跨线程把 cancel 投到事件循环里跑,await QueueIterator.__aexit__()
        # (它是 coroutine,不能裸调)
        try:
            asyncio.run_coroutine_threadsafe(
                iterator.__aexit__(None, None, None), loop
            )
        except Exception:
            pass

    def _resolve_full_slot_id(
        self, job_id: str, roi_index: int, slot_index: int
    ) -> Optional[str]:
        """根据 roi_index + slot_index 从 slot_summary 反查全格式 slot_id.

        slot_summary.roi_results[].records[] 是按 roi_index + slot_index 平铺,
        其中 roi_id 为 'page_NNN_roi_NNN' 全格式 (与 bbox_map 同命名空间),
        返回 page_NNN_roi_NNN_slot_NNN. 用于 detect_one_slot 未返回 slot_id 时的兜底.

        Returns:
            全格式 slot_id 字符串;找不到则返回 None.
        """
        try:
            from app.services.component.io import read_slot_summary

            slot_summary = read_slot_summary(self.ctx, job_id)
            for roi_entry in slot_summary.get("roi_results", []) or []:
                if int(roi_entry.get("roi_index", 0)) != int(roi_index):
                    continue
                roi_id = str(roi_entry.get("roi_id", "") or "")
                if not roi_id:
                    continue
                for record in roi_entry.get("records", []) or []:
                    if int(record.get("slot_index", 0)) == int(slot_index):
                        return f"{roi_id}_slot_{int(slot_index):03d}"
        except Exception as exc:
            logger.warning("[mq_consumer] _resolve_full_slot_id 兜底失败: %s", exc)
        return None

    async def _handle_one(self, payload: dict[str, Any]) -> None:
        """处理一条已解析的 payload。

        幂等性保障（MQ redelivery 防护）：
          1) 终态短路：查询 task 状态若已是 succeeded/failed/cancelled,直接 ACK 返回,
             不再调豆包 API（避免 ack 丢失引发的"已 succeeded 还重跑 detect"）。
          2) ON CONFLICT (detection_id) 幂等：bulk_upsert 用 detection_id（包含 job_id 前缀）
             作为唯一键,同一 (job_id, slot_id, idx) 重投递会被更新而非重复写入。
          3) JSON 落盘：component_summary.json 按 slot_id 单 slot 增量更新,
             业务读取路径不依赖 MQ 是否成功落盘。
          4) Redis slot_common_code 缓存：跨进程共享公共仓号,DB 路径读取时合并。

        失败处理：mark_failed 写库 + 业务异常 throw → 上层 _on_message
        路由到 DLQ,运维可人工 requeue 或丢弃。
        """
        task_id = payload.get("task_id", "")
        job_id = payload.get("job_id", "")
        roi_index = int(payload.get("roi_index", 0))
        slot_index = int(payload.get("slot_index", 0))
        logger.info(
            "[mq_consumer] 收到任务 task_id=%s job_id=%s roi=%s slot=%s",
            task_id,
            job_id,
            roi_index,
            slot_index,
        )
        add_job_log(
            self.ctx, job_id, Step.MQ_TASK_RECEIVED,
            f"mq task received task_id={task_id} roi={roi_index} slot={slot_index}",
            log_level="INFO",
        )

        try:
            # 0. 已被用户取消的任务直接跳过
            with self.ctx.session() as session:
                row = get_by_task_id(session, task_id)
            if row is None:
                logger.warning("[mq_consumer] task_id=%s 不存在,跳过", task_id)
                return
            if row.get("status") == "cancelled":
                logger.info("[mq_consumer] task_id=%s 已取消,跳过", task_id)
                add_job_log(
                    self.ctx, job_id, Step.MQ_TASK_CANCELLED,
                    f"mq task cancelled (pre-run) task_id={task_id}",
                    log_level="INFO",
                )
                return
            # 0.5 终态短路:已 succeeded/failed 的任务被 redelivered 不再重跑,避免浪费豆包调用
            if row.get("status") in {"succeeded", "failed"}:
                logger.info(
                    "[mq_consumer] task_id=%s 已完成 (status=%s),跳过",
                    task_id,
                    row.get("status"),
                )
                add_job_log(
                    self.ctx, job_id, Step.MQ_TASK_SHORT_CIRCUIT,
                    f"mq task short-circuit task_id={task_id} status={row.get('status')}",
                    log_level="INFO",
                )
                return

            # 1. 标 running
            with self.ctx.session() as session:
                mark_running(session, task_id)
                session.commit()
            add_job_log(
                self.ctx, job_id, Step.MQ_TASK_RAN,
                f"mq task running task_id={task_id}",
                log_level="INFO",
            )

            # 2. 调 detect_one_slot(同步阻塞调用,丢到 _detect_executor 中并发 8 路)
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                self._detect_executor,
                detect_one_slot,
                self.ctx,
                job_id,
                roi_index,
                slot_index,
            )
            components = result.get("components", []) or []

            # 3. 写 component_detections(幂等 bulk_upsert)
            slot_id = result.get("slot_id") or ""
            # 兜底:detect_one_slot 未返回 slot_id 时,从 slot_summary 反查全格式 roi_id,
            # 避免使用短格式 roi_N_slot_N(无法与 slot_summary 的 bbox_map join,前端 slots 为空)
            if not slot_id:
                slot_id = self._resolve_full_slot_id(job_id, roi_index, slot_index) \
                    or f"roi_{roi_index}_slot_{slot_index}"
            rows = []
            for idx, comp in enumerate(components):
                rows.append(
                    {
                        "job_id": job_id,
                        "slot_id": slot_id,
                        "detection_id": build_detection_id(slot_id, idx, job_id),
                        "score": comp.get("score"),
                        "id_text": comp.get("id_text", "") or "",
                        "specification": comp.get("specification", "") or "",
                        "line1": comp.get("line1", "") or "",
                        "line2": comp.get("line2", "") or "",
                        "line3": comp.get("line3", "") or "",
                        "line4": comp.get("line4", "") or "",
                        "top_left_corner": comp.get("top_left_corner", "") or "",
                        "top_right_corner": comp.get("top_right_corner", "") or "",
                        "review_reason": comp.get("review_reason", "") or "",
                        "style": comp.get("style", "白底黑字") or "白底黑字",
                    }
                )
            if rows:
                logger.info(
                    "[mq_consumer] task_id=%s 准备写库 rows=%d",
                    task_id,
                    len(rows),
                )
                affected = 0
                with self.ctx.session() as session:
                    # 用普通 bulk_upsert, RETURNING 同事务下 expire_on_commit 关 cursor 会失败。
                    affected = bulk_upsert(session, rows)
                    session.commit()
                logger.info(
                    "[mq_consumer] task_id=%s 写库完成 affected=%d",
                    task_id,
                    affected,
                )
                if affected != len(rows):
                    logger.error(
                        "[mq_consumer] task_id=%s 写库异常 rows=%d affected=%d (期望一致)",
                        task_id, len(rows), affected,
                    )

                # 同步 Redis 中 component_detections.id → component_mappings.id 键值对.
                # mapping_id 由 fill_mapping_details 在 detect_single_slot 阶段直接写到 comp["mapping_id"].
                # 用新 session 取主键, 避免 RETURNING 同事务 commit 关 cursor。
                try:
                    from app.repositories.component_detection_repository import (
                        fetch_ids_by_detection_ids,
                    )
                    from app.services.component.review import (
                        _record_detection_mapping_link_bulk,
                    )
                    detection_id_strs = [r["detection_id"] for r in rows]
                    comp_id_list = list(zip(
                        [r["detection_id"] for r in rows],
                        [c.get("mapping_id") for c in components],
                    ))
                    with self.ctx.session() as session:
                        detection_id_to_db_id = fetch_ids_by_detection_ids(
                            session, detection_id_strs
                        )
                    links_to_write: list[tuple[int, int]] = []
                    for det_id, mid in comp_id_list:
                        try:
                            mid_int = int(mid) if mid is not None else None
                        except (TypeError, ValueError):
                            mid_int = None
                        db_id = detection_id_to_db_id.get(det_id)
                        if db_id and mid_int:
                            links_to_write.append((int(db_id), mid_int))
                    if links_to_write:
                        written_links = _record_detection_mapping_link_bulk(
                            self.ctx, links_to_write
                        )
                        logger.info(
                            "[mq_consumer] task_id=%s 写 detection→mapping Redis links=%d",
                            task_id, written_links,
                        )
                except Exception as link_exc:
                    logger.warning(
                        "[mq_consumer] task_id=%s 写 Redis 失败(不影响 task succeeded): %s",
                        task_id, link_exc,
                    )

            # 同步 slot_common_code 到 Redis（DB 表没存这个字段, 必须靠 Redis 缓存供前端审核读取）
            try:
                _code = str(result.get("slot_common_code", "") or "").strip()
                if _code:
                    put_slot_common_code(self.ctx, job_id, slot_id, _code)
            except Exception as _exc:
                logger.warning("mq_consumer 同步 slot_common_code 到 Redis 失败: %s", _exc)

            # 落 component_summary.json（单 slot 增量更新，与 run_real_component_pipeline 对齐）
            # 这样 DB 路径下审核读取 _merge_slot_common_codes 能取到 slot_common_code,
            # 不必完全依赖 Redis 兜底。
            try:
                _slot_common_code = str(result.get("slot_common_code", "") or "").strip()
                _slot_annotation = str(result.get("slot_annotation", "") or "").strip()
                # 把 processed_components 序列化为 json 友好形式（detect 字段已兼容）
                _slot_detections_raw = result.get("components", []) or []
                # 把 build_detection_id 计算出的 detection_id 与 fill_mapping_details 写入的
                # mapping_id 补到 json 友好形式, 方便排查与将来按 JSON 路径做精确反查。
                _slot_detections = []
                for _idx, _c in enumerate(_slot_detections_raw):
                    if isinstance(_c, dict):
                        _c = dict(_c)
                        _c.setdefault("detection_id", build_detection_id(slot_id, _idx, job_id))
                        _slot_detections.append(_c)
                    else:
                        _slot_detections.append(_c)
                _slot_result_entry = {
                    "slot_id": slot_id,
                    "slot_index": int(payload.get("slot_index", 0)),
                    "component_count": len(_slot_detections),
                    "detections": _slot_detections,
                    "slot_annotation": _slot_annotation,
                    "slot_common_code": _slot_common_code,
                }
                _job_dir = resolve_job_dir_by_id(self.ctx, job_id)
                _json_path = _job_dir / "component_yolo" / "component_summary.json"
                _created = not _json_path.exists()
                if _created:
                    _payload = {
                        "schema_version": "mq-single-slot-v1",
                        "artifact_type": "component_summary",
                        "stage": "component_yolo",
                        "job_id": job_id,
                        "roi_results": [
                            {
                                "roi_id": (slot_id.rsplit("_slot_", 1)[0] if "_slot_" in slot_id else "mq_only"),
                                "roi_index": int(payload.get("roi_index", 0)),
                                "slot_results": [_slot_result_entry],
                            }
                        ],
                    }
                else:
                    _payload = json.loads(_json_path.read_text(encoding="utf-8"))
                    # 找到该 slot_id 对应的 slot_results 列表, 不存在则创建
                    _roi_idx = int(payload.get("roi_index", 0))
                    _target_roi = None
                    for _roi in _payload.get("roi_results", []) or []:
                        if int(_roi.get("roi_index", -1)) == _roi_idx:
                            _target_roi = _roi
                            break
                    if _target_roi is None:
                        _target_roi = {
                            "roi_id": (slot_id.rsplit("_slot_", 1)[0] if "_slot_" in slot_id else "mq_only"),
                            "roi_index": _roi_idx,
                            "slot_results": [],
                        }
                        _payload.setdefault("roi_results", []).append(_target_roi)
                    # 按 slot_id 覆盖; 同 slot 多次检测也幂等
                    _replaced = False
                    for i, _s in enumerate(_target_roi.get("slot_results", []) or []):
                        if str(_s.get("slot_id", "")) == str(slot_id):
                            _target_roi["slot_results"][i] = _slot_result_entry
                            _replaced = True
                            break
                    if not _replaced:
                        _target_roi["slot_results"].append(_slot_result_entry)
                # 落盘（write_json 内部会 ensure_dir, 不需要额外 mkdir）
                write_json(_json_path, _payload)
            except Exception as _exc:
                logger.warning(
                    "[mq_consumer] task_id=%s json 落盘失败(不影响 task succeeded): %s",
                    task_id, _exc,
                    exc_info=True,
                )

            # 4. 标 succeeded
            with self.ctx.session() as session:
                mark_succeeded(
                    session,
                    task_id,
                    result_summary={
                        "detection_count": len(rows),
                        "elapsed_sec": result.get("elapsed_sec"),
                        "slot_id": slot_id,
                    },
                )
                session.commit()

            logger.info(
                "[mq_consumer] task_id=%s 完成,detection_count=%d",
                task_id,
                len(rows),
            )
            add_job_log(
                self.ctx, job_id, Step.MQ_TASK_DONE,
                f"mq task done task_id={task_id} detections={len(rows)} slot={slot_id}",
                log_level="INFO",
            )
        except Exception as exc:
            logger.error(
                "[mq_consumer] task_id=%s 处理失败: %s",
                task_id,
                exc,
                exc_info=True,
            )
            add_job_log(
                self.ctx, job_id, Step.MQ_TASK_FAILED,
                f"mq task failed task_id={task_id}: {type(exc).__name__}: {exc}",
                log_level="ERROR",
            )
            try:
                with self.ctx.session() as session:
                    mark_failed(session, task_id, str(exc))
                    session.commit()
            except Exception as inner_exc:
                logger.error(
                    "[mq_consumer] task_id=%s 失败状态落库也失败: %s",
                    task_id,
                    inner_exc,
                )

    async def _on_message(self, message: Any) -> None:
        """aio-pika robust queue 的 async message 回调.

        ACK 策略:
        - 解析失败:ACK(防 poison 阻塞队列)
        - 处理成功:ACK
        - 处理失败:nack(requeue=False) → RabbitMQ 路由到 DLQ
        """
        try:
            payload = json.loads(message.body.decode("utf-8"))
        except Exception as exc:
            # 解析失败:不打印完整 body(可能含敏感信息),只打 message_id
            logger.error(
                "[mq_consumer] 消息解析失败,丢弃: %s, message_id=%s",
                exc,
                getattr(message, "message_id", None),
            )
            try:
                await message.ack()
            except Exception:
                pass
            return
        try:
            await self._handle_one(payload)
            try:
                await message.ack()
            except Exception:
                pass
        except Exception as exc:
            # 处理失败:_handle_one 内部已 mark_failed;此处 nack 让 MQ 路由到 DLQ
            logger.error(
                "[mq_consumer] 消息处理异常,路由到 DLQ: %s", exc,
            )
            try:
                await message.nack(requeue=False)
            except Exception:
                pass

    async def _connect(self) -> Any:
        """建立/复用连接,失败抛 RuntimeError."""
        mq = self.ctx.mq
        if mq is None or not mq.is_connected:
            raise RuntimeError("MQ 未启用或连接不可用")
        return mq.connection

    async def start(self) -> None:
        """阻塞消费. robust_connection 自动重连,业务层只关心信号优雅停机.

        注册 SIGTERM/SIGINT 优雅停机.
        """
        # 跨平台信号注册(Windows 下 signal.SIGTERM 在 asyncio 中不可用,加 hasattr 保护)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, self.request_stop)
        signal.signal(signal.SIGINT, self.request_stop)

        # 启动时创建 LLM 识别专用线程池,默认 8 worker;
        # MQ_DETECT_WORKERS 环境变量可覆盖,便于按硬件 / 豆包 rate limit 调优
        self._detect_executor = ThreadPoolExecutor(
            max_workers=_DETECT_WORKERS,
            thread_name_prefix="mq-detect",
        )
        logger.info(
            "[mq_consumer] 启动 detect executor: max_workers=%d (环境变量 MQ_DETECT_WORKERS 可覆盖)",
            _DETECT_WORKERS,
        )
        # 缓存事件循环句柄,request_stop(在信号线程触发)需要用它把
        # __aexit__ 投递回事件循环线程。
        self._loop = asyncio.get_running_loop()

        max_attempts = self.ctx.mq.reconnect_max_attempts
        interval = self.ctx.mq.reconnect_interval_sec
        attempt = 0

        try:
            await self._consume_loop(max_attempts, interval, attempt)
        finally:
            # 退出时:1) drain in-flight tasks; 2) shutdown 线程池(wait=True 等所有任务结束)
            await self._shutdown_executor()

    async def _consume_loop(self, max_attempts: int, interval: float, attempt: int) -> None:
        while not self._should_stop:
            channel = None
            try:
                connection = await self._connect()
                # 确保 DLX/DLQ/主队列 v2 存在(幂等)。
                # 注意:ensure_dlx 返回 (queue_name, channel),不在内部 close,
                # 避免后续在同一 channel 上重复 declare 触发 PRECONDITION_FAILED。
                try:
                    queue, channel = await ensure_dlx(connection)
                except DLXPreconditionFailed as exc:
                    # 队列参数不一致 — 不是网络问题,重连无意义,直接退出
                    logger.error(
                        "[mq_consumer] DLX 声明失败,consumer 退出。\n%s",
                        exc.recovery_hint,
                    )
                    return
                queue_name = get_queue_v2_name()
                # 复用 ensure_dlx 已声明的 channel,直接 set_qos + iterator。
                # 不再二次 declare_queue(v2 已被 ensure_dlx 带参数声明过)。
                await channel.set_qos(prefetch_count=self.ctx.mq.prefetch_count)
                logger.info(
                    "[mq_consumer] 开始消费 queue=%s prefetch=%d",
                    queue_name,
                    self.ctx.mq.prefetch_count,
                )
                attempt = 0

                # aio-pika robust queue 提供 async iterator,handler 必须 await message.ack/nack
                # 收到消息 → 入队到后台任务,实现"半异步并行":每条消息独立 task,但
                # 不阻塞 consumer 自身接收新消息。
                # detect 阶段受 _detect_executor(默认 8 worker)的 ThreadPoolExecutor 容量约束,
                # 在池满时多余任务自动排队等待,避免无限制并发拖垮豆包 API rate limit。
                # 把 iterator 句柄存到 self._iterator,request_stop 可以主动 __aexit__ 打断。
                async with queue.iterator() as it:
                    self._iterator = it
                    try:
                        async for message in it:
                            if self._should_stop:
                                await message.ack()
                                break
                            # 用 asyncio.create_task 让 handler 并发执行,不等上一条完成
                            task = asyncio.create_task(self._on_message(message))
                            self._inflight.add(task)
                            task.add_done_callback(self._inflight.discard)
                    finally:
                        self._iterator = None

                # 跳出 iterator 后(收到 stop),等待所有后台 handler 收尾
                try:
                    await asyncio.wait_for(channel.close(), timeout=5)
                except (asyncio.TimeoutError, Exception):
                    pass
                return
            except Exception as exc:
                attempt += 1
                logger.warning(
                    "[mq_consumer] 连接/消费异常(第 %d/%d 次): %s",
                    attempt,
                    max_attempts,
                    exc,
                    exc_info=True,
                )
                if channel is not None:
                    try:
                        await asyncio.wait_for(channel.close(), timeout=2)
                    except (asyncio.TimeoutError, Exception):
                        pass
                if attempt >= max_attempts:
                    logger.error(
                        "[mq_consumer] 重连 %d 次后仍失败,退出进程",
                        max_attempts,
                    )
                    return
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                    return  # 等待间隔中收到停止信号
                except asyncio.TimeoutError:
                    pass

    async def _shutdown_executor(self) -> None:
        """优雅关闭 detect executor:先等所有 in-flight 任务收尾,再 shutdown 线程池.

        所有 await 都包了超时,避免在网络断开 / MQ 句柄失效时阻塞进程退出。
        用户按 Ctrl+C 后,即便 MQ/DB 不健康,也要保证 30 秒内退出,不要
        退化成"只能 taskkill /F"。
        """
        if self._detect_executor is None:
            return
        # 1) 等所有 in-flight asyncio.Task 完成(包括已入队但 _handle_one 还在队列中等待的任务)
        if self._inflight:
            logger.info(
                "[mq_consumer] 关闭前等待 %d 个 in-flight 任务收尾",
                len(self._inflight),
            )
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._inflight, return_exceptions=True),
                    timeout=20,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "[mq_consumer] in-flight 任务 20s 未收尾,强制取消"
                )
                for t in list(self._inflight):
                    if not t.done():
                        t.cancel()
            except Exception:
                pass
        # 2) shutdown 线程池(wait=True 等所有已提交任务结束,避免 bean 丢失)。
        # shutdown 是阻塞调用,放到默认 executor 里跑 + 加超时,防止豆包
        # HTTP 客户端重连卡死导致永不退出。
        logger.info("[mq_consumer] 关闭 detect executor(wait=True, timeout=10)")
        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(
                loop.run_in_executor(None, self._detect_executor.shutdown, True),
                timeout=10,
            )
        except asyncio.TimeoutError:
            logger.warning("[mq_consumer] executor.shutdown 10s 超时,放弃等待")
        self._detect_executor = None