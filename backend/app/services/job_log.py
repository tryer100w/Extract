"""向后兼容 shim（2026-08 services 层重构）.

历史背景：原 114 行的 ``job_log.py`` 承载 ``Step`` 枚举 + ``add_job_log`` 函数 + LEVEL 常量。
重构后已搬到 ``app.services.jobs.log``，本 shim 重新导出。
"""
from __future__ import annotations

from app.services.jobs.log import (
    LEVEL_ERROR,
    LEVEL_INFO,
    LEVEL_WARNING,
    Step,
    add_job_log,
)

__all__ = ["Step", "add_job_log", "LEVEL_INFO", "LEVEL_WARNING", "LEVEL_ERROR"]