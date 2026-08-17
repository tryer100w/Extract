"""向后兼容 shim（2026-08 services 层重构）.

历史背景：原 165 行的 ``mq_producer.py`` 内含 ``publish_component_detect`` + 私有辅助；
重构后已搬到 ``app.services.mq.producer``，本 shim 重新导出。
"""
from __future__ import annotations

from app.services.mq.producer import publish_component_detect

__all__ = ["publish_component_detect"]