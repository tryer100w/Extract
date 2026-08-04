"""元件映射 Repository - 基于 SQLAlchemy ORM 的纯数据访问层.

只做数据库操作，不做业务校验、不抛业务异常、不访问 ctx。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models.orm import ComponentMapping


def _to_mapping_dict(obj: ComponentMapping) -> dict[str, Any]:
    """将 ORM 对象转换为映射行字典（含 id）."""
    return {
        "id": obj.id,
        "text_info": obj.text_info,
        "line1": obj.line1 or "",
        "line2": obj.line2 or "",
        "line3": obj.line3 or "",
        "line4": obj.line4 or "",
    }


def load_all(session: Session) -> dict[str, dict[str, str]]:
    """按 id 升序加载全部映射，返回 {text_info: {"text_info": ..., "line1": ...}}."""
    stmt = select(ComponentMapping).order_by(ComponentMapping.id)
    mapping: dict[str, dict[str, str]] = {}
    for obj in session.execute(stmt).scalars():
        row = _to_mapping_dict(obj)
        mapping[row["text_info"]] = row
    return mapping


def list_mappings(session: Session, keyword: str | None = None) -> list[dict[str, Any]]:
    """列出映射（keyword 时对 text_info/line1-4 做 ILIKE 模糊搜索）."""
    stmt = select(ComponentMapping).order_by(ComponentMapping.id)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            ComponentMapping.text_info.ilike(like)
            | ComponentMapping.line1.ilike(like)
            | ComponentMapping.line2.ilike(like)
            | ComponentMapping.line3.ilike(like)
            | ComponentMapping.line4.ilike(like)
        )
    return [_to_mapping_dict(obj) for obj in session.execute(stmt).scalars()]


def get_by_id(session: Session, item_id: int) -> dict[str, Any] | None:
    """按 id 查询映射项（含 id/text_info/line1-4），不存在返回 None."""
    obj = session.get(ComponentMapping, item_id)
    if obj is None:
        return None
    return _to_mapping_dict(obj)


def get_by_text(session: Session, text_info: str) -> dict[str, Any] | None:
    """按 text_info 查询映射项，不存在返回 None."""
    obj = session.execute(
        select(ComponentMapping).where(ComponentMapping.text_info == text_info)
    ).scalar_one_or_none()
    if obj is None:
        return None
    return _to_mapping_dict(obj)


def create(
    session: Session,
    text_info: str,
    line1: str,
    line2: str,
    line3: str,
    line4: str,
) -> dict[str, Any]:
    """插入映射项并返回含 id 的完整 dict."""
    now = dt.datetime.now()
    obj = ComponentMapping(
        text_info=text_info,
        line1="" if line1 is None else line1,
        line2="" if line2 is None else line2,
        line3="" if line3 is None else line3,
        line4="" if line4 is None else line4,
        created_at=now,
        updated_at=now,
    )
    session.add(obj)
    session.flush()
    return _to_mapping_dict(obj)


def update(
    session: Session,
    item_id: int,
    text_info: str,
    line1: str,
    line2: str,
    line3: str,
    line4: str,
) -> dict[str, Any] | None:
    """更新映射项并返回更新后完整 dict，不存在返回 None."""
    obj = session.get(ComponentMapping, item_id)
    if obj is None:
        return None
    obj.text_info = text_info
    obj.line1 = "" if line1 is None else line1
    obj.line2 = "" if line2 is None else line2
    obj.line3 = "" if line3 is None else line3
    obj.line4 = "" if line4 is None else line4
    obj.updated_at = dt.datetime.now()
    session.flush()
    return _to_mapping_dict(obj)


def delete(session: Session, item_id: int) -> bool:
    """删除映射项，返回是否删除成功."""
    obj = session.get(ComponentMapping, item_id)
    if obj is None:
        return False
    session.delete(obj)
    session.flush()
    return True
