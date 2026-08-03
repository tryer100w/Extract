"""工具函数兼容层。

实际实现已迁移到 app.utils 包，此文件保留以保持向后兼容。
新代码请使用 from app.utils.xxx import xxx。
"""
from __future__ import annotations

from app.utils.time_utils import now_iso
from app.utils.string_utils import sanitize_token
from app.utils.file_utils import ensure_dir, read_json, write_json, resolve_db_path
from app.utils.excel_utils import col_ref, build_inline_string_cell, write_simple_xlsx

__all__ = [
    "now_iso", "sanitize_token",
    "ensure_dir", "read_json", "write_json", "resolve_db_path",
    "col_ref", "build_inline_string_cell", "write_simple_xlsx",
]
