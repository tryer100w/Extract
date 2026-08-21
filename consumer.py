"""RabbitMQ 消费者。

特性:
- 状态机显式(DISCONNECTED / CONNECTING / CONSUMING / RECONNECTING / STOPPED)
- 指数退避 + 抖动(避免雪崩)
- 可配置最大重试次数
- 优雅停机(统一信号处理，Ctrl+C / SIGTERM 后所有 consumer 退出)
- 每条消息入库追踪(RECEIVED → PROCESSING → SUCCESS/FAILED)
- 失败消息推 DLQ
"""
from __future__ import annotations

import enum
import random
import signal
from app.utils.logger_handler import get_logger
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pika.exceptions import (
    AMQPConnectionError,
    ChannelClosedByBroker,
    ConnectionClosedByBroker,
    StreamLostError,
)
from pyodbc import IntegrityError
from sqlalchemy import select

from app.common.constants import (
    CODE_SERVER_ERROR,
    MQ_DLQ_CALCULATE_ROUTING_KEY,
    MQ_DLQ_UPLOAD_ROUTING_KEY,
    MQ_FAILED,
    MQ_PROCESSING,
    MQ_QUEUE_BOM1_CALCULATE_PARSE,
    MQ_QUEUE_BOM1_UPLOAD_PARSE,
    MQ_QUEUE_BOM2_CALCULATE_PARSE,
    MQ_QUEUE_BOM2_UPLOAD_PARSE,
    MQ_QUEUE_BOM3_CALCULATE_PARSE,
    MQ_QUEUE_BOM3_UPLOAD_PARSE,
    MQ_QUEUE_MO_CALCULATE_PARSE,
    MQ_QUEUE_MO_UPLOAD_PARSE,
    MQ_RECEIVED,
    MQ_SUCCESS,
    TASK,
)
from app.common.exception import BusinessException
from app.config.database import session_scope
from app.config.mq_config import (
    DECLARE_MAP,
    declare_calculate_dlq_topology,
    declare_upload_dlq_topology,
    get_connection,
    loads,
)
from app.config.settings import MQ_EXCHANGE
from app.models.scm_entity import MQMessageLog
from app.services import comparison_mq as comp_mq_svc
from app.services import upload_mq as upload_mq_svc
from app.schemas.MQMessage import UploadTaskMessage, BOMCalculateTaskMessage

logger = get_logger("scm.backend.consumer")


# ----------------------------
# 状态机
# ----------------------------
class ConsumerState(str, enum.Enum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    CONSUMING = "CONSUMING"
    RECONNECTING = "RECONNECTING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    FAILED = "FAILED"


# ----------------------------
# 重连策略(可放到 settings.py,从 env 读)
# ----------------------------
@dataclass
class RetryPolicy:
    max_retries: int = 3  # 0 = 无限重试
    base_delay: float = 1.0  # 第一次重试延迟
    max_delay: float = 30.0  # 退避上限
    jitter: float = 0.3  # 抖动比例 = 30%


# ----------------------------
# 核心类
# ----------------------------
class RabbitMQConsumer:
    """ 单队列消费者. 线程安全, start/stop 可在不同线程调用 """

    def __init__(self,
                 queue_name: str,              # 要监听的队列名，如 bom.upload.bom1
                 bom_type: str,                # BOM 类型 (BOM1/BOM2/BOM3/MO)，用于查找 topology
                 task_type: TASK,              # 任务类型 (UPLOAD/CALCULATE)，决定 _dispatch 走哪个分支
                 prefetch_count: int = 2,      # QOS: RabbitMQ 同时推送的最大未 ack 消息数，防积压
                 retry: RetryPolicy = field(default_factory=RetryPolicy)) -> None:  # 断线重连策略
        self._queue_name = queue_name
        self._prefetch = prefetch_count
        self._retry = retry
        self._bom_type = bom_type
        self._task_type = task_type
        self._state = ConsumerState.DISCONNECTED  # 当前状态，由状态机驱动
        self._stop_request = threading.Event()    # Event A: stop() 通知 consumer "请停止"
        self._stopped = threading.Event()         # Event B: consumer 通知主线程 "已停妥"
        self._connection: Optional[pika.BlockingConnection] = None  # 当前 MQ 连接
        self._channel: Optional[BlockingChannel] = None            # 当前 MQ 通道
        self._consumer_tag: Optional[str] = None   # RabbitMQ 返回的消费者标签，停机时取消用
        self._attempt = 0                           # 当前重连尝试次数

    """
    @property
    用来把类里的一个方法，伪装成属性来访问，而不是调用方法（不用加 ()），主要用于做属性的读取、校验、封装。
    搭配 @xxx.setter（可读写 + 数据校验）
    """
    @property
    def state(self) -> ConsumerState:
        return self._state

    @property
    def stop_event(self) -> threading.Event:
        """
        底层Event可由其他线程set()出发停机

        """
        return self._stop_request

    @property
    def is_running(self) -> bool:
        return self._state not in (ConsumerState.STOPPED, ConsumerState.FAILED, ConsumerState.DISCONNECTED)

    def _set_state(self, new_state: ConsumerState):
        if new_state == self._state:
            return
        logger.info(f"consumer state: {self._state.value} -> {new_state.value}")
        self._state = new_state

    def _consume_loop(self) -> None:
        """
        轮询时间循环, 直到stop_event 被 set 或连接断开

        """
        assert self._connection is not None
        while not self._stop_request.is_set() and self._connection.is_open:
            self._connection.process_data_events(time_limit=1)

    def _open_connection(self, bom_type: str) -> None:
        self._connection = get_connection()
        self._channel = self._connection.channel()
        declare_fn = DECLARE_MAP[self._task_type.value][self._bom_type]
        declare_fn(channel=self._channel)
        if self._task_type == TASK.UPLOAD:
            declare_upload_dlq_topology(channel=self._channel)
        elif self._task_type == TASK.CALCULATE:
            declare_calculate_dlq_topology(channel=self._channel)
        self._channel.basic_qos(prefetch_count=self._prefetch)
        self._consumer_tag = self._channel.basic_consume(
            queue=self._queue_name,
            on_message_callback=self._dispatch,
        )

    # 消费消息
    """
    参数	         类型	  用途
    ch	         BlockingChannel	当前通道
    method	     pika.spec.Basic.Deliver	delivery_tag、routing_key 等元信息
    properties	 pika.BasicProperties	消息头（content_type、headers 等）
    body	     bytes	   消息体
    """
    def _dispatch(self,
                  ch: BlockingChannel,
                  method: pika.spec.Basic.Deliver,
                  _properties: pika.BasicProperties,
                  body: bytes) -> None:
        """消息入口:解析 -> 幂等校验 -> 业务 -> 写状态机日志 -> ack。"""
        tag = method.delivery_tag
        try:
            payload = loads(body)
            # **payload = 把字典里的每一对 key: value，拆成 key=value 格式，传给函数 / 类构造函数
            if self._task_type == TASK.UPLOAD:
                msg = UploadTaskMessage(**payload)
            elif self._task_type == TASK.CALCULATE:
                msg = BOMCalculateTaskMessage(**payload)
            else:
                msg = None
        except Exception as exc:
            logger.error(f"解析payload错误: {exc}")
            # 解析失败的消息直接丢进DLQ
            rk = MQ_DLQ_UPLOAD_ROUTING_KEY if self._task_type == TASK.UPLOAD else MQ_DLQ_CALCULATE_ROUTING_KEY
            self._push_to_dlq(ch=ch, body=body, original_rk=rk, error=str(exc))
            traceback.print_exc()
            ch.basic_ack(delivery_tag=tag)
            return

        # ====== 幂等校验:INSERT message_id UNIQUE 约束 ======
        if not self._mark_received(msg):
            logger.info(f"重复消息, 跳过当前消息. message_id={msg.message_id}")
            ch.basic_ack(delivery_tag=tag)
            return

        # ====== 进入 PROCESSING ======
        self._update_status(msg.message_id, status=MQ_PROCESSING, update_time=datetime.now())

        # ====== 业务处理 ======
        try:
            outcome_excel = None
            if self._task_type == TASK.UPLOAD:
                upload_mq_svc.process_upload_task(msg.to_dict())
            elif self._task_type == TASK.CALCULATE:
                # NOTE 生成的文件名
                outcome_excel = comp_mq_svc.process_calculate_task(msg.to_dict())
            self._update_status(msg.message_id, status=MQ_SUCCESS,
                                outcome=outcome_excel,update_time=datetime.now())
            ch.basic_ack(delivery_tag=tag)
        except BusinessException as exc:
            logger.error(f"business exception, message_id={msg.message_id}, err={exc}")
            traceback.print_exc()
            self._update_status(msg.message_id, status=MQ_FAILED, update_time=datetime.now(),
                                error_msg=exc.msg)
            rk = MQ_DLQ_UPLOAD_ROUTING_KEY if self._task_type == TASK.UPLOAD else MQ_DLQ_CALCULATE_ROUTING_KEY
            self._push_to_dlq(ch=ch, body=body, original_rk=rk, error=exc.msg)
            ch.basic_ack(delivery_tag=tag)
        except Exception as exc:
            err_msg = f"系统内部错误, 请联系管理员"
            logger.error(f"handler failed, message_id={msg.message_id}, err={exc}")
            traceback.print_exc()
            # 写 FAILED 状态,推 DLQ,然后 ack 主队列
            self._update_status(msg.message_id, status=MQ_FAILED, update_time=datetime.now(),
                                error_msg=err_msg)
            rk = MQ_DLQ_UPLOAD_ROUTING_KEY if self._task_type == TASK.UPLOAD else MQ_DLQ_CALCULATE_ROUTING_KEY
            self._push_to_dlq(ch=ch, body=body, original_rk=rk, error=err_msg)
            ch.basic_ack(delivery_tag=tag)

    def _safe_close(self) -> None:
        try:
            if self._channel and self._channel.is_open:
                self._channel.close()
        except Exception as exc:
            logger.error(f'channel [{self._channel}] close failed. err = {exc}')
            traceback.print_exc()
        try:
            if self._connection and self._connection.is_open:
                self._connection.close()
        except Exception as exc:
            logger.error(f'connection [{self._connection}] close failed. err = {exc}')
            traceback.print_exc()
        self._channel = None
        self._connection = None
        self._consumer_tag = None

    def _should_give_up(self) -> bool:
        return 0 < self._retry.max_retries <= self._attempt

    def _next_delay(self) -> float:
        # 指数延迟
        exp = min(self._retry.base_delay * (2 ** (self._attempt - 1)), self._retry.max_delay)
        jitter_range = exp * self._retry.jitter
        return max(0.0, exp + random.uniform(-jitter_range, jitter_range))

    def _push_to_dlq(self, ch: BlockingChannel, body: bytes, original_rk: str, error: str) -> None:
        """ 失败消息推 DLQ 队列, 主队列 ACK """
        try:
            rk = (MQ_DLQ_UPLOAD_ROUTING_KEY
                  if self._task_type == TASK.UPLOAD
                  else MQ_DLQ_CALCULATE_ROUTING_KEY)
            ch.basic_publish(
                exchange=MQ_EXCHANGE,
                routing_key=rk,
                body=body,
                properties=pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=2,
                    headers={
                        "x-original-routing-key": original_rk,
                        "x-error": error[:500],
                        "x-failed-at": datetime.now().isoformat(),
                    },
                ),
            )
        except Exception as exc:
            logger.error(f"DLQ failed: {exc}")
            traceback.print_exc()

    def _update_status(self, message_id: str, status: str,
                       update_time: datetime, outcome: str | None = None, error_msg=None) -> None:
        """ 更新MQMessageLog状态和信息 """
        with session_scope() as session:
            try:
                log = session.execute(
                    select(MQMessageLog).where(MQMessageLog.message_id == message_id)
                ).scalar_one_or_none()
                if not log:
                    return
                log.status = status
                log.update_time = update_time
                if error_msg: log.error_msg = error_msg
                if outcome: log.file_name = outcome
                session.commit()

            except Exception as exc:
                session.rollback()
                logger.exception(f"update_status failed: {exc}")

    def _mark_received(self, msg: UploadTaskMessage | BOMCalculateTaskMessage | None) -> bool:
        """入库一行,UNIQUE(message_id) 冲突说明已处理过,返回 False。"""
        if not msg:
            raise BusinessException(code=CODE_SERVER_ERROR, msg=f"msg为空")
        with session_scope() as session:
            try:
                log = MQMessageLog()
                log.message_id = msg.message_id
                log.bom_type = msg.bom_type
                log.task_type = self._task_type.value
                log.queue_name = self._queue_name
                log.file_name = "-" if not hasattr(msg, "files") else "\n".join(msg.files)
                log.status = MQ_RECEIVED
                log.create_time = datetime.now()
                session.add(log)
                session.commit()
                return True
            except IntegrityError as exc:
                session.rollback()
                logger.error(f"主键重复(数据重复), error = {exc}")
                traceback.print_exc()
                return False
            except Exception as exc:
                session.rollback()
                logger.error(f"mark_received failed:, err = {exc}")
                traceback.print_exc()
                self._channel.basic_nack(delivery_tag=tag)
                return False

    def start(self) -> None:
        """ 阻塞运行, 直到stop() 被调用或超过最大重试次数 """
        self._stop_request.clear()
        self._stopped.clear()
        self._set_state(new_state=ConsumerState.CONNECTING)
        logger.info(f"consumer starting, queue = {self._queue_name}")

        try:
            while not self._stop_request.is_set():
                try:
                    self._open_connection(bom_type=self._bom_type)
                    self._attempt = 0
                    self._set_state(new_state=ConsumerState.CONSUMING)
                    logger.info(f"consumer is ready, queue = {self._queue_name}")
                    self._consume_loop()  # 阻塞, 被 stop唤醒后正常返回
                    # 正常退出
                    break
                except (
                        AMQPConnectionError,
                        ConnectionClosedByBroker,
                        StreamLostError,
                        ChannelClosedByBroker
                ) as exc:
                    self._safe_close()
                    if self._should_give_up():
                        self._set_state(ConsumerState.FAILED)
                        logger.error(f'consumer giving up after {self._retry.max_retries} retry, err = {exc}')
                        traceback.print_exc()
                        raise BusinessException(code=CODE_SERVER_ERROR, msg="consumer failed")
                    self._set_state(ConsumerState.RECONNECTING)
                    self._attempt += 1
                    delay = self._next_delay()
                    logger.warning(f"consumer disconnected, attempt={self._attempt}, sleep={delay}, err={exc}")
                    # 可被立即唤醒
                    if self._stop_request.wait(delay):
                        break
                except Exception as exc:
                    self._safe_close()
                    logger.error(f'consumer unexpected error = {exc}')
                    traceback.print_exc()
                    if self._should_give_up():
                        self._set_state(ConsumerState.FAILED)
                    if self._stop_request.wait(self._next_delay()):
                        break
        finally:
            self._set_state(ConsumerState.STOPPED)
            self._stopped.set()
            self._safe_close()
            logger.info(f"consumer stopped, queue = {self._queue_name}")

    def stop(self, timeout: float = 15.0) -> None:
        """请求停机, 但不直接操作 pika channel
        避免跨线程调用BlockingConnection的问题
        """
        if not self.is_running:
            return
        self._set_state(ConsumerState.STOPPED)
        self._stop_request.set()

    def wait_until_stopped(self, timeout: Optional[float] = None) -> bool:
        """ 阻塞直到消费者真正STOPPED """
        return self._stopped.wait(timeout=timeout)


def main() -> int:
    import threading
    consumers = [
        # ---- 上传消息队列 ----
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM1_UPLOAD_PARSE, bom_type="BOM1", task_type=TASK.UPLOAD),
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM2_UPLOAD_PARSE, bom_type="BOM2", task_type=TASK.UPLOAD),
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM3_UPLOAD_PARSE, bom_type="BOM3", task_type=TASK.UPLOAD),
        RabbitMQConsumer(queue_name=MQ_QUEUE_MO_UPLOAD_PARSE, bom_type="MO", task_type=TASK.UPLOAD),
        # ---- 计算消息队列 ----
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM1_CALCULATE_PARSE, bom_type="BOM1", task_type=TASK.CALCULATE),
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM2_CALCULATE_PARSE, bom_type="BOM2", task_type=TASK.CALCULATE),
        RabbitMQConsumer(queue_name=MQ_QUEUE_BOM3_CALCULATE_PARSE, bom_type="BOM3", task_type=TASK.CALCULATE),
        RabbitMQConsumer(queue_name=MQ_QUEUE_MO_CALCULATE_PARSE, bom_type="MO", task_type=TASK.CALCULATE),
    ]
    for c in consumers:
        threading.Thread(target=c.start, daemon=True, name=f'consumer-{c._queue_name}').start()

    _shutdown = threading.Event()

    def _signal_handler(signum, _frame):
        logger.info(f'signal {signum}, stopping all consumers')
        for c in consumers:
            threading.Thread(target=c.stop, daemon=True, name=f"stop-{c._queue_name}").start()
        _shutdown.set()

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    # 等待 shutdown event, 每隔1秒就检查一次
    while not _shutdown.wait(timeout=1):
        pass

    for c in consumers:
        c.wait_until_stopped(timeout=10)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
