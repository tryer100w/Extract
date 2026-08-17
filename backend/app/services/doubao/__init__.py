"""豆包 Seed 1.6 视觉 API 客户端（2026-08 重构后子包）.

子模块:
- client:     DoubaoAPIService 类（OpenAI / AsyncOpenAI 双 client）+ 异常 + 文本过滤
- prompts:    prompt 构造（build_prompt_with_keys_only / build_prompt_full /
              build_style_disambiguation_rule / build_slot_annotation_rule / normalize_match_key）
- post_process: 后处理校验（post_validate_matches / resolve_style_variant /
              pick_style_candidate_from_list / extract_style_keywords）
- service:    公开 API（extract_components_* 同步/异步 + create_doubao_service）

外部推荐用法::

    from app.services.doubao import (
        DoubaoAPIService, create_doubao_service,
    )

注意：``fill_mapping_details`` 业务上属于元件匹配领域，已搬到
``app.services.component_match.fill_mapping_details``；旧路径
``from app.services.doubao_api_service import fill_mapping_details``
通过 shim 仍可工作，但**不再**作为豆包 API 客户端的成员。
"""
from __future__ import annotations

from .client import DoubaoAPIError, DoubaoAPIService, filter_chinese_chars
from .service import (
    create_doubao_service,
    extract_components_batch,
    extract_components_from_image,
    extract_components_from_image_async,
    extract_components_multi_slot,
    extract_components_multi_slot_async,
)


# ---- 把模块函数挂到 DoubaoAPIService 类上作为实例方法薄包装 ----
# 在 __init__ 末尾挂载，保证 ``from app.services.doubao import DoubaoAPIService``
# 走完后该类即拥有所有实例方法（无论后续实例化从新路径还是旧路径 shim）。
# 旧路径 ``from app.services.doubao_api_service import DoubaoAPIService`` 通过
# shim 再 import 本子包触发同样的挂载，保证两条路径等价。
def _ensure_instance_methods() -> None:
    """惰性挂载实例方法.

    提取公共实现到独立函数，避免在 __init__ 顶层产生大量闭包；
    调用一次即生效。
    """
    # 避免循环 import：fill_mapping_details 业务上属元件匹配领域，
    # 在挂载时才延迟导入。
    from app.services.component_match import fill_mapping_details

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
        return fill_mapping_details(results, component_mapping)

    DoubaoAPIService.extract_components_from_image_async = _extract_components_from_image_async
    DoubaoAPIService.extract_components_from_image = _extract_components_from_image
    DoubaoAPIService.extract_components_multi_slot = _extract_components_multi_slot
    DoubaoAPIService.extract_components_multi_slot_async = _extract_components_multi_slot_async
    DoubaoAPIService.extract_components_batch = _extract_components_batch
    DoubaoAPIService.fill_mapping_details = _fill_mapping_details


_ensure_instance_methods()

__all__ = [
    # 异常
    "DoubaoAPIError",
    # 客户端
    "DoubaoAPIService",
    "filter_chinese_chars",
    # 公开 API
    "create_doubao_service",
    "extract_components_batch",
    "extract_components_from_image",
    "extract_components_from_image_async",
    "extract_components_multi_slot",
    "extract_components_multi_slot_async",
]