"""豆包 API 客户端构造.

承载:
- ``filter_chinese_chars``：移除中文字符的辅助函数（apply_mapping_entry 等场景共用）。
  实际定义在 ``app.services.component_match.filter_chinese_chars``，这里 re-export
  以保留旧 import 路径（``from app.services.doubao import filter_chinese_chars``）。
- ``DoubaoAPIError``：调用失败的统一异常类型。
- ``DoubaoAPIService``：持有 sync ``OpenAI`` / optional ``AsyncOpenAI`` 客户端。

注意：
- 客户端行为（含 httpx 代理、超时、verify=False）原样迁移，未做任何安全策略变更。
- ``fill_mapping_details`` 业务上属于元件匹配领域，已不在本模块；类内不再持有。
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
from app.services.component_match import filter_chinese_chars  # noqa: F401  (re-export)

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