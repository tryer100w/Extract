"""Core utility functions."""
from __future__ import annotations

import datetime as dt
import json
import zipfile
from html import escape
from pathlib import Path
from typing import Any


def now_iso() -> str:
    """Return current timestamp in ISO format."""
    return dt.datetime.now().isoformat(timespec="seconds")


def sanitize_token(value: str, fallback: str = "unknown") -> str:
    """Sanitize a string token to safe characters."""
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in value.strip())
    cleaned = cleaned.strip("._")
    return cleaned or fallback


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


def col_ref(index: int) -> str:
    """Convert column index to Excel column letter."""
    label = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        label = chr(65 + rem) + label
    return label


def build_inline_string_cell(ref: str, value: Any) -> str:
    """Build Excel inline string cell XML."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape("" if value is None else str(value))
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def write_simple_xlsx(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write a simple Excel file from dict rows."""
    headers = list(rows[0].keys()) if rows else ["message"]
    data_rows = rows or [{"message": "mock pipeline completed"}]
    sheet_rows: list[str] = []

    def row_xml(row_number: int, values: list[Any]) -> str:
        cells = [build_inline_string_cell(f"{col_ref(idx + 1)}{row_number}", value) for idx, value in enumerate(values)]
        return f'<row r="{row_number}">{"".join(cells)}</row>'

    sheet_rows.append(row_xml(1, headers))
    for idx, item in enumerate(data_rows, start=2):
        sheet_rows.append(row_xml(idx, [item.get(header, "") for header in headers]))

    worksheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Results" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="1"><xf xfId="0"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    ensure_dir(path.parent)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        zf.writestr("xl/worksheets/sheet1.xml", worksheet_xml)
        zf.writestr("xl/styles.xml", styles_xml)
