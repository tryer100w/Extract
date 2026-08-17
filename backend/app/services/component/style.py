"""元件风格(style) 公共逻辑.

承载:
- ``STYLE_VALUES``：jobs.style / component_detections.style 校验白名单（4 枚举）。
- ``normalize_jobs_style``：jobs.style 基色归一化，非法值默认 '白底黑字'。
- ``style_matches_base``：style 枚举方向校验（白底基色只接受白底*）。
- ``is_meter_detection``：DPA/MPA/CVM/DPM 仪表元件识别 + 是否应被过滤。
- ``resolve_final_style``：jobs.style 基色 + LLM slot_annotation 翻译最终 4 枚举。

公共契约：component_review / excel_export / slot_detection / pipeline 等 service 模块直接 import。
"""
from __future__ import annotations

import re

from .text import correct_slot_code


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