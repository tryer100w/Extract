"""豆包 API 客户端构造.

承载:
- ``filter_chinese_chars``：移除中文字符的辅助函数（apply_mapping_entry 等场景共用）。
  实际定义在 ``app.services.component_match.filter_chinese_chars``，这里 re-export
  以保留旧 import 路径（``from app.services.doubao import filter_chinese_chars``）。
- ``DoubaoAPIError``：调用失败的统一异常类型。
- ``DoubaoAPIService``：持有 sync ``OpenAI`` / optional ``AsyncOpenAI`` 客户端，
  以及把 ``app.services.doubao.service`` 中的模块级函数薄包装为实例方法
  （``extract_components_*`` / ``fill_mapping_details``），保证类一旦定义完成
  就具备全部对外 API，不再依赖 ``app.services.doubao.__init__`` 的导入顺序。

注意：
- 客户端行为（含 httpx 代理、超时、verify=False）原样迁移，未做任何安全策略变更。
- ``fill_mapping_details`` 业务上属于元件匹配领域，但仍作为实例方法挂在
  ``DoubaoAPIService`` 上以保持向后兼容；其实现延迟从
  ``app.services.component.mapping_fill`` 导入，避免循环依赖。
"""
from __future__ import annotations

import ssl
from typing import Optional

import httpx
from openai import AsyncOpenAI, OpenAI

from app.core.logger import get_logger

# 委托：filter_chinese_chars 是 component_match 模块公共契约的一部分，
# 业务上属于元件匹配领域，本模块 re-export 以便 ``from app.services.doubao
# import filter_chinese_chars`` 这种旧路径继续工作。
from app.services.component.mapping_fill import filter_chinese_chars  # noqa: F401  (re-export)
from .service import (
    extract_components_batch,
    extract_components_from_image,
    extract_components_from_image_async,
    extract_components_multi_slot,
    extract_components_multi_slot_async,
)

logger = get_logger(__name__)


class DoubaoAPIError(Exception):
    """豆包 API 调用失败时抛出."""
    pass


class DoubaoAPIService:
    """调用豆包 Seed 1.6 视觉 API 提取元件信息的服务."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://ark.cn-beijing.volces.com/api/v3",
        use_async: bool = False,
    ):
        """初始化豆包 API service.

        Args:
            api_key: 豆包 API 密钥.
            base_url: 豆包 API 基础 URL.
            use_async: 是否同时构造异步客户端（AsyncOpenAI + httpx.AsyncClient）。
                同步客户端始终构造（保留向后兼容）；异步客户端供路由层
                `await *_async(...)` 入口使用。
        """
        self.api_key = api_key
        self.base_url = base_url
        ssl._create_default_https_context = ssl._create_unverified_context
        # 同步客户端始终保留，pipeline_service / mq_consumer / 后台 BackgroundTasks
        # 等同步调用方仍走 self.client.responses.create
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=httpx.Client(
                proxy="http://58.220.95.32:80",
                timeout=httpx.Timeout(300.0, read=300.0),
                verify=False,
            ),
        )
        self.async_client: Optional[AsyncOpenAI] = None
        if use_async:
            self.async_client = AsyncOpenAI(
                base_url=base_url,
                api_key=api_key,
                http_client=httpx.AsyncClient(
                    proxy="http://58.220.95.32:80",
                    timeout=httpx.Timeout(300.0, read=300.0),
                    verify=False,
                ),
            )


# =====================================================================
# 实例方法薄包装
# =====================================================================
# 将 ``app.services.doubao.service`` 模块级函数挂载为 ``DoubaoAPIService`` 的
# 实例方法，确保类一旦定义完成即具备全部对外 API，调用方零改动即可从
# ``service.extract_components_*(client, ...)`` 切到
# ``api_service.extract_components_*(...)``。
#
# 这些方法在类定义之后立即绑定，不再依赖 ``app.services.doubao.__init__``
# 的导入顺序（旧实现使用 ``_ensure_instance_methods()`` 在 __init__ 末尾
# monkey-patch，存在顺序敏感问题）。

async def _extract_components_from_image_async(
    self,
    image_path,
    component_mapping=None,
    use_keys_only=False,
    matched_keys=None,
    extra_hint="",
    jobs_style="白底黑字",
):
    if self.async_client is None:
        raise RuntimeError(
            "DoubaoAPIService.async_client 未构造，请传入 use_async=True 创建实例。"
        )
    return await extract_components_from_image_async(
        self.async_client,
        image_path,
        component_mapping=component_mapping,
        use_keys_only=use_keys_only,
        matched_keys=matched_keys,
        extra_hint=extra_hint,
        jobs_style=jobs_style,
    )


def _extract_components_from_image(
    self,
    image_path,
    component_mapping=None,
    use_keys_only=False,
    matched_keys=None,
    extra_hint="",
    jobs_style="白底黑字",
):
    return extract_components_from_image(
        self.client,
        image_path,
        component_mapping=component_mapping,
        use_keys_only=use_keys_only,
        matched_keys=matched_keys,
        extra_hint=extra_hint,
        jobs_style=jobs_style,
    )


def _extract_components_multi_slot(
    self,
    image_paths,
    slot_ids,
    component_mapping=None,
    max_images_per_request=2,
    jobs_style="白底黑字",
):
    return extract_components_multi_slot(
        self.client,
        image_paths,
        slot_ids,
        component_mapping=component_mapping,
        max_images_per_request=max_images_per_request,
        jobs_style=jobs_style,
    )


async def _extract_components_multi_slot_async(
    self,
    image_paths,
    slot_ids,
    component_mapping=None,
    max_images_per_request=2,
    jobs_style="白底黑字",
):
    return await extract_components_multi_slot_async(
        self,
        image_paths,
        slot_ids,
        component_mapping=component_mapping,
        max_images_per_request=max_images_per_request,
        jobs_style=jobs_style,
    )


def _extract_components_batch(
    self,
    image_paths,
    component_mapping=None,
    delay_ms=0,
    max_workers=2,
    jobs_style="白底黑字",
):
    return extract_components_batch(
        self,
        image_paths,
        component_mapping=component_mapping,
        delay_ms=delay_ms,
        max_workers=max_workers,
        jobs_style=jobs_style,
    )


def _fill_mapping_details(
    self,
    results,
    component_mapping,
):
    """薄包装到 ``component_match.fill_mapping_details``（实例方法兼容层）."""
    # 延迟导入避免循环依赖：mapping_fill 业务上属元件匹配领域，本模块
    # 通过实例方法保持向后兼容。
    from app.services.component.mapping_fill import fill_mapping_details

    return fill_mapping_details(results, component_mapping)


DoubaoAPIService.extract_components_from_image_async = _extract_components_from_image_async
DoubaoAPIService.extract_components_from_image = _extract_components_from_image
DoubaoAPIService.extract_components_multi_slot = _extract_components_multi_slot
DoubaoAPIService.extract_components_multi_slot_async = _extract_components_multi_slot_async
DoubaoAPIService.extract_components_batch = _extract_components_batch
DoubaoAPIService.fill_mapping_details = _fill_mapping_details