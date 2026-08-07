"""MQ 生产者 - 元件检测任务入队(aio-pika 异步版本).

约定:
- publish_component_detect: 落 DB 一行 queued → publish 到 component.detect.queue;
  若 DB 写入失败则不 publish,避免幽灵消息。
- payload 格式: {task_id, job_id, roi_index, slot_index, queued_at_iso}
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime
from typing import Any

from app.core.context import AppContext
from app.core.logger import get_logger
from app.core.mq_dlx import get_dlx_name, get_queue_v2_name
from app.repositories.component_detection_task_repository import insert_task

logger = get_logger(__name__)


def _new_task_id() -> str:
    """生成 UUID4 hex(32 字符),满足 VARCHAR(64)."""
    return uuid.uuid4().hex


async def _publish_with_retry(
    exchange,
    message,
    routing_key,
    *,
    max_retries: int,
    base_sec: float,
) -> None:
    """指数退避 publish 重试。

    异常分类:
    - AMQPConnectionError / AMQPError / ConnectionError: 可重试
    - 其他异常: 直接上抛

    重试间隔: base_sec ** attempt(1/4/16 秒 ...)。
    """
    import aio_pika
    last_exc = None
    for attempt in range(1, max_retries + 1):
        try:
            await exchange.publish(message, routing_key=routing_key)
            return
        except (
            aio_pika.exceptions.AMQPConnectionError,
            aio_pika.exceptions.ChannelClosed,
            aio_pika.exceptions.ConnectionClosed,
            ConnectionError,
            OSError,
        ) as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            sleep_sec = base_sec ** attempt
            logger.warning(
                "[mq_producer] publish 失败 (attempt %d/%d),%ss 后重试: %s",
                attempt, max_retries, sleep_sec, exc,
            )
            await asyncio.sleep(sleep_sec)
    raise RuntimeError(
        f"publish 重试 {max_retries} 次后仍失败: {last_exc}"
    )


async def publish_component_detect(
    ctx: AppContext,
    *,
    job_id: str,
    roi_index: int,
    slot_index: int,
    extra_payload: dict[str, Any] | None = None,
) -> str:
    """异步发布一条元件检测任务.

    步骤:
      1. 生成 task_id(UUID4 hex)
      2. 落 DB 一行 status='queued'
      3. publish 到 mq_config.queue_component_detect 队列
      4. 返回 task_id

    失败语义:
      - DB 不可用: 抛 RuntimeError(由调用方回退同步路径)
      - MQ publish 失败: 抛 RuntimeError(由调用方回退同步路径)
    """
    if ctx.mq is None:
        raise RuntimeError("MQ 未启用或不可用")

    task_id = _new_task_id()
    payload: dict[str, Any] = {
        "task_id": task_id,
        "job_id": job_id,
        "roi_index": int(roi_index),
        "slot_index": int(slot_index),
        "queued_at_iso": datetime.utcnow().isoformat(),
    }
    if extra_payload:
        payload.update(extra_payload)

    # 1. 落 DB(必须先于 publish,避免幽灵消息)
    with ctx.session() as session:
        insert_task(
            session,
            task_id=task_id,
            job_id=job_id,
            roi_index=roi_index,
            slot_index=slot_index,
            payload=payload,
        )
        session.commit()

    # 2. publish (aio-pika async)
    import aio_pika

    connection = ctx.mq.connection
    # channel 在 robust_connection 下是短生命周期即可
    channel = await connection.channel(publisher_confirms=True)
    try:
        queue = get_queue_v2_name()
        dlx_name = get_dlx_name()
        # durable=True 与下方 Message(delivery_mode=PERSISTENT) 保证 broker 重启后消息不丢
        # x-dead-letter-exchange 必须与 consumer 端 ensure_dlx() 一致,
        # 否则两侧参数不等价会触发 PRECONDITION_FAILED。
        await channel.declare_queue(
            queue,
            durable=True,
            arguments={"x-dead-letter-exchange": dlx_name},
        )
        await _publish_with_retry(
            channel.default_exchange,
            aio_pika.Message(
                body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=queue,
            max_retries=int(
                os.getenv("MQ_PUBLISH_RETRY_MAX", "3")
            ),
            base_sec=float(
                os.getenv("MQ_PUBLISH_RETRY_BASE_SEC", "1")
            ),
        )
        logger.info(
            "[mq_producer] 入队成功 task_id=%s job_id=%s roi=%s slot=%s queue=%s",
            task_id,
            job_id,
            roi_index,
            slot_index,
            queue,
        )
    finally:
        try:
            await channel.close()
        except Exception:
            pass

    return task_id