"""RabbitMQ 死信交换机(DLX)与死信队列(DLQ)声明工具.

约定:
- DLX 名称: MQ_DLX_EXCHANGE 环境变量,默认 "component.detect.queue.dlx"
- DLQ 名称: MQ_DLQ 环境变量,默认 "component.detect.queue.dlq"
- 主队列 v2: MQ_QUEUE_V2 环境变量,默认 "component.detect.queue.v2"
- 主队列 v2 必须带 `x-dead-letter-exchange` 参数,否则消费者 NACK 无法路由到 DLQ

设计:
- DLX 用 fanout 即可(只有一种死信来源,无需路由键区分)
- 主队列声明时 arguments 含 `x-dead-letter-exchange`
- 已存在的旧队列(component.detect.queue)无 DLX 参数,与 v2 不冲突;新代码全切到 v2

运维迁移:
- 部署首次启用前: rabbitmqctl delete_queue component.detect.queue
  (避免参数不匹配导致 PRECONDITION_FAILED;若使用 v2 则无冲突)

错误处理:
- 遇到 PRECONDITION_FAILED(已存在的 v2 队列缺少 DLX 参数)时,抛出
  DLXPreconditionFailed 并附带**一键恢复命令**(HTTP API 或 rabbitmqctl),
  避免 consumer 静默死亡。
"""
from __future__ import annotations

import os
from typing import Any

import aio_pika
from aiormq.exceptions import ChannelPreconditionFailed
from app.core.logger import get_logger

logger = get_logger(__name__)


class DLXPreconditionFailed(RuntimeError):
    """RabbitMQ 队列已存在但参数与代码不一致。

    常见原因:旧版 producer 用错误参数声明过 v2 队列,导致后续带
    x-dead-letter-exchange 的 declare_queue 触发 PRECONDITION_FAILED。

    恢复:用本异常的 ``recovery_hint`` 字段给出的命令删除旧队列后重启 consumer。
    """

    def __init__(self, queue_name: str, dlx_name: str, original_exc: Exception):
        self.queue_name = queue_name
        self.dlx_name = dlx_name
        self.original_exc = original_exc
        dlq_name = os.getenv("MQ_DLQ", "component.detect.queue.dlq")
        self.recovery_hint = (
            f"队列 {queue_name!r} 已存在但参数不匹配"
            f"(缺少 x-dead-letter-exchange={dlx_name!r})。\n\n"
            "恢复步骤(二选一):\n\n"
            "[A] RabbitMQ HTTP API(无需登录容器):\n"
            f'  curl -u guest:guest -X DELETE "http://127.0.0.1:15672/api/queues/%2F/{queue_name}"\n'
            f'  curl -u guest:guest -X DELETE "http://127.0.0.1:15672/api/queues/%2F/{dlq_name}"\n'
            f'  curl -u guest:guest -X DELETE "http://127.0.0.1:15672/api/exchanges/%2F/{dlx_name}"\n\n'
            "[B] 进入 rabbitmq 容器执行:\n"
            f"  docker exec rabbitmq rabbitmqctl delete_queue {queue_name}\n"
            f"  docker exec rabbitmq rabbitmqctl delete_queue {dlq_name}\n"
            f"  docker exec rabbitmq rabbitmqctl delete_exchange {dlx_name}\n\n"
            "然后重启 consumer:\n"
            "  cd backend && python -m app.consumer_main"
        )
        super().__init__(
            f"PRECONDITION_FAILED on queue {queue_name!r}.\n{self.recovery_hint}"
        )


def get_dlx_name() -> str:
    return os.getenv("MQ_DLX_EXCHANGE", "component.detect.queue.dlx")


def get_dlq_name() -> str:
    return os.getenv("MQ_DLQ", "component.detect.queue.dlq")


def get_queue_v2_name() -> str:
    return os.getenv("MQ_QUEUE_V2", "component.detect.queue.v2")


async def ensure_dlx(connection: Any) -> str:
    """声明 DLX/DLQ + 主队列 v2。返回主队列 v2 名。

    幂等:已存在的同名同参队列/交换机/队列不会被改动。

    注意:本函数**不关闭 channel**,由调用方统一管理 channel 生命周期。
    这样调用方可以在同一 channel 上继续 declare_queue / set_qos /
    queue.iterator() 等操作,避免重复 declare 触发 PRECONDITION_FAILED。

    异常处理:
    - 若 v2 队列已存在但参数与代码不一致(典型场景:旧版 producer 用错误参数
      声明过),捕获 aiormq.exceptions.ChannelPreconditionFailed 并抛出
      DLXPreconditionFailed,异常信息中包含**一键恢复命令**(HTTP API 或
      rabbitmqctl),让运维一眼看到怎么修。
    """
    channel = await connection.channel()
    dlx_name = get_dlx_name()
    dlq_name = get_dlq_name()
    main_queue_name = get_queue_v2_name()

    # 1. DLX (fanout, durable)
    dlx = await channel.declare_exchange(
        dlx_name,
        type=aio_pika.ExchangeType.FANOUT,
        durable=True,
    )
    # 2. DLQ (durable)
    dlq = await channel.declare_queue(dlq_name, durable=True)
    # 3. DLQ 绑定到 DLX
    await dlq.bind(dlx)
    # 4. 主队列 v2 带 x-dead-letter-exchange 参数
    try:
        main_queue = await channel.declare_queue(
            main_queue_name,
            durable=True,
            arguments={"x-dead-letter-exchange": dlx_name},
        )
    except ChannelPreconditionFailed as exc:
        # 队列已存在但参数不匹配(常见:旧版 producer 已不带参数声明过 v2)。
        # 此时不能继续启动 consumer,否则必死循环 — 抛清晰异常给运维。
        logger.error(
            "[mq_dlx] 主队列 %s 参数与代码不一致,启动中止。详见异常 recovery_hint",
            main_queue_name,
        )
        try:
            await channel.close()
        except Exception:
            pass
        raise DLXPreconditionFailed(main_queue_name, dlx_name, exc) from exc

    logger.info(
        "[mq_dlx] DLX 声明完成 main=%s dlx=%s dlq=%s",
        main_queue_name, dlx_name, dlq_name,
    )
    # 返回 (Queue 对象, channel),调用方直接用 Queue.iterator() 避免再 get_queue
    return main_queue, channel