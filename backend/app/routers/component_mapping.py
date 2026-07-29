"""元件映射路由."""
import os
import re
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter
from pydantic import BaseModel

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.logger import get_logger
from app.core.response import ok

logger = get_logger(__name__)

router = APIRouter(prefix="/api/component-mapping", tags=["component-mapping"])

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent
MAPPING_FILE_PATH = os.getenv("COMPONENT_MAPPING_PATH", str(BASE_DIR / "config" / "元件映射表.md"))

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

_mapping_cache = {}
_cache_timestamp = 0

def _load_mapping():
    global _mapping_cache, _cache_timestamp
    mapping_path = Path(MAPPING_FILE_PATH)
    logger.info(f"Mapping Loading mapping from: {mapping_path}, exists={mapping_path.exists()}")
    
    if not mapping_path.exists():
        return {}
    
    if mapping_path.stat().st_mtime <= _cache_timestamp:
        return _mapping_cache
    
    text = mapping_path.read_text(encoding="utf-8")
    mapping = {}
    current_section = "其他"
    current_id = ""
    current_item = {
        "text_info": "",
        "feature": "",
        "line1": "",
        "line2": "",
        "line3": "",
        "line4": ""
    }
    
    for line in text.splitlines():
        line_stripped = line.strip()
        
        section_match = re.match(r"^##\s*.+\、(.+)$", line_stripped)
        if not section_match:
            section_match = re.match(r"^##\s+(.+)$", line_stripped)
        if section_match:
            if current_id and current_item["text_info"]:
                mapping[current_id] = current_item.copy()
            current_section = section_match.group(1).strip()
            current_id = ""
            current_item = {
                "text_info": "",
                "feature": "",
                "line1": "",
                "line2": "",
                "line3": "",
                "line4": ""
            }
            continue
        
        item_match = re.match(r"^###\s*\d+\\?\.\s+(.+)$", line_stripped)
        if item_match:
            if current_id and current_item["text_info"]:
                mapping[current_id] = current_item.copy()
            current_id = item_match.group(1).strip()
            current_item = {
                "text_info": item_match.group(1).strip(),
                "feature": "",
                "line1": "",
                "line2": "",
                "line3": "",
                "line4": ""
            }
            continue
        
        feature_match = re.match(r"^[•*\-+]\s*特征[：:]\s*(.+)$", line_stripped)
        if feature_match:
            current_item["feature"] = feature_match.group(1).strip()
            continue
        
        line1_match = re.match(r"^[•*\-+]\s*Line1[：:]\s*(.+)$", line_stripped)
        if line1_match:
            current_item["line1"] = line1_match.group(1).strip()
            continue
        
        line2_match = re.match(r"^[•*\-+]\s*Line2[：:]\s*(.+)$", line_stripped)
        if line2_match:
            current_item["line2"] = line2_match.group(1).strip()
            continue
        
        line3_match = re.match(r"^[•*\-+]\s*Line3[：:]\s*(.+)$", line_stripped)
        if line3_match:
            current_item["line3"] = line3_match.group(1).strip()
            continue
        
        line4_match = re.match(r"^[•*\-+]\s*Line4[：:]\s*(.+)$", line_stripped)
        if line4_match:
            current_item["line4"] = line4_match.group(1).strip()
            continue
        
        
    
    if current_id and current_item["text_info"]:
        mapping[current_id] = current_item.copy()
    
    _mapping_cache = mapping
    _cache_timestamp = mapping_path.stat().st_mtime
    logger.info(f"Mapping Loaded {len(mapping)} items")
    return mapping

def _save_mapping(mapping):
    mapping_path = Path(MAPPING_FILE_PATH)
    lines = ["# 电气元件工牌映射表", ""]
    
    default_sections = ["开关类", "漏电表、电子表", "指示灯", "其他"]
    
    section_items = {sec: [] for sec in default_sections}
    
    for key, item in mapping.items():
        section_items["其他"].append((key, item))
    
    for section_name in default_sections:
        items = section_items.get(section_name, [])
        if not items:
            continue
        
        lines.append(f"## {section_name}")
        lines.append("")
        
        idx = 1
        for key, item in items:
            lines.append(f"### {idx}. {item['text_info']}")
            lines.append("")
            lines.append(f"• 特征：{item['feature'] if item['feature'] else '无'}")
            lines.append("")
            lines.append(f"• Line1：{item['line1'] if item['line1'] else '无'}")
            lines.append("")
            lines.append(f"• Line2：{item['line2'] if item['line2'] else '无'}")
            lines.append("")
            lines.append(f"• Line3：{item['line3'] if item['line3'] else '无'}")
            lines.append("")
            lines.append(f"• Line4：{item['line4'] if item['line4'] else '无'}")
            lines.append("")
            idx += 1
    
    mapping_path.write_text("\n".join(lines), encoding="utf-8")
    global _cache_timestamp
    _cache_timestamp = 0
    logger.info(f"Mapping Saved {len(mapping)} items to {mapping_path}")

@router.get(
    "",
    summary="获取元件映射表列表",
    response_description="返回元件映射项列表（支持关键字搜索）",
    responses={400: {"description": "请求参数错误"}}
)
async def list_mappings(keyword: Optional[str] = None):
    mapping = _load_mapping()
    items = []
    for idx, (key, item) in enumerate(mapping.items()):
        if keyword:
            kw_lower = keyword.lower()
            text_lower = item.get("text_info", "").lower()
            feature_lower = item.get("feature", "").lower()
            line1_lower = item.get("line1", "").lower()
            if kw_lower not in text_lower and kw_lower not in feature_lower and kw_lower not in line1_lower:
                continue
        items.append(MappingItem(
            id=str(idx),
            text_info=item.get("text_info", ""),
            feature=item.get("feature", ""),
            line1=item.get("line1", ""),
            line2=item.get("line2", ""),
            line3=item.get("line3", ""),
            line4=item.get("line4", "")
        ))
    return ok(data=items)

@router.post(
    "",
    summary="添加元件映射项",
    response_description="成功添加元件映射项",
    responses={400: {"description": "请求参数错误（文字信息为空或已存在）"}}
)
async def create_mapping(item: MappingItemCreate):
    if not item.text_info:
        raise BadRequestError(message="文字信息不能为空")
    
    mapping = _load_mapping()

    for key in mapping:
        if mapping[key].get("text_info") == item.text_info:
            raise BadRequestError(message="该文字信息已存在")

    new_id = len(mapping)

    mapping[item.text_info] = {
        "text_info": item.text_info,
        "feature": item.feature,
        "line1": item.line1,
        "line2": item.line2,
        "line3": item.line3,
        "line4": item.line4
    }

    _save_mapping(mapping)

    return ok(data=MappingItem(
        id=str(new_id),
        text_info=item.text_info,
        feature=item.feature,
        line1=item.line1,
        line2=item.line2,
        line3=item.line3,
        line4=item.line4
    ))

@router.put(
    "/{item_id}",
    summary="更新元件映射项",
    response_description="成功更新元件映射项",
    responses={400: {"description": "请求参数错误"}, 404: {"description": "映射项不存在"}}
)
async def update_mapping(item_id: str, item: MappingItemUpdate):
    mapping = _load_mapping()

    target_key = None
    keys = list(mapping.keys())
    for idx, key in enumerate(keys):
        if str(idx) == item_id:
            target_key = key
            break

    if not target_key:
        raise NotFoundError(message="映射项不存在")

    current_item = mapping[target_key]

    if item.text_info is not None and item.text_info != current_item["text_info"]:
        for key in mapping:
            if key != target_key and mapping[key].get("text_info") == item.text_info:
                raise BadRequestError(message="该文字信息已存在")
        old_key = target_key
        target_key = item.text_info
        current_item["text_info"] = item.text_info
        mapping[target_key] = current_item
        del mapping[old_key]

    if item.feature is not None:
        current_item["feature"] = item.feature
    if item.line1 is not None:
        current_item["line1"] = item.line1
    if item.line2 is not None:
        current_item["line2"] = item.line2
    if item.line3 is not None:
        current_item["line3"] = item.line3
    if item.line4 is not None:
        current_item["line4"] = item.line4

    _save_mapping(mapping)

    return ok(data=MappingItem(
        id=item_id,
        text_info=current_item["text_info"],
        feature=current_item["feature"],
        line1=current_item["line1"],
        line2=current_item["line2"],
        line3=current_item["line3"],
        line4=current_item["line4"]
    ))

@router.delete(
    "/{item_id}",
    summary="删除元件映射项",
    response_description="成功删除元件映射项",
    responses={404: {"description": "映射项不存在"}}
)
async def delete_mapping(item_id: str):
    mapping = _load_mapping()

    target_key = None
    keys = list(mapping.keys())
    for idx, key in enumerate(keys):
        if str(idx) == item_id:
            target_key = key
            break

    if not target_key:
        raise NotFoundError(message="映射项不存在")

    del mapping[target_key]
    _save_mapping(mapping)

    return ok(message="删除成功")