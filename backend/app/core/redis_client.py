"""Redis 客户端工具模块.

用途:
    - 创建 Redis 客户端实例
    - 检测 Redis 连接是否可用
    - Redis 不可用时优雅降级（返回 None，由调用方决定回退直连数据库等方案）
"""
from typing import Any

from app.core.logger import get_logger

logger = get_logger(__name__)


def create_redis_client(config: dict[str, Any] | None = None):
    """创建 Redis 客户端并进行连接检测.

    参数:
        config: 可选字典，包含以下键：
            - enabled (bool): 是否启用 Redis，默认 True
            - host (str): Redis 主机地址，默认 127.0.0.1
            - port (int): Redis 端口，默认 6379
            - db (int): Redis 数据库编号，默认 0
            - password (str): Redis 密码，默认无

    返回:
        redis.Redis 客户端实例；Redis 不可用时返回 None（不抛异常）。
    """
    config = config or {}

    # 显式关闭 Redis 时直接返回 None
    if not config.get("enabled", True):
        logger.info("Redis 已在配置中禁用（enabled=False），跳过连接尝试")
        return None

    # redis 库未安装时降级处理
    try:
        import redis
    except ImportError:
        logger.warning("未安装 redis 库，Redis 功能不可用，将降级直连数据库")
        return None

    try:
        client = redis.Redis(
            host=config.get("host", "127.0.0.1"),
            port=int(config.get("port", 6379)),
            db=int(config.get("db", 0)),
            password=config.get("password") or None,
            socket_connect_timeout=1,
            socket_timeout=2,
            decode_responses=True,
        )
        # 通过 ping 校验连接是否可用
        client.ping()
        return client
    except Exception as exc:
        logger.warning("Redis 连接失败（%s），将降级直连数据库", exc)
        return None
