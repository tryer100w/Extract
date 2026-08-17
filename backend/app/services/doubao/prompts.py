"""豆包 API prompt 构造与匹配键归一化.

模块级函数（无 self 依赖），由 ``service.py`` 调用：

- ``build_prompt_with_keys_only``：仅含映射键的提示词（第一阶段，省 token）。
- ``build_style_disambiguation_rule``：L1/L2/L3 多样式版本的样式区分说明。
- ``build_prompt_full``：完整映射条目（line1-line4 + note）的提示词。
- ``normalize_match_key``：去空格 / 统一大小写 / 去装饰的归一化。
- ``build_slot_annotation_rule``：三角R 标记规则文本。

从原 ``DoubaoAPIService`` 实例方法迁移时，仅去除 ``self.`` 前缀，业务逻辑保持不变。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional


def build_prompt_with_keys_only(component_mapping: Optional[Dict[str, Dict[str, str]]]) -> str:
    """构建仅包含映射键的提示词（第一阶段，不含 line1-line4 详情）."""
    if not component_mapping:
        return ""
    keys_text = "\n参考元件映射表关键字（仅用于匹配，匹配成功后后台填充详细信息）：\n"
    for idx, key in enumerate(component_mapping.keys(), 1):
        keys_text += f"{idx}. {key}\n"
    # 如果映射表中存在带样式后缀的母线标识(L1/L2/L3 等)多版本，
    # 追加样式区分规则，让 LLM 按图像中的实际样式选择完整键名。
    style_rule = build_style_disambiguation_rule(component_mapping)
    if style_rule:
        keys_text += style_rule
    return keys_text


def build_style_disambiguation_rule(
    component_mapping: Dict[str, Dict[str, str]]
) -> str:
    """构造样式区分规则文本.

    当映射表中存在同一母线标识(L1/L2/L3 ...)的多个样式变体(例如
    "L1（实心圆元件）"和"L1（空心圆元件）")时，返回一段提示让 LLM
    按图中的样式选择完整键名。
    """
    # 找出所有以 L + 数字 开头、且归一化后含 "元件" 或括号后缀的键名
    ambiguous_bases: Dict[str, List[str]] = {}
    for key in component_mapping.keys():
        m = re.match(r'^\s*(L\d+)', key)
        if not m:
            continue
        base = m.group(1).upper()
        # 必须有"实心"/"空心"或"元件"等样式后缀，才算多版本变体
        if re.search(r'[\(（].*?(实心|空心|元件|填充|空心|实心).*?[\)）]', key) or '元件' in key:
            ambiguous_bases.setdefault(base, []).append(key)

    if not ambiguous_bases:
        return ""

    lines = [
        "\n样式区分规则（重要）：",
    ]
    for base, variants in sorted(ambiguous_bases.items()):
        if len(variants) < 2:
            continue
        lines.append(
            f"- 标识 `{base}` 在映射表中存在多个样式版本：{', '.join(variants)}。"
            "请按图中圆点的填充状态（实心圆/空心圆等）选择完全一致的那一个填入 matched_mapping_key；"
            "不要使用裸的 `" + base + "`。"
        )
    if len(lines) == 1:
        return ""
    lines.append(
        "如果图像样式不清晰难以区分，请在 review_reason 中注明\"样式不确定\"，"
        "matched_mapping_key 留空（不要随意猜）。"
    )
    return "\n".join(lines) + "\n"


def build_prompt_full(component_mapping: Dict[str, Dict[str, str]], matched_keys: List[str] = None) -> str:
    """为指定键构建包含完整映射条目的提示词."""
    if not component_mapping:
        return ""

    if matched_keys:
        mapping_text = "\n参考元件映射表（仅包含匹配到的条目）：\n"
        for idx, key in enumerate(matched_keys, 1):
            if key in component_mapping:
                entry = component_mapping[key]
                mapping_text += f"{idx}. 文字信息：{key}\n"
                mapping_text += f"   line1：{entry.get('line1', '').replace('null', '')}\n"
                mapping_text += f"   line2：{entry.get('line2', '').replace('null', '')}\n"
                mapping_text += f"   line3：{entry.get('line3', '').replace('null', '')}\n"
                mapping_text += f"   line4：{entry.get('line4', '').replace('null', '')}\n"
                mapping_text += f"   备注：{entry.get('note', '').replace('null', '')}\n"
    else:
        mapping_text = "\n参考元件映射表格式（识别时请匹配文字信息和备注）：\n"
        for idx, (text_info, entry) in enumerate(component_mapping.items(), 1):
            mapping_text += f"{idx}. 文字信息：{text_info}\n"
            mapping_text += f"   line1：{entry.get('line1', '').replace('null', '')}\n"
            mapping_text += f"   line2：{entry.get('line2', '').replace('null', '')}\n"
            mapping_text += f"   line3：{entry.get('line3', '').replace('null', '')}\n"
            mapping_text += f"   line4：{entry.get('line4', '').replace('null', '')}\n"
            mapping_text += f"   备注：{entry.get('note', '').replace('null', '')}\n"
    # 与 build_prompt_with_keys_only 保持一致：追加样式区分规则
    style_rule = build_style_disambiguation_rule(component_mapping)
    if style_rule:
        mapping_text += style_rule
    return mapping_text


def normalize_match_key(text: str) -> str:
    """归一化匹配键:去除空格、统一大小写、去除常见装饰符号."""
    if not text:
        return ""
    normalized = text.strip().upper()
    # 去除常见装饰:括号、引号、空格、点
    normalized = re.sub(r'[\s\(\)\[\]\"\'.]+', '', normalized)
    return normalized


def build_slot_annotation_rule(jobs_style: str = "白底黑字") -> str:
    """生成 slot_annotation 规则:LLM 只能返回'有'或'无',由后端按基色翻译.

    LLM 只负责视觉判断"仓位右下角仓号正上方是否有三角形内嵌字母R",
    最终 4 枚举(白底红字/白底黑字/红底白字/黑底白字)由后端 resolve_final_style
    按 jobs.style 基色 + 此标志翻译,避免 LLM 颜色枚举输出与基色不一致.
    """
    base = (jobs_style or "").strip()
    base_desc = "用户选择了'白字'基色(黑底白字)" if base == "黑底白字" else "用户选择了'白底'基色(白底黑字)"
    return (
        f"slot_annotation为三角R标记判断(用户基色:{base_desc})。"
        f"检查仓位图片右下角的仓号(如#3C):如果该仓号**正上方紧挨着**一个"
        f"**三角形(▲)内嵌字母R**的符号(包括'⚠'或带边框的警示三角),"
        f"则slot_annotation**只能填字符串'有'**;否则**只能填字符串'无'**。"
        f"**严禁输出'白底红字'/'白底黑字'/'红底白字'/'黑底白字'等颜色枚举**—颜色由后端按基色翻译,LLM 只输出'有'或'无'。"
        f"**关键判断依据**:三角字母符号必须位于右下角仓号的紧邻上方,"
        f"不是仓号旁边或下方。不要把普通三角箭头或其他三角符号误判为该标记。"
        f"**特别注意:三角内的'R'本身不是元件,不要将其作为元件返回**,"
        f"它只是 slot_annotation 的判断依据。"
    )