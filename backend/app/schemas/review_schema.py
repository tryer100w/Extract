"""审核保存 Pydantic 模型.

对应 routers/jobs.py 中的两个审核保存接口:

- POST /api/jobs/{job_id}/slot-review      (save_slot_review, 已并入 roi_schema)
- POST /api/jobs/{job_id}/component-review (save_component_review,本文件)

公开用法::

    from app.schemas.review_schema import (
        SaveComponentReviewRequest,
        SaveComponentReviewResponse,
    )
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class SaveComponentReviewRequest(BaseModel):
    """POST /api/jobs/{job_id}/component-review 请求体.

    字段:
      - rois: 用户编辑后的 rois/slots/components 完整结构(必填,可空列表)
      - overwrite_mapping: 是否把编辑后的 line1-line4 覆盖到 component_mappings,
        默认 False。
      - target_mapping_keys: 白名单, 仅对这些 mapping key 做覆盖。
        None 表示不限制;列表可包含 mapping text_info 或
        ``__comp__:<roi>:<slot>:<comp>`` 位置标记。

    与 routers/jobs.py 旧实现的兼容点:
      - ``target_mapping_keys`` 非 list 时旧逻辑会回退为 None,
        这里同样在校验器中处理(避免 422)。
      - ``overwrite_mapping`` 强制转 bool, 避免前端误传 0/1/"false" 字符串。
    """
    rois: list[dict[str, Any]] = Field(default_factory=list)
    overwrite_mapping: bool = False
    # 显式放宽到 Any: 让 validator 统一处理 None/str/非 list 情况。
    # Pydantic v2 在 Optional[list[str]] 上会先按类型校验拒绝非 list,
    # 自定义 validator 不会被触发, 导致前端传 "target_mapping_keys": "abc"
    # 时直接 422 而不是走我们的降级逻辑。
    target_mapping_keys: Any = None

    @field_validator("overwrite_mapping", mode="before")
    @classmethod
    def _coerce_overwrite_mapping(cls, v: Any) -> bool:
        """把 0/1/字符串 等统一转 bool.

        兼容前端可能用 ``<el-checkbox :model-value="...">`` 默认绑到数字 / 字符串的情况。
        """
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        if isinstance(v, str):
            return v.strip().lower() in {"1", "true", "yes", "on"}
        return bool(v)

    @field_validator("target_mapping_keys", mode="before")
    @classmethod
    def _coerce_target_keys(cls, v: Any) -> Optional[list[str]]:
        """非 list 视为未传(None); 空列表保持原样; list 内元素统一转 str."""
        if v is None:
            return None
        if isinstance(v, list):
            return [str(x) for x in v if x is not None]
        # 字符串 / dict / 数字 等任何其他类型都视为未传,避免 422
        return None


class SaveComponentReviewResponse(BaseModel):
    """save_component_review 响应.

    与 jobs.service.save_component_review 返回结构对齐::

        {
            "status": "ok",
            "job_id": ...,
            "corrected_path": "<绝对路径>",
            "overwrite_mapping": true/false,
            "overwritten_mapping_keys": [...],
            "overwritten_mapping_count": 0,
        }
    """
    status: str = "ok"
    job_id: str
    corrected_path: str
    overwrite_mapping: bool = False
    overwritten_mapping_keys: list[str] = Field(default_factory=list)
    overwritten_mapping_count: int = 0


__all__ = [
    "SaveComponentReviewRequest",
    "SaveComponentReviewResponse",
]