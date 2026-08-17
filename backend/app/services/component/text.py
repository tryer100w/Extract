"""元件文本规范化与仓号校正.

承载:
- ``normalize_component_text``：转大写 + 同义词替换（text 字段归一化）。
- ``simplify_specification``：规格型号精简（电流/电压 + 极数 + 元件类型 + 关系词）。
- ``correct_slot_code``：仓号识别错误校正（I/O 与数字/字母混淆）。

公共契约：component_review / excel_export / slot_detection 等 service 模块直接 import。
"""
from __future__ import annotations

import re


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