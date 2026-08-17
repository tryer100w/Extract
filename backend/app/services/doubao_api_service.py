"""向后兼容 shim（2026-08 services 层重构）.

历史背景：本文件原为 ~1600 行的"上帝类" ``DoubaoAPIService``，承担：
  1. 豆包 API 客户端（OpenAI / AsyncOpenAI 双 client + SSL/httpx 配置）
  2. prompt 构造（_build_prompt_* / _build_slot_annotation_rule）
  3. LLM 返回后处理（_post_validate_matches / _resolve_style_variant 等）
  4. 公开入口（extract_components_*）
  5. 元件映射填充（fill_mapping_details / _find_mapping_key / _apply_mapping_entry）

重构后：1-4 已拆到 ``app.services.doubao`` 子包；
5 已归位到 ``app.services.component_match``（业务上属元件匹配领域，
   原放在豆包 API 客户端是职责越界）。

为保证存量调用方 ``from app.services.doubao_api_service import ...``
继续工作，本 shim 重新导出：

  - ``DoubaoAPIService``  —— 来自 ``app.services.doubao.client``。
    实例方法（extract_components_* / fill_mapping_details）由
    ``app.services.doubao`` 子包 ``__init__`` 末尾挂载，shim import 该子包时
    自动触发，保证两条路径等价。
  - ``create_doubao_service`` —— 来自 ``app.services.doubao.service``。
  - ``DoubaoAPIError`` —— 异常类型。
  - ``fill_mapping_details`` —— 从 ``app.services.component_match`` 转出。

不再作为本模块的成员：
  - ``_filter_chinese_chars`` / ``filter_chinese_chars``
    —— 来自 ``app.services.component_match.filter_chinese_chars``。
  - ``_build_prompt_*`` / ``_post_validate_matches`` 等私有方法
    —— 已搬到 ``app.services.doubao.prompts`` 与 ``app.services.doubao.post_process``。
"""
from __future__ import annotations

# 客户端与异常
from app.services.doubao.client import (
    DoubaoAPIError,
    DoubaoAPIService,
    filter_chinese_chars,
)

# 公开入口（模块函数）+ 工厂
from app.services.doubao.service import (
    create_doubao_service,
    extract_components_batch,
    extract_components_from_image,
    extract_components_from_image_async,
    extract_components_multi_slot,
    extract_components_multi_slot_async,
)

# 元件映射填充（业务上属元件匹配领域）
from app.services.component_match import (
    apply_mapping_entry,
    fill_mapping_details,
    find_mapping_key,
)


# ---- 兼容：原 _filter_chinese_chars 旧名（带下划线）----
_filter_chinese_chars = filter_chinese_chars


__all__ = [
    # 客户端 / 异常
    "DoubaoAPIService",
    "DoubaoAPIError",
    # 公开 API（模块函数）
    "create_doubao_service",
    "extract_components_batch",
    "extract_components_from_image",
    "extract_components_from_image_async",
    "extract_components_multi_slot",
    "extract_components_multi_slot_async",
    # 元件映射填充（业务上属元件匹配领域）
    "fill_mapping_details",
    "find_mapping_key",
    "apply_mapping_entry",
    # 兼容旧名
    "filter_chinese_chars",
    "_filter_chinese_chars",
]