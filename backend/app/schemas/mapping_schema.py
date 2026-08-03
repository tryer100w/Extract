"""元件映射相关的 Pydantic 模型."""
from typing import Optional

from pydantic import BaseModel


class MappingItem(BaseModel):
    id: str
    text_info: str
    feature: str
    line1: str
    line2: str
    line3: str
    line4: str


class MappingItemCreate(BaseModel):
    text_info: str
    feature: str = ""
    line1: str = ""
    line2: str = ""
    line3: str = ""
    line4: str = ""


class MappingItemUpdate(BaseModel):
    text_info: Optional[str] = None
    feature: Optional[str] = None
    line1: Optional[str] = None
    line2: Optional[str] = None
    line3: Optional[str] = None
    line4: Optional[str] = None
