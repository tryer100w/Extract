"""元件匹配与公共辅助模块。

承载从 pipeline_service / job_service 中下沉的公共函数：
1. 文本处理：normalize_component_text / simplify_specification / correct_slot_code（元件匹配用）
2. 元件风格映射公共逻辑：STYLE_VALUES / normalize_jobs_style / style_matches_base /
   resolve_final_style / is_meter_detection（component_review / excel_export / slot_detection 共用）
3. 元件检测 API 服务工厂：_get_component_api_service
4. 任务产物读取公共辅助：resolve_job_dir / resolve_job_dir_by_id / read_component_summary /
   read_slot_summary / read_slot_crop_map / read_slot_bbox_map（job_service 与子模块共同依赖）

本模块不依赖任何 service 层模块，可独立导入。

注意：本模块是 cross-module 复用的"公共契约层"——所有 public 函数（无下划线前缀）都被
component_review / excel_export / slot_detection / mq_consumer / doubao_api_service 等其他
service 模块直接 import。新增公共函数请同步加 docstring 与 __all__；模块内一次性辅助函数仍
以下划线开头。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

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


def normalize_component_text(text: str) -> str:
    """归一化文本：转大写、替换同义词。"""
    result = text.strip().upper()
    for old, new in _SYNONYM_MAP.items():
        result = result.replace(old.upper(), new.upper())
    return result


def simplify_specification(text: str) -> str:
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


def correct_slot_code(text: str) -> str:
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


def _get_component_api_service(config: dict, api_provider: str, use_async: bool = False):
    """根据配置创建元件检测API服务。统一使用 doubao，minimax 已弃用.

    Args:
        config: 应用配置 dict.
        api_provider: API 提供方（统一返回 doubao）.
        use_async: 是否同时构造异步客户端（AsyncOpenAI + httpx.AsyncClient）.
            默认 False 保持向后兼容；调用方在事件循环内需要走
            `extract_components_from_image_async` / `extract_components_multi_slot_async`
            时需传 True.
    """
    from app.services.doubao_api_service import create_doubao_service
    return create_doubao_service(config, use_async=use_async)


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


def read_component_summary(ctx: AppContext, job_id: str, prefer_json: bool = False) -> dict:
    """读取元件检测摘要.

    优先级:
      1. component_detections DB 表(若该 job 有记录,且 prefer_json=False)
      2. <job_dir>/component_yolo/component_summary.json
      3. <job_dir>/component_yolo/corrected_component_summary.json(fallback)

    prefer_json=True 时跳过 DB 直接读 JSON（审核数据需要 slot_common_code 时使用）,
    DB 表是按 detection 平铺存储,没有 slot 级公共仓号字段。

    注:返回的 slot_results 内的 slot_common_code 在 DB 路径下会自动合并:
       - Redis 可用: 从 Redis 哈希读取（最快）
       - Redis 不可用: 从对应 json 读取
       - 都没有: 留空, 由调用方做频次推断兜底
    """
    # 1. 优先 DB（仅在 prefer_json=False 时）
    if not prefer_json:
        try:
            db_payload = read_component_detections(ctx, job_id)
            if db_payload and db_payload.get("roi_results"):
                _merge_slot_common_codes(ctx, job_id, db_payload)
                return db_payload
            # DB 路径返回了 dict 但 roi_results 为空: 警告说明装配阶段出问题
            # (通常因为 slot_id 格式不被 read_component_detections 的正则匹配)
            if db_payload:
                from app.repositories import count_component_detections_by_job

                try:
                    raw_count = count_component_detections_by_job(ctx, job_id)
                except Exception:
                    raw_count = -1
                if raw_count > 0:
                    logger.warning(
                        "[read_component_summary] DB 有 %d 行但装配 roi_results 为空 job_id=%s"
                        " (通常是 slot_id 无法被正则 ^roi_(\\d+)_slot_(\\d+) 解析)",
                        raw_count,
                        job_id,
                    )
        except Exception as db_exc:
            logger.warning(
                f"Service read_component_summary DB path failed, fallback JSON: {db_exc}"
            )

    # 2/3. JSON fallback
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    comp_path = job_dir / "component_yolo" / "component_summary.json"

    if comp_path.exists():
        with open(comp_path, "r", encoding="utf-8") as f:
            return json.load(f)

    corrected_path = job_dir / "component_yolo" / "corrected_component_summary.json"
    if corrected_path.exists():
        with open(corrected_path, "r", encoding="utf-8") as f:
            return json.load(f)

    return {}


def _merge_slot_common_codes(ctx: AppContext, job_id: str, payload: dict) -> None:
    """DB 路径下补齐 slot_common_code.

    优先级: Redis > json > 留空.
    在原 payload 的 roi_results[].slot_results[] 中追加/覆盖 slot_common_code 字段,
    不改动 detections 等其他字段。
    """
    # 1) Redis
    from app.services.slot_common_code_cache import get_all_slot_common_codes

    cached: dict[str, str] = get_all_slot_common_codes(ctx, job_id)
    # 2) JSON 兜底
    if not cached:
        try:
            job_dir = resolve_job_dir_by_id(ctx, job_id)
            for fname in (
                "component_yolo/component_summary.json",
                "component_yolo/corrected_component_summary.json",
            ):
                p = job_dir / fname
                if not p.exists():
                    continue
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for roi in raw.get("roi_results", []) or []:
                    for slot in roi.get("slot_results", []) or []:
                        sid = str(slot.get("slot_id", ""))
                        code = str(slot.get("slot_common_code", "") or "").strip()
                        if sid and code and sid not in cached:
                            cached[sid] = code
                if cached:
                    break
        except Exception as exc:
            logger.warning("json 回退读取 slot_common_code 失败: %s", exc)

    if not cached:
        return

    for roi in payload.get("roi_results", []) or []:
        for slot in roi.get("slot_results", []) or []:
            sid = str(slot.get("slot_id", ""))
            if sid in cached and not slot.get("slot_common_code"):
                slot["slot_common_code"] = cached[sid]


def read_component_detections(ctx: AppContext, job_id: str) -> dict:
    """从 component_detections DB 表读取某 job 的全部元件明细,组装为
    与 corrected_component_summary.json 等价的嵌套结构:

        {
          "roi_results": [
            {"slot_results": [
              {"slot_id": ..., "slot_index": ..., "slot_annotation": ...,
               "detections": [{detection_id, id_text, ...}, ...]}
            ]}
          ]
        }

    若 DB 无记录(空表 / 老任务未回填),返回 {"roi_results": []}.
    """
    from app.repositories import list_component_detections_by_job

    try:
        with ctx.session() as session:
            rows = list_component_detections_by_job(session, job_id)
    except Exception as db_exc:
        logger.warning(f"Service read_component_detections DB query failed: {db_exc}")
        return {"roi_results": []}

    if not rows:
        return {"roi_results": []}

    # 同一 job 没有 roi_id/roi_index 维度(明细表是平铺的),
    # 用 slot_id 前缀 "roi_<idx>_slot_<idx>" 解析出来,无法解析则归入默认 roi "db_only".
    import re as _re

    slot_to_roi: dict[str, str] = {}
    slot_to_index: dict[str, int] = {}
    detections_by_slot: dict[str, list[dict]] = {}
    style_by_slot: dict[str, str] = {}

    for r in rows:
        slot_id = str(r.get("slot_id") or "")
        if not slot_id:
            continue
        # 兼容两种 slot_id 命名空间:
        #   全格式: page_001_roi_001_slot_002 (YOLO/slot_summary 使用,roi_id 直接可用于 bbox_map join)
        #   短格式: roi_1_slot_2 (旧版 MQ consumer 写入,roi_id 为 roi_1,无法与 bbox_map 对齐)
        m = _re.match(r"^(.+)_slot_(\d+)$", slot_id)
        if m:
            roi_id_part = m.group(1)
            slot_index = int(m.group(2))
            slot_to_roi[slot_id] = roi_id_part
            slot_to_index[slot_id] = slot_index
        else:
            slot_to_roi[slot_id] = "db_only"
            slot_to_index[slot_id] = 0
        # 收集 slot 级 style(取众数;此处简化为首条非空)
        s = str(r.get("style") or "").strip()
        if s and slot_id not in style_by_slot:
            style_by_slot[slot_id] = s
        detections_by_slot.setdefault(slot_id, []).append({
            "detection_id": r.get("detection_id"),
            "score": r.get("score"),
            "id_text": r.get("id_text"),
            "specification": r.get("specification"),
            "line1": r.get("line1"),
            "line2": r.get("line2"),
            "line3": r.get("line3"),
            "line4": r.get("line4"),
            "top_left_corner": r.get("top_left_corner"),
            "top_right_corner": r.get("top_right_corner"),
            "review_reason": r.get("review_reason"),
            "style": s or "白底黑字",
        })

    # 按 roi 分组
    roi_groups: dict[str, list[tuple[str, int, list[dict], str]]] = {}
    for slot_id, dets in detections_by_slot.items():
        roi_id = slot_to_roi.get(slot_id, "db_only")
        slot_index = slot_to_index.get(slot_id, 0)
        slot_style = style_by_slot.get(slot_id, "白底黑字")
        roi_groups.setdefault(roi_id, []).append((slot_id, slot_index, dets, slot_style))

    # roi_index 从 roi_id 解析(否则保持 0);兼容 page_001_roi_001 与 roi_1 两种格式
    def _roi_index(roi_id: str) -> int:
        m = _re.match(r"(?:page_\d+_)?roi_(\d+)$", roi_id)
        return int(m.group(1)) if m else 0

    roi_results = []
    for roi_id in sorted(roi_groups.keys(), key=_roi_index):
        slot_results = []
        for slot_id, slot_index, dets, slot_style in sorted(roi_groups[roi_id], key=lambda x: x[1]):
            slot_results.append({
                "slot_id": slot_id,
                "slot_index": slot_index,
                "component_count": len(dets),
                "detections": dets,
                "slot_annotation": slot_style,
            })
        roi_results.append({
            "roi_id": roi_id,
            "roi_index": _roi_index(roi_id),
            "slot_results": slot_results,
        })

    return {"roi_results": roi_results}


def read_slot_summary(ctx: AppContext, job_id: str) -> dict:
    """读取仓位检测摘要.

    优先级:
      1. slot_detections DB 表 version='corrected'(若存在)
      2. slot_detections DB 表 version='raw'(若存在)
      3. <job_dir>/slot_yolo/corrected_slot_summary.json
      4. <job_dir>/slot_yolo/slot_summary.json
    """
    # 1. 优先 DB corrected
    try:
        db_payload = read_slot_detections(ctx, job_id, version="corrected")
        if db_payload and db_payload.get("roi_results"):
            return db_payload
    except Exception as db_exc:
        logger.warning(
            f"Service read_slot_summary DB corrected path failed, fallback: {db_exc}"
        )

    # 2. DB raw
    try:
        db_payload = read_slot_detections(ctx, job_id, version="raw")
        if db_payload and db_payload.get("roi_results"):
            return db_payload
    except Exception as db_exc:
        logger.warning(
            f"Service read_slot_summary DB raw path failed, fallback: {db_exc}"
        )

    # 3/4. JSON fallback
    job_dir = resolve_job_dir_by_id(ctx, job_id)
    slot_summary: dict = {}

    slot_p = job_dir / "slot_yolo" / "slot_summary.json"
    if slot_p.exists():
        with open(slot_p, "r", encoding="utf-8") as f:
            slot_summary = json.load(f)

    corrected_slot_p = job_dir / "slot_yolo" / "corrected_slot_summary.json"
    if corrected_slot_p.exists():
        with open(corrected_slot_p, "r", encoding="utf-8") as f:
            corrected_data = json.load(f)
            if corrected_data.get("roi_results") and len(corrected_data["roi_results"]) > 0:
                slot_summary = corrected_data

    return slot_summary


def read_slot_detections(ctx: AppContext, job_id: str, version: str | None = None) -> dict:
    """从 slot_detections DB 表读取某 job 的仓位明细,组装为与
    corrected_slot_summary.json / slot_summary.json 等价的结构:

        {
          "roi_results": [
            {"roi_id": ..., "page_index": ..., "page_number": ..., "roi_index": ...,
             "records": [
               {"slot_index": ..., "bbox": {"x0":..., "y0":..., "x1":..., "y1":...},
                "confidence": ..., "source_label": ..., "slot_crop_path": ...}
             ]}
          ]
        }

    decision 类型的行(__decision__)不进 records,单独写到顶层 "decision" 字段.
    version=None 表示查所有版本(主要用于回填脚本).
    """
    from app.repositories import list_slot_detections_by_job

    try:
        with ctx.session() as session:
            rows = list_slot_detections_by_job(session, job_id, version=version)
    except Exception as db_exc:
        logger.warning(f"Service read_slot_detections DB query failed: {db_exc}")
        return {"roi_results": []}

    if not rows:
        return {"roi_results": []}

    decision_value: str | None = None
    roi_groups: dict[str, list[dict]] = {}
    roi_meta: dict[str, dict] = {}

    for r in rows:
        version_str = str(r.get("version") or "")
        roi_id = str(r.get("roi_id") or "")
        if version_str == "decision" and roi_id == "__decision__":
            decision_value = str(r.get("decision") or "") or None
            continue
        if not roi_id:
            continue
        if roi_id not in roi_meta:
            roi_meta[roi_id] = {
                "page_index": r.get("page_index"),
                "page_number": r.get("page_number"),
            }
        roi_groups.setdefault(roi_id, []).append({
            "slot_index": int(r.get("slot_index") or 0),
            "bbox": {
                "x0": int(r.get("bbox_x0") or 0),
                "y0": int(r.get("bbox_y0") or 0),
                "x1": int(r.get("bbox_x1") or 0),
                "y1": int(r.get("bbox_y1") or 0),
            },
            "confidence": r.get("confidence"),
            "source_label": r.get("source_label") or "",
            "slot_crop_path": r.get("slot_crop_path") or "",
        })

    roi_results = []
    for roi_id, records in roi_groups.items():
        meta = roi_meta.get(roi_id, {})
        records_sorted = sorted(records, key=lambda x: x.get("slot_index") or 0)
        # 从 roi_id 解析 roi_index(默认 0);兼容 page_001_roi_001 与 roi_1 两种格式
        import re as _re
        m = _re.match(r"(?:page_\d+_)?roi_(\d+)$", roi_id)
        roi_index = int(m.group(1)) if m else 0
        roi_results.append({
            "roi_id": roi_id,
            "page_index": meta.get("page_index"),
            "page_number": meta.get("page_number"),
            "roi_index": roi_index,
            "records": records_sorted,
        })

    # 按 roi_index 排序
    roi_results.sort(key=lambda r: r.get("roi_index") or 0)

    payload: dict = {"roi_results": roi_results}
    if decision_value:
        payload["decision"] = decision_value
    return payload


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


# ===== 元件风格(style)映射公共逻辑 =====
# 公共契约层常量：jobs.style / component_detections.style 校验白名单。
# 含 4 个最终枚举；白底橘字已被收敛删除（用户选择"不区分 O,仅区分 R"）。
STYLE_VALUES = ("白底红字", "白底黑字", "红底白字", "黑底白字")


def normalize_jobs_style(style: str) -> str:
    """归一 jobs.style 基色,非法值视为默认 '白底黑字'."""
    style = (style or "").strip()
    if style in ("白底黑字", "黑底白字"):
        return style
    return "白底黑字"


def style_matches_base(style: str, jobs_style: str) -> bool:
    """校验 style 枚举方向是否与 jobs.style 基色一致.

    白底基色(jobs_style='白底黑字')只接受 白底* (白底红字/白底黑字);
    黑底基色(jobs_style='黑底白字')只接受 红底*/黑底* (红底白字/黑底白字).
    用于拦截历史数据中方向不符的残留枚举(如黑底白字任务里遗留的 '白底红字').
    """
    base = normalize_jobs_style(jobs_style)
    is_white_base = style in ("白底红字", "白底黑字")
    if base == "黑底白字":
        return not is_white_base
    return is_white_base


def is_meter_detection(
    comp: dict,
    slot_common_code: str = "",
) -> tuple[bool, str, str, bool]:
    """判断元件是否属于 DPA/MPA/CVM/DPM 仪表/电表,并决定是否应被过滤。

    业务规则：DPA / MPA / CVM / DPM 这类电表/分析仪元件,在某些仓位下没有独立仓号
    （只回退为公共仓号），容易被错误地当成"独立元件"写入审核数据。本函数同时给出
    "是否为 meter 元件"和"是否应被过滤掉"两个结论，避免下游每个调用点重复实现。

    判定步骤：
      1. 拼接 comp_type_id = id_text + matched_mapping_key（类型字段），
         用 \\bDPA\\b、\\bMPA\\b、\\bCVM\\b、\\bDPM\\b 单词边界正则匹配。
      2. 若 id_text / matched_mapping_key 都为空,回退看 description 字段
         (specification/line1-line4)，匹配 "电路分析"/"POWER ANALYZER"/
         "MULTI-FUNCTION POWER" 等关键词。
      3. 过滤决策:元件被判定为 meter AND 其 tlc (经 correct_slot_code 归一化) 等于
         该仓位的 slot_common_norm → 应被过滤；否则保留。

    参数：
      - comp: 单个元件 dict（含 id_text/matched_mapping_key/specification/line1-4/
        top_left_corner 等字段）。
      - slot_common_code: 该仓位图片右下角的公共仓号（LLM 顶层字段）。
        若为空字符串则视为"无公共仓号可比对"，返回 should_skip=False（保守不过滤）。

    返回：
      - is_meter: 是否判定为 DPA/MPA/CVM/DPM 元件。
      - comp_type_id_norm: 用于判定的归一化字符串（"ID_TEXT MAP_KEY"），
        便于上游日志诊断。
      - slot_common_norm: 经 correct_slot_code 归一化后的公共仓号，""表示无。
      - should_skip: 是否应在本轮过滤中跳过该元件。
    """
    comp_type_id = (
        (comp.get("id_text", "") or "").strip().upper() + " " +
        (comp.get("matched_mapping_key", "") or "").strip().upper()
    )
    is_meter = any(
        re.search(r'(?<![A-Z0-9])' + re.escape(t) + r'(?![A-Z0-9])', comp_type_id)
        for t in ("DPA", "MPA", "CVM", "DPM")
    )
    if not is_meter and not comp_type_id.strip():
        spec_blob = " ".join(
            (comp.get(k, "") or "").strip().upper()
            for k in ("specification", "line1", "line2", "line3", "line4")
        )
        if (
            "电路分析" in spec_blob
            or "POWER ANALYZER" in spec_blob
            or "MULTI-FUNCTION POWER" in spec_blob
        ):
            is_meter = True

    slot_common_norm = correct_slot_code(slot_common_code.strip()) if slot_common_code else ""
    det_tlc_raw = (comp.get("top_left_corner", "") or "").strip()
    det_tlc_norm = correct_slot_code(det_tlc_raw) if det_tlc_raw else ""
    should_skip = bool(
        is_meter
        and slot_common_norm
        and det_tlc_norm
        and det_tlc_norm == slot_common_norm
    )
    return is_meter, comp_type_id, slot_common_norm, should_skip


def resolve_final_style(jobs_style: str, slot_annotation: str) -> str:
    """根据 jobs.style 基色 + LLM 的 slot_annotation 输出翻译最终 style.

    LLM 输出格式:
      - 推荐:'有' / '无' 标志(只判断是否有三角+R)
      - 兼容:4 枚举(白底红字/白底黑字/红底白字/黑底白字),按"含三角+R 语义"降级:
        含红字语义(白底红字/红底白字)→ 视为'有';否则视为'无'
      - 非法/缺失 → 视为'无'

    最终 4 枚举由 jobs.style 基色翻译:
      - 基色 黑底白字: 有三角+R → '红底白字'; 无 → '黑底白字'
      - 基色 白底黑字: 有三角+R → '白底红字'; 无 → '白底黑字'
    """
    base = normalize_jobs_style(jobs_style)
    red_value, default_value = ("红底白字", "黑底白字") if base == "黑底白字" else ("白底红字", "白底黑字")

    ann = (slot_annotation or "").strip()
    # 规范'有'/'无'标志
    if ann == "有":
        return red_value
    if ann == "无":
        return default_value
    # LLM 偶尔按旧习惯输出 4 枚举:按"含三角+R"语义降级,颜色信息丢弃
    if ann in STYLE_VALUES:
        if ann in ("白底红字", "红底白字"):
            return red_value
        return default_value
    return default_value


# 公共契约层对外暴露的 API（无下划线前缀）
# 注意：以下符号被 component_review / excel_export / slot_detection / mq_consumer /
# doubao_api_service 等 service 模块直接 import。修改名字前先确认所有调用点。
__all__ = [
    # 文本处理
    "normalize_component_text",
    "simplify_specification",
    "correct_slot_code",
    # 元件风格(style)映射公共逻辑
    "STYLE_VALUES",
    "normalize_jobs_style",
    "style_matches_base",
    "resolve_final_style",
    "is_meter_detection",
    # 元件检测 API 服务工厂（仍私有，跨模块未引用）
    "_get_component_api_service",
    # 任务产物读取公共辅助
    "resolve_job_dir",
    "resolve_job_dir_by_id",
    "read_component_summary",
    "read_slot_summary",
    "read_slot_crop_map",
    "read_slot_bbox_map",
]
