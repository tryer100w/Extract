"""RabbitMQ 客户端工具模块(aio-pika 异步版本).

用途:
    - 创建 RabbitMQ 异步 robust connection
    - 检测连接是否可用
    - MQ 不可用时优雅降级(返回 None,由调用方回退到同步路径)
"""
from __future__ import annotations
import traceback
from typing import Any

from app.core.logger import get_logger

logger = get_logger(__name__)


async def create_mq_client(config: dict[str, Any] | None = None) -> "MqClient | None":
    """异步创建 RabbitMQ 客户端实例并校验连通性.

    参数:
        config: 可选字典,包含以下键:
            - enabled (bool): 是否启用 MQ,默认 False(保护现有部署)
            - host (str): 主机,默认 127.0.0.1
            - port (int): 端口,默认 5672
            - user (str): 用户名,默认 guest
            - password (str): 密码,默认 guest
            - vhost (str): 虚拟主机,默认 /
            - prefetch_count (int): consumer 预取数,默认 4
            - reconnect_max_attempts (int): 重连上限,默认 5
            - reconnect_interval_sec (int): 重连间隔,默认 5
            - queue_component_detect (str): 元件检测队列名,默认 component.detect.queue

    返回:
        MqClient 实例;不可用时返回 None(不抛异常)。
    """
    config = config or {}

    if not config.get("enabled", False):
        logger.info("[mq] 已在配置中禁用(enabled=False),跳过连接尝试")
        traceback.print_exc()
        return None

    try:
        import aio_pika
    except ImportError:
        logger.warning("[mq] 未安装 aio-pika 库,MQ 功能不可用,将走同步路径")
        return None

    try:
        url = _build_url(config)
        # robust_connection 自动重连;heartbeat=30 防空闲断连
        connection = await aio_pika.connect_robust(
            url,
            timeout=2,
        )
        return MqClient(connection=connection, config=config)
    except Exception as exc:
        logger.warning("[mq] 连接失败(%s),将走同步路径", exc)
        return None


def _build_url(config: dict[str, Any]) -> str:
    """构造 AMQP URL. host/port/vhost/凭证来自 config."""
    user = config.get("user", "guest")
    password = config.get("password", "guest")
    host = config.get("host", "127.0.0.1")
    port = int(config.get("port", 5672))
    vhost = config.get("vhost", "/")
    # URL 中的 vhost 需做百分号转义
    from urllib.parse import quote

    return f"amqp://{user}:{password}@{host}:{port}/{quote(vhost, safe='')}"


class MqClient:
    """RabbitMQ 客户端封装(aio-pika 异步版本).

    行为对齐 app.core.redis_client 的"懒加载、降级"语义:
    - 构造时已建立一条 robust connection;失败由 create_mq_client 返回 None
    - channel 由调用方短期使用,发布/消费各自新建
    """

    def __init__(self, connection: Any, config: dict[str, Any]):
        self._connection = connection
        self._config = config

    @property
    def connection(self) -> Any:
        return self._connection

    @property
    def is_connected(self) -> bool:
        """判断底层连接是否仍处于打开状态."""
        try:
            return not self._connection.is_closed
        except Exception:
            return False

    @property
    def queue_component_detect(self) -> str:
        return self._config.get("queue_component_detect", "component.detect.queue")

    @property
    def prefetch_count(self) -> int:
        return int(self._config.get("prefetch_count", 4))

    @property
    def reconnect_max_attempts(self) -> int:
        return int(self._config.get("reconnect_max_attempts", 5))

    @property
    def reconnect_interval_sec(self) -> int:
        return int(self._config.get("reconnect_interval_sec", 5))

    async def close(self) -> None:
        """关闭底层连接(幂等)。"""
        try:
            if not self._connection.is_closed:
                await self._connection.close()
        except Exception as exc:
            logger.warning("[mq] 关闭连接时异常(%s)", exc)