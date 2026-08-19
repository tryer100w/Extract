"""消息队列（2026-08 重构后子包）.

子模块:
- consumer:  aio-pika 异步消费端（ComponentDetectConsumer + 私有模块常量）
- producer:  aio-pika 异步发布端（publish_component_detect + 私有 _new_task_id / _publish_with_retry）

外部推荐用法::

    from app.services.mq import ComponentDetectConsumer, publish_component_detect

旧路径 ``from app.services.mq_consumer / mq_producer import ...`` 已移除，请直接 import 本子包。
"""
from __future__ import annotations

from .consumer import ComponentDetectConsumer
from .producer import publish_component_detect

__all__ = [
    "ComponentDetectConsumer",
    "publish_component_detect",
]