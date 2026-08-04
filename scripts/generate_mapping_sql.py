"""一次性脚本: 从 config/元件映射表.md 生成 sql/component_mappings.sql.

仅解析并生成 SQL 文本, 不执行任何数据库操作.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 映射表加载器已归档到 scripts/ 同目录；其内部依赖 app.core.logger，故保留 backend 的 sys.path
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

from component_mapping_loader import load_component_mapping  # noqa: E402

SRC = ROOT / "config" / "元件映射表.md"
OUT_DIR = ROOT / "sql"
OUT = OUT_DIR / "component_mappings.sql"


def _sql_escape(value: str) -> str:
    """转义 SQL 单引号, 空值/无/Null 归一为空字符串."""
    value = value.replace("null", "").replace("NULL", "").replace("\\", "")
    if value.strip() in ("", "无"):
        return "''"
    return "'" + value.replace("'", "''") + "'"


def main() -> None:
    raw = load_component_mapping(SRC)
    if not raw:
        print(f"ERROR: 解析 {SRC} 失败, 条目数为 0")
        sys.exit(1)

    entries = []
    seen: set[str] = set()
    for key, item in raw.items():
        text_info = (item.get("text_info") or key).strip()
        if not text_info or text_info in seen:
            print(f"WARN: 跳过空/重复 text_info: '{text_info}'")
            continue
        seen.add(text_info)
        entries.append(
            (
                text_info,
                item.get("line1", ""),
                item.get("line2", ""),
                item.get("line3", ""),
                item.get("line4", ""),
            )
        )

    lines: list[str] = []
    lines.append("-- 电气元件工牌映射表 - 建表与初始化数据")
    lines.append("-- 由 config/元件映射表.md 生成 (特征字段已移除)")
    lines.append("-- 生成时间: 自动生成, 请勿手工修改")
    lines.append("")
    lines.append("CREATE TABLE IF NOT EXISTS cabinet_extra.component_mappings (")
    lines.append("    id SERIAL PRIMARY KEY,")
    lines.append("    text_info TEXT NOT NULL UNIQUE,")
    lines.append("    line1 TEXT NOT NULL DEFAULT '',")
    lines.append("    line2 TEXT NOT NULL DEFAULT '',")
    lines.append("    line3 TEXT NOT NULL DEFAULT '',")
    lines.append("    line4 TEXT NOT NULL DEFAULT '',")
    lines.append("    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),")
    lines.append("    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
    lines.append(");")
    lines.append("")

    for text_info, line1, line2, line3, line4 in entries:
        lines.append(
            "INSERT INTO cabinet_extra.component_mappings "
            "(text_info, line1, line2, line3, line4) VALUES "
            f"({_sql_escape(text_info)}, {_sql_escape(line1)}, {_sql_escape(line2)}, "
            f"{_sql_escape(line3)}, {_sql_escape(line4)});"
        )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"OK: 生成 {OUT}, 共 {len(entries)} 条 INSERT")


if __name__ == "__main__":
    main()
