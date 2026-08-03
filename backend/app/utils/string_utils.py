"""字符串相关工具函数."""
from __future__ import annotations


def sanitize_token(value: str, fallback: str = "unknown") -> str:
    """Sanitize a string token to safe characters."""
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in value.strip())
    cleaned = cleaned.strip("._")
    return cleaned or fallback
