from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


EXCEL_HEADERS = [
    "sequence_number",
    "line1",
    "line2",
    "line3",
    "line4",
    "top_left_corner",
    "top_right_corner",
    "review_reason",
]


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _col_ref(index: int) -> str:
    label = ""
    while index > 0:
        index, rem = divmod(index - 1, 26)
        label = chr(65 + rem) + label
    return label


def _cell(ref: str, value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape("" if value is None else str(value))
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def _matrix_sheet_xml(matrix: list[list[Any]]) -> str:
    data_rows = matrix or [[""]]
    sheet_rows = []
    for row_number, values in enumerate(data_rows, start=1):
        sheet_rows.append(
            f'<row r="{row_number}">'
            + "".join(_cell(f"{_col_ref(idx + 1)}{row_number}", value) for idx, value in enumerate(values))
            + "</row>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        + "".join(sheet_rows)
        + "</sheetData></worksheet>"
    )


def _sheet_xml(headers: list[str], rows: list[dict[str, Any]]) -> str:
    data_rows = rows or [{header: "" for header in headers}]
    sheet_rows = [
        '<row r="1">'
        + "".join(_cell(f"{_col_ref(idx + 1)}1", header) for idx, header in enumerate(headers))
        + "</row>"
    ]
    for row_number, row in enumerate(data_rows, start=2):
        sheet_rows.append(
            f'<row r="{row_number}">'
            + "".join(_cell(f"{_col_ref(idx + 1)}{row_number}", row.get(header, "")) for idx, header in enumerate(headers))
            + "</row>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        + "".join(sheet_rows)
        + "</sheetData></worksheet>"
    )


def _clean_sheet_name(name: str, fallback: str) -> str:
    cleaned = "".join("_" if char in "[]:*?/\\\\" else char for char in str(name or "").strip())
    return (cleaned or fallback)[:31]


def write_result_xlsx(
    path: Path,
    rows: list[dict[str, Any]],
    extra_sheets: list[dict[str, Any]] | None = None,
) -> None:
    _ensure_dir(path.parent)
    sheets: list[dict[str, Any]] = [
        {
            "name": "result",
            "headers": EXCEL_HEADERS,
            "rows": rows,
        }
    ]
    for sheet in extra_sheets or []:
        if sheet.get("matrix") is not None:
            sheets.append(
                {
                    "name": _clean_sheet_name(str(sheet.get("name") or ""), f"sheet{len(sheets) + 1}"),
                    "matrix": list(sheet.get("matrix") or []),
                }
            )
            continue
        sheet_rows = sheet.get("rows") or []
        if not sheet_rows:
            continue
        sheets.append(
            {
                "name": _clean_sheet_name(str(sheet.get("name") or ""), f"sheet{len(sheets) + 1}"),
                "headers": list(sheet.get("headers") or EXCEL_HEADERS),
                "rows": sheet_rows,
            }
        )

    sheet_entries = []
    rel_entries = []
    content_overrides = []
    worksheet_xmls = []
    for index, sheet in enumerate(sheets, start=1):
        sheet_name = escape(_clean_sheet_name(str(sheet.get("name") or ""), f"sheet{index}"))
        sheet_entries.append(f'<sheet name="{sheet_name}" sheetId="{index}" r:id="rId{index}"/>')
        rel_entries.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
        )
        content_overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        if sheet.get("matrix") is not None:
            worksheet_xmls.append(_matrix_sheet_xml(list(sheet.get("matrix") or [])))
        else:
            worksheet_xmls.append(_sheet_xml(list(sheet.get("headers") or EXCEL_HEADERS), list(sheet.get("rows") or [])))

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(sheet_entries)}</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rel_entries)
        + "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(content_overrides)
        + "</Types>"
    )

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, sheet_xml in enumerate(worksheet_xmls, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", sheet_xml)
