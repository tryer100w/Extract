"""豆包 Seed 1.6 视觉 API 客户端（2026-08 重构后子包）.

子模块:
- client:     DoubaoAPIService 类（OpenAI / AsyncOpenAI 双 client）+ 异常 + 文本过滤
              以及把 ``service`` 中的模块级函数薄包装为实例方法（类定义完成即挂载）
- prompts:    prompt 构造（build_prompt_with_keys_only / build_prompt_full /
              build_style_disambiguation_rule / build_slot_annotation_rule / normalize_match_key）
- post_process: 后处理校验（post_validate_matches / resolve_style_variant /
              pick_style_candidate_from_list / extract_style_keywords）
- service:    公开 API（extract_components_* 同步/异步 + create_doubao_service）

外部推荐用法::

    from app.services.doubao import (
        DoubaoAPIService, DoubaoAPIError, create_doubao_service, filter_chinese_chars,
    )
    from app.services.doubao.service import extract_components_from_image

注意：``fill_mapping_details`` 业务上属于元件匹配领域，已搬到
``app.services.component.fill_mapping_details``；旧路径通过 shim 仍可工作。
它仍作为实例方法挂在 ``DoubaoAPIService`` 上以保持向后兼容。
"""
from __future__ import annotations

from .client import DoubaoAPIError, DoubaoAPIService, filter_chinese_chars
from .service import create_doubao_service

__all__ = [
    # 异常
    "DoubaoAPIError",
    # 客户端
    "DoubaoAPIService",
    "filter_chinese_chars",
    # 公开 API
    "create_doubao_service",
]
