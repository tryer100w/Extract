"""元件映射表服务 - 封装映射表在 PostgreSQL 中的读写业务逻辑."""
from __future__ import annotations

import asyncio
import json
from typing import Dict, List, Optional

from sqlalchemy.exc import IntegrityError

from app.core.logger import get_logger
from app.schemas.mapping_schema import (
    MappingItem,
    MappingItemCreate,
    MappingItemUpdate,
)
from app.core.exceptions import BadRequestError, NotFoundError
from app.repositories import mapping_repository

logger = get_logger(__name__)

# Redis 缓存键与 TTL（TTL 兜底，防止失效失败导致缓存长期陈旧）
_CACHE_KEY = "cabinet_extra:component_mappings:v1"
_CACHE_TTL = 3600


def _load_from_cache(ctx) -> Optional[Dict[str, Dict[str, str]]]:
    """从 Redis 缓存读取全量映射, 缓存未命中或异常时返回 None（异常仅记日志, 绝不抛出）."""
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return None
        raw = redis_client.get(_CACHE_KEY)
        if raw is None:
            return None
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning(f"Mapping Failed to load component mapping from Redis cache: {exc}")
        return None


def _store_to_cache(ctx, mapping: Dict[str, Dict[str, str]]) -> None:
    """回填全量映射到 Redis 缓存, 异常仅记日志, 绝不抛出."""
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return
        redis_client.setex(_CACHE_KEY, _CACHE_TTL, json.dumps(mapping, ensure_ascii=False))
    except Exception as exc:
        logger.warning(f"Mapping 回填 Redis 缓存失败: {exc}")


def _invalidate_cache(ctx) -> None:
    """删除 Redis 缓存键（写后失效）, 异常仅记日志, 删除失败将由 TTL 兜底."""
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return
        redis_client.delete(_CACHE_KEY)
    except Exception as exc:
        logger.warning(f"Mapping 删除 Redis 缓存失败, 将由TTL兜底: {exc}")


def update_mapping_cache_row(ctx, mapping_id: int, mapping_row: dict) -> bool:
    """在 Redis 全量映射缓存中精确替换某一行, 保留原 TTL.

    用于"覆盖元件映射表"流程: 审核保存并 UPDATE component_mappings 后, 不删除整张
    _CACHE_KEY 缓存 (避免下一次 load_component_mapping 重新全量回查 PostgreSQL),
    仅按 text_info 键定位该 mapping_id 对应的那一行, 在原地更新 line1-4 / id.

    行为约定:
      - Redis 客户端不可用 / 缓存键不存在: 直接返回 False, 不抛异常.
      - 缓存中没有 text_info 这一行 (缓存尚未回填或键错了): 直接返回 False.
      - 用 TTL 命令读出剩余秒数, 写回时保留 TTL; 若 TTL == -1 (永不过期) 用 _CACHE_TTL.

    Args:
        ctx: AppContext
        mapping_id: 行 id (写入 mapping_row['id'])
        mapping_row: mapping_repository.update 返回的 dict, 含 text_info / line1-4

    Returns:
        bool: True 表示已成功原地替换; False 表示 Redis 不可用 / 缓存未命中.
    """
    try:
        redis_client = ctx.redis
        if redis_client is None:
            return False
        raw = redis_client.get(_CACHE_KEY)
        if raw is None:
            return False
        try:
            data = json.loads(raw)
        except Exception as parse_exc:
            logger.warning(
                f"Mapping 解析全量缓存失败, 跳过单行更新: {parse_exc}"
            )
            return False
        if not isinstance(data, dict):
            return False

        text_info = str(mapping_row.get("text_info") or "").strip()
        if not text_info:
            return False
        if text_info not in data:
            # 缓存中没有该行 (可能缓存为空或键不匹配); 不写 Redis, 等待下次 load 自然回填
            return False

        # 取出原 TTL 以便原地保留
        try:
            ttl = redis_client.ttl(_CACHE_KEY)
        except Exception:
            ttl = _CACHE_TTL
        if not isinstance(ttl, int) or ttl <= 0:
            ttl = _CACHE_TTL

        # 整体替换该行, 字段顺序: id / text_info / line1-4 (与 _load_from_db / get_by_id 一致)
        data[text_info] = {
            "id": int(mapping_id),
            "text_info": text_info,
            "line1": mapping_row.get("line1") or "",
            "line2": mapping_row.get("line2") or "",
            "line3": mapping_row.get("line3") or "",
            "line4": mapping_row.get("line4") or "",
        }
        redis_client.setex(_CACHE_KEY, ttl, json.dumps(data, ensure_ascii=False))
        return True
    except Exception as exc:
        logger.warning(f"Mapping 单行更新 Redis 缓存失败: {exc}")
        return False


def _load_from_db(ctx) -> Dict[str, Dict[str, str]]:
    """从 PostgreSQL 加载全部元件映射表（不含缓存逻辑）."""
    try:
        with ctx.session() as session:
            mapping = mapping_repository.load_all(session)
    except Exception as exc:
        logger.error(f"Mapping Failed to load component mapping from DB: {exc}")
        return {}
    return mapping


def load_component_mapping(ctx) -> Dict[str, Dict[str, str]]:
    """加载全部元件映射表（cache-aside: 先读 Redis 缓存, 未命中则查 PostgreSQL 并回填）.

    返回结构: {text_info: {"text_info": ..., "line1": ..., "line2": ..., "line3": ..., "line4": ...}}
    与历史文件加载的返回结构保持一致, 供 doubao/job 等服务使用.
    """
    mapping = _load_from_cache(ctx)
    if mapping is not None:
        logger.info(f"Mapping Loaded {len(mapping)} items from Redis cache")
        return mapping

    mapping = _load_from_db(ctx)
    if mapping:
        _store_to_cache(ctx, mapping)
        logger.info(f"Mapping Loaded {len(mapping)} items from DB")
    return mapping


def list_mappings(ctx, keyword: Optional[str] = None) -> List[MappingItem]:
    """列出映射表（支持关键字搜索，匹配 text_info/line1-4）."""
    with ctx.session() as session:
        rows = mapping_repository.list_mappings(session, keyword=keyword)

    return [
        MappingItem(
            id=str(row["id"]),
            text_info=row["text_info"],
            line1=row["line1"] or "",
            line2=row["line2"] or "",
            line3=row["line3"] or "",
            line4=row["line4"] or "",
        )
        for row in rows
    ]


def create_mapping_item(ctx, item: MappingItemCreate) -> MappingItem:
    """添加新的映射项."""
    text_info = (item.text_info or "").strip()
    if not text_info:
        raise BadRequestError(message="文字信息不能为空")

    with ctx.session() as session:
        if mapping_repository.get_by_text(session, text_info):
            raise BadRequestError(message="该文字信息已存在")
        try:
            row = mapping_repository.create(
                session,
                text_info,
                item.line1,
                item.line2,
                item.line3,
                item.line4,
            )
            session.commit()
        except IntegrityError:
            session.rollback()
            raise BadRequestError(message="该文字信息已存在")

    _invalidate_cache(ctx)
    return MappingItem(
        id=str(row["id"]),
        text_info=text_info,
        line1=row["line1"] or "",
        line2=row["line2"] or "",
        line3=row["line3"] or "",
        line4=row["line4"] or "",
    )


def update_mapping_item(ctx, item_id: str, item: MappingItemUpdate) -> MappingItem:
    """更新映射项."""
    try:
        numeric_id = int(item_id)
    except (TypeError, ValueError):
        raise NotFoundError(message="映射项不存在")

    with ctx.session() as session:
        # 更新前先取完整行，供部分字段更新时保留数据库原值
        row = mapping_repository.get_by_id(session, numeric_id)
        if not row:
            raise NotFoundError(message="映射项不存在")

        new_text_info = item.text_info if item.text_info is not None else row["text_info"]
        if item.text_info is not None and item.text_info.strip() != row["text_info"]:
            existing = mapping_repository.get_by_text(session, item.text_info)
            if existing and existing["id"] != numeric_id:
                raise BadRequestError(message="该文字信息已存在")

        updated = mapping_repository.update(
            session,
            numeric_id,
            new_text_info,
            item.line1 if item.line1 is not None else row["line1"],
            item.line2 if item.line2 is not None else row["line2"],
            item.line3 if item.line3 is not None else row["line3"],
            item.line4 if item.line4 is not None else row["line4"],
        )
        session.commit()

    _invalidate_cache(ctx)
    return MappingItem(
        id=str(updated["id"]),
        text_info=updated["text_info"],
        line1=updated["line1"] or "",
        line2=updated["line2"] or "",
        line3=updated["line3"] or "",
        line4=updated["line4"] or "",
    )


def delete_mapping_item(ctx, item_id: str) -> None:
    """删除映射项."""
    try:
        numeric_id = int(item_id)
    except (TypeError, ValueError):
        raise NotFoundError(message="映射项不存在")

    with ctx.session() as session:
        deleted = mapping_repository.delete(session, numeric_id)
        if not deleted:
            raise NotFoundError(message="映射项不存在")
        session.commit()

    _invalidate_cache(ctx)


# ---------------------------------------------------------------------------
# 异步包装层（HTTP 路由使用，后台调用方保持同步调用不变）
# ---------------------------------------------------------------------------
# 路由入口已经在 event loop 中，需通过 asyncio.to_thread 让出事件循环，
# 避免同步 DB + 同步 Redis 阻塞同 worker 内的其它请求。同步函数本体不变，
# 只是额外暴露 *_async 入口让 routers 直接 await。

async def list_mappings_async(ctx, keyword: Optional[str] = None) -> List[MappingItem]:
    return await asyncio.to_thread(list_mappings, ctx, keyword)


async def create_mapping_item_async(ctx, item: MappingItemCreate) -> MappingItem:
    return await asyncio.to_thread(create_mapping_item, ctx, item)


async def update_mapping_item_async(
    ctx, item_id: str, item: MappingItemUpdate
) -> MappingItem:
    return await asyncio.to_thread(update_mapping_item, ctx, item_id, item)


async def delete_mapping_item_async(ctx, item_id: str) -> None:
    return await asyncio.to_thread(delete_mapping_item, ctx, item_id)


async def update_mapping_cache_row_async(
    ctx, mapping_id: int, mapping_row: dict
) -> bool:
    """update_mapping_cache_row 的异步包装（路由或后台调用方使用）."""
    return await asyncio.to_thread(
        update_mapping_cache_row, ctx, mapping_id, mapping_row
    )
