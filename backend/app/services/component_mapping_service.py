"""元件映射表服务 - 封装映射表的读写业务逻辑."""
from __future__ import annotations

import contextlib
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.config import resolve_config_path
from app.core.logger import get_logger
from app.schemas.mapping_schema import (
    MappingItem,
    MappingItemCreate,
    MappingItemUpdate,
)
from app.core.exceptions import BadRequestError, NotFoundError

logger = get_logger(__name__)

# 缓存
_mapping_cache: Dict[str, Dict[str, str]] = {}
_cache_timestamp: float = 0

# 线程锁：保护同进程内"读-改-写"映射表操作的原子性
_MAPPING_LOCK = threading.Lock()


@contextlib.contextmanager
def _mapping_file_lock() -> None:
    """跨进程文件锁：防止多进程/多实例并发修改映射表导致丢项。

    使用系统临时目录下的锁文件，Windows 用 msvcrt，Linux 用 fcntl。
    """
    mapping_path = _get_mapping_file_path()
    lock_path = Path(tempfile.gettempdir()) / "ui_extract_roi_mapping.lock"
    fh = open(lock_path, "a+")
    try:
        # Windows msvcrt.locking 要求文件非空才能加锁
        if fh.seek(0, os.SEEK_END) == 0:
            fh.write(" ")
            fh.flush()
        fh.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def _get_mapping_file_path() -> Path:
    """获取映射表文件路径."""
    base_dir = Path(__file__).resolve().parent.parent.parent.parent
    path_str = os.getenv("COMPONENT_MAPPING_PATH", "config/元件映射表.md")
    return resolve_config_path(base_dir, path_str)


def load_component_mapping(use_cache: bool = True) -> Dict[str, Dict[str, str]]:
    """加载元件映射表.

    委托给 component_mapping_loader（支持表格/段落多格式），
    并将结果归一化为统一的 text_info/feature/line1-4 结构。
    """
    global _mapping_cache, _cache_timestamp
    mapping_path = _get_mapping_file_path()
    logger.info(f"Mapping Loading mapping from: {mapping_path}, exists={mapping_path.exists()}")

    if not mapping_path.exists():
        return {}

    if use_cache and mapping_path.stat().st_mtime <= _cache_timestamp:
        return _mapping_cache

    from .component_mapping_loader import load_component_mapping as _loader

    raw = _loader(mapping_path)
    mapping: Dict[str, Dict[str, str]] = {}
    for key, item in raw.items():
        mapping[key] = {
            "text_info": item.get("text_info") or key,
            "feature": item.get("feature", ""),
            "line1": item.get("line1", ""),
            "line2": item.get("line2", ""),
            "line3": item.get("line3", ""),
            "line4": item.get("line4", ""),
        }

    _mapping_cache = mapping
    _cache_timestamp = mapping_path.stat().st_mtime
    logger.info(f"Mapping Loaded {len(mapping)} items")
    return mapping


def save_component_mapping(mapping: Dict[str, Dict[str, str]]) -> None:
    """保存元件映射表到文件."""
    global _cache_timestamp
    mapping_path = _get_mapping_file_path()
    lines = ["# 电气元件工牌映射表", ""]

    default_sections = ["开关类", "漏电表、电子表", "指示灯", "其他"]
    section_items: Dict[str, List[Tuple[str, Dict[str, str]]]] = {sec: [] for sec in default_sections}

    for key, item in mapping.items():
        section_items["其他"].append((key, item))

    for section_name in default_sections:
        items = section_items.get(section_name, [])
        if not items:
            continue

        lines.append(f"## {section_name}")
        lines.append("")

        idx = 1
        for _key, item in items:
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

    # 原子写入：先写临时文件再替换，避免写入中断导致文件损坏/清空
    tmp_path = mapping_path.with_name(mapping_path.name + ".tmp")
    tmp_path.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp_path, mapping_path)
    _cache_timestamp = 0
    logger.info(f"Mapping Saved {len(mapping)} items to {mapping_path}")


def _resolve_mapping_key_by_id(mapping: Dict[str, Dict[str, str]], item_id: str) -> Optional[str]:
    """通过 item_id（列表序号）查找实际的 mapping key."""
    keys = list(mapping.keys())
    try:
        idx = int(item_id)
        if 0 <= idx < len(keys):
            return keys[idx]
    except ValueError:
        pass
    return None


def list_mappings(keyword: Optional[str] = None) -> List[MappingItem]:
    """列出映射表（支持关键字搜索）."""
    mapping = load_component_mapping()
    items: List[MappingItem] = []
    for idx, (key, item) in enumerate(mapping.items()):
        if keyword:
            kw_lower = keyword.lower()
            text_lower = item.get("text_info", "").lower()
            feature_lower = item.get("feature", "").lower()
            line1_lower = item.get("line1", "").lower()
            if kw_lower not in text_lower and kw_lower not in feature_lower and kw_lower not in line1_lower:
                continue
        items.append(
            MappingItem(
                id=str(idx),
                text_info=item.get("text_info", ""),
                feature=item.get("feature", ""),
                line1=item.get("line1", ""),
                line2=item.get("line2", ""),
                line3=item.get("line3", ""),
                line4=item.get("line4", ""),
            )
        )
    return items


def create_mapping_item(item: MappingItemCreate) -> MappingItem:
    """添加新的映射项."""
    if not item.text_info:
        raise BadRequestError(message="文字信息不能为空")

    # 线程锁 + 文件锁：保证"读-改-写"原子性，防止并发时互相覆盖丢失映射项
    with _MAPPING_LOCK, _mapping_file_lock():
        mapping = load_component_mapping()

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
            "line4": item.line4,
        }

        save_component_mapping(mapping)

    return MappingItem(
        id=str(new_id),
        text_info=item.text_info,
        feature=item.feature,
        line1=item.line1,
        line2=item.line2,
        line3=item.line3,
        line4=item.line4,
    )


def update_mapping_item(item_id: str, item: MappingItemUpdate) -> MappingItem:
    """更新映射项."""
    # 线程锁 + 文件锁：保证"读-改-写"原子性，防止并发时互相覆盖丢失映射项
    with _MAPPING_LOCK, _mapping_file_lock():
        mapping = load_component_mapping()

        target_key = _resolve_mapping_key_by_id(mapping, item_id)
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

        save_component_mapping(mapping)

    return MappingItem(
        id=item_id,
        text_info=current_item["text_info"],
        feature=current_item["feature"],
        line1=current_item["line1"],
        line2=current_item["line2"],
        line3=current_item["line3"],
        line4=current_item["line4"],
    )


def delete_mapping_item(item_id: str) -> None:
    """删除映射项."""
    # 线程锁 + 文件锁：保证"读-改-写"原子性，防止并发时互相覆盖丢失映射项
    with _MAPPING_LOCK, _mapping_file_lock():
        mapping = load_component_mapping()

        target_key = _resolve_mapping_key_by_id(mapping, item_id)
        if not target_key:
            raise NotFoundError(message="映射项不存在")

        del mapping[target_key]

        save_component_mapping(mapping)
