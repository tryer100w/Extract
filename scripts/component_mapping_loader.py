"""元件映射表加载模块 - 从 Markdown 文件加载元件映射表.

支持三种格式:
    - 表格格式（|key（文字信息）|line1|line2|...|）
    - 新版段落格式（### 序号 + 文字信息/Line1/Line2/...）
    - 旧版段落格式（工牌名称/第一行/第二行/...）

注: 本模块仅供 scripts/ 下的一次性生成脚本使用（如 generate_mapping_sql.py），
运行时后端不依赖它，因此归档在 scripts/ 目录。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict

from app.core.logger import get_logger

logger = get_logger(__name__)


def _load_mapping_from_table(content: str) -> Dict[str, Dict[str, str]]:
    """从 Markdown 表格格式加载映射表.

    表格格式:
    |key（文字信息）|line1|line2|line3|line4|top_left_corner|top_right_corner|feature（特征）|

    参数:
        content: 包含表格的 Markdown 内容.

    返回:
        元件文字信息到标准字段值的映射字典.
    """
    mapping: Dict[str, Dict[str, str]] = {}

    lines = content.split("\n")
    key_col_idx = -1
    line1_col_idx = -1
    line2_col_idx = -1
    line3_col_idx = -1
    line4_col_idx = -1
    feature_col_idx = -1
    top_left_col_idx = -1
    top_right_col_idx = -1

    for line_idx, line in enumerate(lines):
        line = line.strip()
        if not line or not line.startswith("|"):
            continue

        parts = [p.strip() for p in line.split("|")]

        if line_idx == 0 or ("key" in line.lower() and "文字" in line):
            for i, header in enumerate(parts):
                header_lower = header.lower()
                if "key" in header_lower or "文字" in header_lower:
                    key_col_idx = i
                elif "line1" in header_lower:
                    line1_col_idx = i
                elif "line2" in header_lower:
                    line2_col_idx = i
                elif "line3" in header_lower:
                    line3_col_idx = i
                elif "line4" in header_lower:
                    line4_col_idx = i
                elif "feature" in header_lower or "特征" in header_lower:
                    feature_col_idx = i
                elif "top_left" in header_lower or "左上角" in header_lower:
                    top_left_col_idx = i
                elif "top_right" in header_lower or "右上角" in header_lower:
                    top_right_col_idx = i
            continue

        if line.startswith("|---"):
            continue

        if key_col_idx >= 0 and key_col_idx < len(parts):
            key = parts[key_col_idx]
            if not key:
                continue

            entry = {
                "line1": "",
                "line2": "",
                "line3": "",
                "line4": "",
                "top_left_corner": "",
                "top_right_corner": "",
                "note": "",
            }

            if line1_col_idx >= 0 and line1_col_idx < len(parts):
                entry["line1"] = parts[line1_col_idx].replace("null", "").replace("NULL", "")
            if line2_col_idx >= 0 and line2_col_idx < len(parts):
                entry["line2"] = parts[line2_col_idx].replace("null", "").replace("NULL", "")
            if line3_col_idx >= 0 and line3_col_idx < len(parts):
                entry["line3"] = parts[line3_col_idx].replace("null", "").replace("NULL", "")
            if line4_col_idx >= 0 and line4_col_idx < len(parts):
                entry["line4"] = parts[line4_col_idx].replace("null", "").replace("NULL", "")
            if feature_col_idx >= 0 and feature_col_idx < len(parts):
                entry["note"] = parts[feature_col_idx]
            if top_left_col_idx >= 0 and top_left_col_idx < len(parts):
                entry["top_left_corner"] = parts[top_left_col_idx].replace("null", "").replace("NULL", "")
            if top_right_col_idx >= 0 and top_right_col_idx < len(parts):
                entry["top_right_corner"] = parts[top_right_col_idx].replace("null", "").replace("NULL", "")

            key = key.strip()
            if key:
                mapping[key] = entry
                logger.info("Mapping Loaded table entry: key='%s', line1='%s'", key[:50], entry["line1"][:30])

    logger.info("Mapping Loaded %d entries from table format", len(mapping))
    return mapping


def load_component_mapping(mapping_path: Path) -> Dict[str, Dict[str, str]]:
    """从 Markdown 文件加载元件映射表.

    支持表格格式（含 key（文字信息）表头）和段落格式（### 序号 + 工牌/Line 字段）.

    参数:
        mapping_path: 映射表 Markdown 文件路径.

    返回:
        元件文字信息到标准字段值的映射字典.
    """
    mapping: Dict[str, Dict[str, str]] = {}

    logger.info("Mapping Loading component mapping from: %s", mapping_path)

    if not mapping_path.exists():
        logger.error("Mapping Component mapping file not found: %s", mapping_path)
        return mapping

    try:
        content = mapping_path.read_text(encoding="utf-8")
        logger.info("Mapping Component mapping content loaded, length: %d", len(content))
    except Exception as exc:
        logger.error("Mapping Failed to read component mapping: %s", exc)
        return mapping

    # 表格格式优先
    if "|" in content and "key（文字信息）" in content:
        return _load_mapping_from_table(content)

    # 段落格式（新旧两种）
    sections = re.split(r"^### \d+\\?\.", content, flags=re.MULTILINE)

    for section in sections:
        if not section.strip():
            continue

        text_info = None
        note = ""
        entry = {
            "line1": "",
            "line2": "",
            "line3": "",
            "line4": "",
            "top_left_corner": "",
            "top_right_corner": "",
            "note": "",
        }

        lines = section.split("\n")
        for idx, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue

            if idx == 0 and not text_info:
                text_info = line.strip()
                continue

            text_info_match = re.search(r"\*\*文字信息\*\*：?\s*(.+)", line)
            if text_info_match:
                text_info = text_info_match.group(1).strip()
                continue

            line1_match = re.search(r"[•\-*]\s*Line1：?\s*(.+)", line)
            if line1_match:
                entry["line1"] = line1_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue

            line2_match = re.search(r"[•\-*]\s*Line2：?\s*(.+)", line)
            if line2_match:
                entry["line2"] = line2_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue

            line3_match = re.search(r"[•\-*]\s*Line3：?\s*(.+)", line)
            if line3_match:
                entry["line3"] = line3_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue

            line4_match = re.search(r"[•\-*]\s*Line4：?\s*(.+)", line)
            if line4_match:
                entry["line4"] = line4_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue

            note_match = re.search(r"[•\-*]\s*备注：?\s*(.+)", line)
            if note_match:
                note = note_match.group(1).strip().replace("null", "").replace("NULL", "")
                entry["note"] = note
                continue

            # 旧版格式兼容
            if line.startswith("工牌"):
                match = re.search(r"工牌(?:名称|标签)：?\s*(.+)", line)
                if match:
                    if not text_info:
                        text_info = match.group(1).strip()
            elif line.startswith("第一行"):
                match = re.search(r"第一行：?\s*(.+)", line)
                if match and not entry["line1"]:
                    entry["line1"] = match.group(1).strip()
            elif line.startswith("第二行"):
                match = re.search(r"第二行：?\s*(.+)", line)
                if match and not entry["line2"]:
                    entry["line2"] = match.group(1).strip()
            elif line.startswith("第三行"):
                match = re.search(r"第三行：?\s*(.+)", line)
                if match and not entry["line3"]:
                    entry["line3"] = match.group(1).strip()
            elif line.startswith("第四行"):
                match = re.search(r"第四行：?\s*(.+)", line)
                if match and not entry["line4"]:
                    entry["line4"] = match.group(1).strip()
            elif "左上角" in line:
                match = re.search(r"左上角备注？：?\s*(.+)", line)
                if match:
                    entry["top_left_corner"] = match.group(1).strip()
            elif "右上角" in line:
                match = re.search(r"右上角备注：?\s*(.+)", line)
                if match:
                    entry["top_right_corner"] = match.group(1).strip()

        if text_info and text_info != "NULL" and text_info != "null":
            text_info = text_info.strip()
            text_info = text_info.replace("\\.", ".").replace("\\(", "(").replace("\\)", ")").replace("\\-", "-").replace("\\&", "&")
            if text_info.startswith("# ") or text_info.startswith("## "):
                continue
            mapping[text_info] = entry
            logger.info("Mapping Added entry: '%s' -> line1='%s', line3='%s'", text_info, entry["line1"], entry["line3"])

    logger.info("Mapping Component mapping loaded successfully, total entries: %d", len(mapping))
    if mapping:
        first_key = next(iter(mapping.keys()))
        logger.info("Mapping First entry key: '%s'", first_key)
    return mapping
