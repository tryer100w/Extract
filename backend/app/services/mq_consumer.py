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
"""
from __future__ import annotations

import asyncio
import json
import signal
from typing import Any

from app.repositories.component_detection_repository import bulk_upsert
from app.services.component_match import resolve_job_dir_by_id
from app.services.slot_common_code_cache import put_slot_common_code
from app.services.slot_detection import detect_one_slot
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


class ComponentDetectConsumer:
    """元件检测消息消费者(aio-pika 异步)."""

    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self._should_stop = False
        self._stop_event = asyncio.Event()

    def request_stop(self, *_args: Any) -> None:
        """供信号处理调用,触发优雅停机."""
        logger.info("[mq_consumer] 收到停机信号,准备退出...")
        self._should_stop = True
        self._stop_event.set()

    async def _handle_one(self, payload: dict[str, Any]) -> None:
        """处理一条已解析的 payload."""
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

        try:
            # 0. 已被用户取消的任务直接跳过
            with self.ctx.session() as session:
                row = get_by_task_id(session, task_id)
            if row is None:
                logger.warning("[mq_consumer] task_id=%s 不存在,跳过", task_id)
                return
            if row.get("status") == "cancelled":
                logger.info("[mq_consumer] task_id=%s 已取消,跳过", task_id)
                return
            # 0.5 终态短路:已 succeeded/failed 的任务被 redelivered 不再重跑,避免浪费豆包调用
            if row.get("status") in {"succeeded", "failed"}:
                logger.info(
                    "[mq_consumer] task_id=%s 已完成 (status=%s),跳过",
                    task_id,
                    row.get("status"),
                )
                return

            # 1. 标 running
            with self.ctx.session() as session:
                mark_running(session, task_id)
                session.commit()

            # 2. 调 detect_one_slot(同步函数,在线程池外跑会阻塞 event loop;
            #    detect_single_slot 内部已经是同步 CPU/IO 调用,此处直接 await run_in_executor)
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                None, detect_one_slot, self.ctx, job_id, roi_index, slot_index
            )
            components = result.get("components", []) or []

            # 3. 写 component_detections(幂等 bulk_upsert)
            slot_id = result.get("slot_id") or f"roi_{roi_index}_slot_{slot_index}"
            rows = []
            for idx, comp in enumerate(components):
                rows.append(
                    {
                        "job_id": job_id,
                        "slot_id": slot_id,
                        "detection_id": build_detection_id(slot_id, idx),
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
                        task_id,
                        len(rows),
                        affected,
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
                _slot_detections = result.get("components", []) or []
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
        except Exception as exc:
            logger.error(
                "[mq_consumer] task_id=%s 处理失败: %s",
                task_id,
                exc,
                exc_info=True,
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

        max_attempts = self.ctx.mq.reconnect_max_attempts
        interval = self.ctx.mq.reconnect_interval_sec
        attempt = 0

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
                # 不阻塞 consumer 自身接收新消息
                async with queue.iterator() as it:
                    async for message in it:
                        if self._should_stop:
                            await message.ack()
                            break
                        # 用 asyncio.create_task 让 handler 并发执行,不等上一条完成
                        asyncio.create_task(self._on_message(message))

                # 跳出 iterator 后(收到 stop),等待所有后台 handler 收尾
                try:
                    await channel.close()
                except Exception:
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
                        await channel.close()
                    except Exception:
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