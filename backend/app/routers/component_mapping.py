"""元件映射路由 - 仅负责 HTTP 层，调用 service 层处理业务逻辑.

所有路由入口都已是 `async def`，且内部对同步 service 的调用统一通过
`*_async` 包装（asyncio.to_thread），避免同步 DB + 同步 Redis 阻塞事件循环。
"""
from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Request

from app.core.logger import get_logger
from app.core.response import ok
from app.schemas.mapping_schema import (
    MappingItem,
    MappingItemCreate,
    MappingItemUpdate,
)
from app.services.component_mapping_service import (
    list_mappings_async,
    create_mapping_item_async,
    update_mapping_item_async,
    delete_mapping_item_async,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/component-mapping", tags=["component-mapping"])


@router.get(
    "",
    summary="获取元件映射表列表",
    response_description="返回元件映射项列表（支持关键字搜索）",
    responses={400: {"description": "请求参数错误"}},
)
async def list_mappings_endpoint(request: Request, keyword: Optional[str] = None):
    ctx = request.app.state.ctx
    items = await list_mappings_async(ctx, keyword)
    return ok(data=items)


@router.post(
    "",
    summary="添加元件映射项",
    response_description="成功添加元件映射项",
    responses={400: {"description": "请求参数错误（文字信息为空或已存在）"}},
)
async def create_mapping_endpoint(request: Request, item: MappingItemCreate):
    ctx = request.app.state.ctx
    result = await create_mapping_item_async(ctx, item)
    return ok(data=result)


@router.put(
    "/{item_id}",
    summary="更新元件映射项",
    response_description="成功更新元件映射项",
    responses={
        400: {"description": "请求参数错误"},
        404: {"description": "映射项不存在"},
    },
)
async def update_mapping_endpoint(request: Request, item_id: str, item: MappingItemUpdate):
    ctx = request.app.state.ctx
    result = await update_mapping_item_async(ctx, item_id, item)
    return ok(data=result)


@router.delete(
    "/{item_id}",
    summary="删除元件映射项",
    response_description="成功删除元件映射项",
    responses={404: {"description": "映射项不存在"}},
)
async def delete_mapping_endpoint(request: Request, item_id: str):
    ctx = request.app.state.ctx
    await delete_mapping_item_async(ctx, item_id)
    return ok(message="删除成功")