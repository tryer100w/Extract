"""元件匹配与公共辅助模块。

承载从 pipeline_service / job_service 中下沉的公共函数：
1. 文本处理：_normalize_component_text / _simplify_specification / _correct_slot_code（元件匹配用）
2. 元件检测 API 服务工厂：_get_component_api_service
3. 任务产物读取公共辅助：resolve_job_dir / resolve_job_dir_by_id / read_component_summary /
   read_slot_summary / read_slot_crop_map / read_slot_bbox_map（job_service 与子模块共同依赖）

本模块不依赖任何 service 层模块，可独立导入。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.core.context import AppContext
from app.core.exceptions import NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job

logger = get_logger(__name__)


# 同义词映射表，用于文本归一化
_SYNONYM_MAP = {
    '三极': '三相',
    '四极': '四相',
    'TPN': '三相',
    'POLE': '相',
}


def _normalize_component_text(text: str) -> str:
    """归一化文本：转大写、替换同义词。"""
    result = text.strip().upper()
    for old, new in _SYNONYM_MAP.items():
        result = result.replace(old.upper(), new.upper())
    return result


def _simplify_specification(text: str) -> str:
    """精简规格型号文本，按顺序提取关键信息并用空格连接。

    提取顺序：电流/电压数值+单位、极数、元件类型、关系词（FOR/FROM）。
    若四项均未提取到，则返回去除首尾空白后的原始文本。
    """
    text = (text or "").strip()
    if not text:
        return ""
    parts = []

    # 规则1：电流/电压数值+单位，取第一处，规范为无空格大写，如 '3200A'
    m = re.search(r'\d+\s*[AV]\b', text, re.IGNORECASE)
    if m:
        parts.append(re.sub(r'\s+', '', m.group(0)).upper())

    # 规则2：极数，'4 POLE' 统一为 '4 POLE'，'TPN'/'DP' 统一转大写
    if re.search(r'\b4\s*POLE\b', text, re.IGNORECASE):
        parts.append('4 POLE')
    elif re.search(r'\bTPN\b', text, re.IGNORECASE):
        parts.append('TPN')
    elif re.search(r'\bDP\b', text, re.IGNORECASE):
        parts.append('DP')

    # 规则3：元件类型，统一转大写，'F SW'/'F.SW'/'F/SW' 统一为 'F/SW'
    m = re.search(r'\b(ACB|MCCB|F/SW|F\s*SW|F\.SW|SWITCH|SW)\b', text, re.IGNORECASE)
    if m:
        kind = m.group(1).upper()
        if kind in ('F/SW', 'F SW', 'F.SW'):
            kind = 'F/SW'
        parts.append(kind)

    # 规则4：关系词 FOR/FROM，取第一个转大写，只保留词本身
    m = re.search(r'\b(FOR|FROM)\b', text, re.IGNORECASE)
    if m:
        parts.append(m.group(1).upper())

    # 若四项均未提取到，返回原始文本（去除首尾空白）
    if not parts:
        return text
    return ' '.join(parts)


def _correct_slot_code(text: str) -> str:
    """校正仓号识别错误：数字与字母混淆。

    仓号规范为 '#数字+字母'（数字可为1-2位，如 #3B、#12A），LLM 识别时易混淆：
    - '#3O' 被识别成 '#30'（字母O误为数字0）
    - '#7I' 被识别成 '#71'（字母I误为数字1）
    - '#1B' 被识别成 'IB'（数字1误为字母I，且丢失#号）
    - '#12A' 的字母位同理可能被误识

    校正规则（按位置）：
    - 数字位（第2个字符至倒数第2个字符）：'I' -> '1'
    - 字母位（最后一个字符）：'0' -> 'O'，'1' -> 'I'
    不会自动补 '#'——必须由 LLM 在识别时返回；不返回 '#' 的输入视为非仓号，原样返回。
    """
    value = (text or "").strip().upper()
    if not value:
        return text or ""
    # 只保留 # 字母数字（去除括号等多余符号）
    compact = re.sub(r'[^#A-Z0-9]', '', value)
    if not compact:
        return text or ""
    # 不自动补 '#'：未以 '#' 开头的视为非仓号，原样返回
    if compact[0] != '#':
        return text or ""
    chars = list(compact)
    # 数字位（第2个字符至倒数第2个字符）：I -> 1
    for i in range(1, len(chars) - 1):
        if chars[i] == 'I':
            chars[i] = '1'
    # 字母位（最后一个字符）：0 -> O，1 -> I
    if len(chars) >= 2:
        if chars[-1] == '0':
            chars[-1] = 'O'
        elif chars[-1] == '1':
            chars[-1] = 'I'
    return ''.join(chars)


def _get_component_api_service(config: dict, api_provider: str):
    """根据配置创建元件检测API服务。统一使用 doubao，minimax 已弃用."""
    from app.services.doubao_api_service import create_doubao_service
    return create_doubao_service(config)


def resolve_job_dir(storage_root: Path, job_row: dict) -> Path:
    """通过 job_row 解析出 job 目录绝对路径."""
    employee_id = job_row.get("employee_id")
    created_at = job_row.get("created_at")
    job_id = job_row.get("job_id")

    if isinstance(created_at, str):
        date_str = created_at.split("T")[0]
    else:
        date_str = created_at.strftime("%Y-%m-%d")

    return storage_root / employee_id / date_str / job_id


def resolve_job_dir_by_id(ctx: AppContext, job_id: str) -> Path:
    """通过 job_id 解析 job 目录（DB查询失败时回退文件系统 glob）."""
    storage_root = Path(ctx.storage_root)
    employee_id = None
    date_str = None

    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if row:
            employee_id = row.get("employee_id")
            created_at = row.get("created_at")
            if isinstance(created_at, str):
                date_str = created_at.split("T")[0]
            else:
                date_str = created_at.strftime("%Y-%m-%d")
    except Exception as db_exc:
        logger.warning(f"Service resolve_job_dir_by_id DB query failed, trying filesystem fallback: {db_exc}")

    if not employee_id or not date_str:
        parts = job_id.split("_")
        if len(parts) >= 2:
            date_part = parts[1]
            formatted_date = f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:]}"
            job_dirs = list(storage_root.glob(f"*/{formatted_date}/{job_id}"))
            if not job_dirs:
                job_dirs = list(storage_root.glob(f"*/{date_part}/{job_id}"))
            if not job_dirs:
                job_dirs = list(storage_root.glob(f"*/*/{job_id}"))
            if job_dirs:
                job_dir = job_dirs[0]
                dir_parts = job_dir.parts
                employee_id = dir_parts[-3]
                date_str = dir_parts[-2]
                logger.info(f"Service Resolved employee_id={employee_id}, date_str={date_str} from filesystem")
            else:
                raise NotFoundError(message="任务不存在")
        else:
            raise NotFoundError(message="任务不存在")

    return storage_root / employee_id / date_str / job_id


def read_component_summary(ctx: AppContext, job_id: str) -> dict:
    """读取元件检测摘要（含路径优先策略和 corrected_ 回退）."""
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    component_summary = {}

    comp_path = None
    try:
        with ctx.session() as session:
            row = get_job(session, job_id)
        if row and row.get("component_summary_path"):
            comp_path = Path(row["component_summary_path"])
            if not comp_path.is_absolute():
                comp_path = job_dir / "component_yolo" / "component_summary.json"
    except Exception as db_exc:
        logger.warning(f"Service read_component_summary DB query failed: {db_exc}")

    if not comp_path:
        comp_path = job_dir / "component_yolo" / "component_summary.json"

    if comp_path and comp_path.exists():
        with open(comp_path, "r", encoding="utf-8") as f:
            component_summary = json.load(f)
    else:
        corrected_path = job_dir / "component_yolo" / "corrected_component_summary.json"
        if corrected_path.exists():
            with open(corrected_path, "r", encoding="utf-8") as f:
                component_summary = json.load(f)

    return component_summary


def read_slot_summary(ctx: AppContext, job_id: str) -> dict:
    """读取仓位检测摘要（含 corrected_ 回退）."""
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    slot_summary = {}

    slot_p = job_dir / "slot_yolo" / "slot_summary.json"

    if slot_p and slot_p.exists():
        with open(slot_p, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    corrected_slot_p = job_dir / "slot_yolo" / "corrected_slot_summary.json"
    if corrected_slot_p.exists():
        with open(corrected_slot_p, "r", encoding="utf-8") as f:
            corrected_data = json.load(f)
            if corrected_data.get("roi_results") and len(corrected_data["roi_results"]) > 0:
                slot_summary = corrected_data

    return slot_summary


def read_slot_crop_map(slot_summary: dict) -> dict:
    """从 slot_summary 提取 slot_key -> crop_path 映射."""
    slot_crop_map = {}
    for roi_result in slot_summary.get("roi_results", []):
        roi_id = roi_result.get("roi_id", "")
        for record in roi_result.get("records", []):
            slot_index = record.get("slot_index", 0)
            slot_crop_path = record.get("slot_crop_path", "")
            if slot_crop_path:
                slot_crop_map[f"{roi_id}_{slot_index}"] = slot_crop_path
    return slot_crop_map


def read_slot_bbox_map(slot_summary: dict) -> dict:
    """从 slot_summary 提取 slot_key -> bbox 映射."""
    slot_bbox_map = {}
    for roi_entry in slot_summary.get("roi_results", []):
        roi_id = str(roi_entry.get("roi_id", ""))
        for slot_record in roi_entry.get("records", []):
            slot_index = slot_record.get("slot_index", 0)
            slot_key = f"{roi_id}_{slot_index}"
            bbox = slot_record.get("bbox", {})
            if isinstance(bbox, dict):
                slot_bbox_map[slot_key] = [
                    int(bbox.get("x0", 0)),
                    int(bbox.get("y0", 0)),
                    int(bbox.get("x1", 0)),
                    int(bbox.get("y1", 0)),
                ]
            elif isinstance(bbox, list) and len(bbox) >= 4:
                slot_bbox_map[slot_key] = [
                    int(bbox[0]),
                    int(bbox[1]),
                    int(bbox[2]),
                    int(bbox[3]),
                ]
    return slot_bbox_map


__all__ = [
    "_normalize_component_text",
    "_simplify_specification",
    "_correct_slot_code",
    "_get_component_api_service",
    "resolve_job_dir",
    "resolve_job_dir_by_id",
    "read_component_summary",
    "read_slot_summary",
    "read_slot_crop_map",
    "read_slot_bbox_map",
]
