"""元件检测 API 服务工厂（私有）.

``_get_component_api_service``：根据配置创建元件检测 API 服务。
当前统一返回豆包 DoubaoAPIService（旧 minimax 已弃用）。

延迟 import ``app.services.doubao_api_service``（兼容 shim）：
- 旧路径 import shim 直接构造 DoubaoAPIService；
- 新路径 import ``app.services.doubao`` 子包后再构造。
"""
from __future__ import annotations

from typing import Any


def _get_component_api_service(config: dict, api_provider: str, use_async: bool = False) -> Any:
    """根据配置创建元件检测API服务。统一使用 doubao，minimax 已弃用.

    Args:
        config: 应用配置 dict.
        api_provider: API 提供方（统一返回 doubao）.
        use_async: 是否同时构造异步客户端（AsyncOpenAI + httpx.AsyncClient）.
            默认 False 保持向后兼容；调用方在事件循环内需要走
            `extract_components_from_image_async` / `extract_components_multi_slot_async`
            时需传 True.
    """
    # 优先新路径 import，失败时回退旧路径 shim（防御性，正常不会触发）
    try:
        from app.services.doubao import create_doubao_service
    except ImportError:
        from app.services.doubao_api_service import create_doubao_service
    return create_doubao_service(config, use_async=use_async)