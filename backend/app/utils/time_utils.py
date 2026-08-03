"""时间相关工具函数."""
from __future__ import annotations

import datetime as dt


def now_iso() -> str:
    """Return current timestamp in ISO format."""
    return dt.datetime.now().isoformat(timespec="seconds")
