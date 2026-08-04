"""文件相关工具函数."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def ensure_dir(path: Path) -> None:
    """Ensure directory exists."""
    path.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default: Any = None) -> Any:
    """Read JSON file."""
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    """Write JSON file."""
    ensure_dir(path.parent)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_db_path(storage_root: str | Path, path_value: str) -> Path:
    """Resolve a path stored in DB into an absolute Path.

    Database paths may be stored in different formats:
    1. Empty/None path -> return empty Path
    2. Absolute path -> use as-is (legacy compatibility)
    3. Relative path that already contains storage_root suffix (e.g., 'data/runtime_data/...') -> resolve from base_dir
    4. Relative path without storage_root suffix -> join with storage_root
    """
    if not path_value:
        return Path("")
    p = Path(path_value)
    if p.is_absolute():
        return p

    storage_root_path = Path(storage_root)

    if not storage_root_path.is_absolute():
        storage_root_path = storage_root_path.resolve()

    storage_root_str = str(storage_root_path).replace("\\", "/")
    path_value_norm = str(path_value).replace("\\", "/")

    if path_value_norm.startswith(storage_root_str + "/"):
        return Path(path_value).resolve()

    if path_value_norm.startswith("data/runtime_data/"):
        relative_part = path_value_norm[len("data/runtime_data/"):]
        return (storage_root_path / relative_part).resolve()

    return (storage_root_path / path_value).resolve()


def resolve_config_path(base_dir: Path, raw_path: str) -> Path:
    """如果路径不是绝对路径，则相对于基础目录解析.

    参数:
        base_dir: 解析相对路径的基础目录.
        raw_path: 要解析的路径字符串.

    返回:
        解析后的绝对路径.
    """
    path = Path(raw_path)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path
