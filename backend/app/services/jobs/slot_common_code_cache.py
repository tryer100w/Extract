"""公共仓号 (slot_common_code) 在 Redis 中的存取.

DB 路径下, component_detections 表按 detection 平铺, 没有 slot 级公共仓号列;
但 component_summary.json (以及流水线落库时新写入的 corrected json) 里有。
为兼容 DB 读取路径, 把每个 job 的 slot_common_code 额外写到 Redis,
DB 读取时优先从 Redis 取, 没有则降级为频次推断。

Redis 不可用时所有方法都静默返回, 不影响主流程。
"""
from __future__ import annotations

import json
from typing import Optional

from app.core.context import AppContext
from app.core.logger import get_logger

logger = get_logger(__name__)


def _key(job_id: str) -> str:
    return f"slot_common_codes:{job_id}"


def _safe_redis(ctx: AppContext):
    """获取 redis 客户端, 不可用时返回 None. 不抛异常."""
    try:
        return ctx.redis
    except Exception as exc:
        logger.warning("redis 不可用, slot_common_code 缓存降级: %s", exc)
        return None


def put_slot_common_code(ctx: AppContext, job_id: str, slot_id: str, slot_common_code: str) -> None:
    """写入某个 slot 的公共仓号到 Redis."""
    if not slot_common_code:
        return
    r = _safe_redis(ctx)
    if r is None:
        return
    try:
        key = _key(job_id)
        # 用 hash: field=slot_id, value=slot_common_code
        r.hset(key, slot_id, slot_common_code)
        # 30 天过期, 防止历史 job 长期占内存
        r.expire(key, 60 * 60 * 24 * 30)
    except Exception as exc:
        logger.warning("redis 写入 slot_common_code 失败: %s", exc)


def put_slot_common_code_bulk(ctx: AppContext, job_id: str, mapping: dict[str, str]) -> None:
    """批量写入. mapping = {slot_id: slot_common_code}."""
    if not mapping:
        return
    r = _safe_redis(ctx)
    if r is None:
        return
    try:
        key = _key(job_id)
        # 过滤空值
        payload = {k: v for k, v in mapping.items() if v}
        if payload:
            r.hset(key, mapping=payload)
            r.expire(key, 60 * 60 * 24 * 30)
    except Exception as exc:
        logger.warning("redis 批量写入 slot_common_code 失败: %s", exc)


def get_slot_common_code(ctx: AppContext, job_id: str, slot_id: str) -> Optional[str]:
    """读取某个 slot 的公共仓号, 没有则返回 None."""
    r = _safe_redis(ctx)
    if r is None:
        return None
    try:
        v = r.hget(_key(job_id), slot_id)
        if v is None:
            return None
        return str(v).strip() or None
    except Exception as exc:
        logger.warning("redis 读取 slot_common_code 失败: %s", exc)
        return None


def get_all_slot_common_codes(ctx: AppContext, job_id: str) -> dict[str, str]:
    """读取一个 job 全部 slot 的公共仓号. 不可用时返回 {}."""
    r = _safe_redis(ctx)
    if r is None:
        return {}
    try:
        raw = r.hgetall(_key(job_id))
        return {str(k): str(v).strip() for k, v in (raw or {}).items() if str(v).strip()}
    except Exception as exc:
        logger.warning("redis 批量读取 slot_common_code 失败: %s", exc)
        return {}
