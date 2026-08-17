"""向后兼容 shim（2026-08 services 层重构）.

历史背景：原 530 行的 ``mq_consumer.py`` 内含 ``ComponentDetectConsumer`` + 模块常量；
重构后已搬到 ``app.services.mq.consumer``，本 shim 重新导出。
"""
from __future__ import annotations

from app.services.mq.consumer import ComponentDetectConsumer

__all__ = ["ComponentDetectConsumer"]