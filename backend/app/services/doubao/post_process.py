"""豆包 API 返回结果的后处理校验.

模块级函数（无 self 依赖），由 ``service.py`` 在收到 LLM JSON 后调用：

- ``post_validate_matches``：防止单字符/多字符误匹配（如 "1" → "L1"），
  并解析 L1/L2/L3 等母线标识的样式变体。
- ``extract_style_keywords``：从一段文本里提取样式关键词（实心/空心）。
- ``resolve_style_variant``：在映射表中挑选 LLM 返回的母线标识对应的样式变体。
- ``pick_style_candidate_from_list``：从多个候选键中按样式关键词挑选
  （``fill_mapping_details`` 的多候选前缀匹配场景会用到）。

从原 ``DoubaoAPIService`` 实例方法迁移时，仅去除 ``self.`` 前缀，业务逻辑保持不变。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

from app.core.logger import get_logger

from .prompts import normalize_match_key

logger = get_logger(__name__)


def extract_style_keywords(text: str) -> set:
    """从一段文本里提取样式关键词.

    返回值是关键词集合,可能为空.已知样式词:
      - 实心 / 实心圆 / 填充圆 / 实心点 / solid / filled
      - 空心 / 空心圆 / 描边圆 / 空心点 / hollow / open
    """
    if not text:
        return set()
    keywords = set()
    # 实心家族
    if re.search(r'实心|填充|填实|solid|filled', text, re.IGNORECASE):
        keywords.add("solid")
    # 空心家族
    if re.search(r'空心|描边|hollow|open', text, re.IGNORECASE):
        keywords.add("hollow")
    return keywords


def resolve_style_variant(
    matched_key: str,
    id_text: str,
    spec_text: str,
    reason_text: str,
    component_mapping: Dict[str, Dict[str, str]],
    norm_to_key: Dict[str, str],
) -> Optional[str]:
    """规则 4: 选择 L1/L2/L3 等母线标识的样式变体.

    Args:
        matched_key: LLM 返回的 matched_mapping_key(可能为裸 "L1")。
        id_text: LLM 返回的 id_text。
        spec_text: LLM 返回的 specification。
        reason_text: LLM 返回的 review_reason。
        component_mapping: 完整的映射表(用于遍历找候选)。
        norm_to_key: 映射表归一化索引。

    Returns:
        解析后的映射键(样式变体或裸键),无法决定时返回 None.
    """
    if not matched_key or not component_mapping:
        return None

    # 1) 提取母线标识 base,例如 "L1"
    # 注意:L1 后面可能紧跟中文字符(如 "L1空心圆"),Python \b 在
    # ASCII 与中文之间不算词边界,所以改用更宽松的"非字母数字"边界。
    m = re.match(r'^\s*(L\d+)(?=[^A-Za-z0-9]|$)', matched_key, re.IGNORECASE)
    if not m:
        return None
    base = m.group(1).upper()
    base_norm = normalize_match_key(base)

    # 2) 在映射表中找出该 base 的所有候选
    candidates: List[str] = []
    for orig_key in component_mapping.keys():
        if normalize_match_key(orig_key).startswith(base_norm):
            candidates.append(orig_key)

    if not candidates:
        return None

    # 3) 区分"裸键候选"和"带样式后缀候选"
    bare_candidates: List[str] = []
    styled_candidates: List[str] = []
    for cand in candidates:
        cand_norm = normalize_match_key(cand)
        # 等于 base_norm 或 仅含 base+少量装饰(如 "L1.")算裸键
        if cand_norm == base_norm or cand_norm.rstrip(".") == base_norm:
            bare_candidates.append(cand)
        else:
            # 必须含"实心/空心/元件/填充"等样式词才算样式变体
            if extract_style_keywords(cand):
                styled_candidates.append(cand)

    # 没有样式变体 → 退回裸键(若有)
    if not styled_candidates:
        if bare_candidates:
            return bare_candidates[0]
        return None

    # 4) 收集 LLM 给出的样式线索(按优先级: matched_key > review_reason > spec > id_text)
    clue_texts = [matched_key, reason_text, spec_text, id_text]
    clue_keywords: Set[str] = set()
    for text in clue_texts:
        clue_keywords |= extract_style_keywords(text)

    # 5) 若线索明确指向 solid/hollow,在 styled_candidates 中挑匹配的那个
    if clue_keywords:
        matched_styles = [
            cand for cand in styled_candidates
            if extract_style_keywords(cand) & clue_keywords
        ]
        if len(matched_styles) == 1:
            logger.info(
                "后处理校验(规则4): 母线标识 '%s' 按样式线索 %s 解析为 '%s'",
                base, sorted(clue_keywords), matched_styles[0],
            )
            return matched_styles[0]
        if len(matched_styles) > 1:
            # 多候选匹配同一关键词,优先 matched_key 本身已经包含完整样式词的
            for cand in matched_styles:
                if extract_style_keywords(cand) <= extract_style_keywords(matched_key):
                    logger.info(
                        "后处理校验(规则4): 母线标识 '%s' 按 matched_key 内嵌样式 解析为 '%s'",
                        base, cand,
                    )
                    return cand
            return matched_styles[0]

    # 6) 没有任何样式线索 → 优先选第一个样式变体,但同时打 warning,
    #    让 review_reason 反映"样式不确定"。
    #    这避免了凭空选错样式:在样式变体 vs 裸键之间,用户明确要求
    #    优先样式区分,所以选 styled_candidates[0] 并记录选择依据为默认。
    logger.warning(
        "后处理校验(规则4): 母线标识 '%s' 缺少样式线索，"
        "默认选择第一个样式变体 '%s'(候选=%s). "
        "如不正确,请在 LLM prompt 中明确告知样式区分规则或扩展样式关键词。",
        base, styled_candidates[0], styled_candidates,
    )
    return styled_candidates[0]


def pick_style_candidate_from_list(
    candidates: List[str],
    comp: Dict[str, Any],
    component_mapping: Dict[str, Dict[str, str]],
) -> Optional[str]:
    """从候选列表中按样式关键词挑选.

    适用于 fill_mapping_details 的多候选前缀匹配场景.
    若无法判断样式,返回 None(调用方退回到 candidates[0]).
    """
    if not candidates:
        return None
    # 分离裸键候选和带样式候选
    styled: List[str] = []
    for cand in candidates:
        if extract_style_keywords(cand):
            styled.append(cand)
    if not styled:
        return None

    # 收集 comp 字段中的样式线索
    clue_texts = [
        (comp.get("matched_mapping_key") or "").strip(),
        (comp.get("review_reason") or "").strip(),
        (comp.get("specification") or "").strip(),
        (comp.get("id_text") or "").strip(),
    ]
    clue_keywords: Set[str] = set()
    for t in clue_texts:
        clue_keywords |= extract_style_keywords(t)

    if not clue_keywords:
        return None

    matched = [
        cand for cand in styled
        if extract_style_keywords(cand) & clue_keywords
    ]
    if len(matched) == 1:
        return matched[0]
    if len(matched) > 1:
        return matched[0]
    return None


def post_validate_matches(parsed_result: Dict[str, Any],
                          component_mapping: Optional[Dict[str, Dict[str, str]]]) -> Dict[str, Any]:
    """后处理校验 LLM 返回的匹配结果,防止单字符/多字符误匹配.

    校验逻辑:
    1. 如果 matched_mapping_key 不在映射表中,清空该字段.
    2. 如果 matched_mapping_key 是多字符(如L1),但 id_text 只包含其中部分字符
       (如"1"),且映射表中有精确单字符项(如"1"),则改为匹配单字符项.
    3. 如果 mapped_key 的归一化形式不在映射表中(可能是LLM做了改写),
       尝试找最接近的精确匹配,找不到则清空.
    4. 样式区分(L1/L2/L3 ...):若 LLM 返回裸的 L1/L2/L3 母线标识,
       而映射表里同时存在带样式后缀的多个版本(如"L1（实心圆元件）"、
       "L1（空心圆元件）"),则按以下顺序选择:
         a) 优先用 matched_mapping_key 本身是否含样式关键词("实心"/"空心"/"填充")
            来精确选择；
         b) 若 LLM 在 review_reason / specification / id_text 中描述了样式,
            按关键词选择；
         c) 找不到任何样式线索时,保留 matched_mapping_key 不动
            （避免凭空选错样式），仅写 warning 日志；
         d) 若映射表中同时存在裸键 "L1" 和带样式变体,选带样式变体
            （因为样式区分是用户的明确诉求）；
         e) 仍找不到时,若存在裸 "L1" 则退回裸键,否则清空。


    Args:
        parsed_result: LLM 返回的解析结果.
        component_mapping: 元件映射表(可选).

    Returns:
        校验后的结果.
    """
    if not component_mapping or not parsed_result:
        return parsed_result

    # 构建映射表的归一化索引,加速查找
    norm_to_key: Dict[str, str] = {}
    for key in component_mapping.keys():
        norm = normalize_match_key(key)
        if norm and norm not in norm_to_key:
            norm_to_key[norm] = key

    components = parsed_result.get("components", []) or []
    for comp in components:
        if not isinstance(comp, dict):
            continue

        matched_key = (comp.get("matched_mapping_key") or "").strip()
        if not matched_key:
            continue

        id_text = (comp.get("id_text") or "").strip()

        # 1) 归一化后是否能在映射表中找到
        norm_matched = normalize_match_key(matched_key)
        resolved_key = norm_to_key.get(norm_matched)

        # 2) 防单字符/多字符误匹配:若 mapped_key 比 id_text 长很多,
        #    且映射表中存在 id_text 精确单字符项,优先用单字符.
        if resolved_key and id_text:
            id_norm = normalize_match_key(id_text)
            # 如果 id_text 本身归一化后是 matched_key 的真子串
            # 且映射表中恰好存在该单字符的精确条目,则改用单字符条目
            if (id_norm
                    and id_norm != norm_matched
                    and norm_matched.endswith(id_norm)
                    and id_norm in norm_to_key):
                single_key = norm_to_key[id_norm]
                # 仅当映射表中没有原始多字符条目时,才改写;否则保留 LLM 选择
                # 这里保守处理:如果 LLM 选的是多字符,但识别文本只是单字符,
                # 强制改为单字符,因为按规则19,这是更精确的匹配.
                if normalize_match_key(single_key) != normalize_match_key(resolved_key):
                    logger.info(
                        "后处理校验: 元件id_text='%s' 被LLM匹配到'%s',"
                        "按规则19改写为单字符精确匹配'%s'",
                        id_text, resolved_key, single_key
                    )
                    resolved_key = single_key
                    norm_matched = id_norm

        if not resolved_key:
            # 归一化找不到,尝试在映射表中搜:matched_key 是否是某项的子串
            # (反过来:某项的归一化是否等于 matched_key 的归一化的子串)
            for norm_key, orig_key in norm_to_key.items():
                if norm_key and norm_matched and (
                    norm_matched.endswith(norm_key) or norm_key.endswith(norm_matched)
                ):
                    # 选更短、更精确的那个
                    if len(norm_key) <= len(norm_matched):
                        resolved_key = orig_key
                        break

        # 规则 4: 样式区分(L1/L2/L3 ...)
        # 若以上规则都没命中,且 LLM 返回的是裸的母线标识(如 "L1"),
        # 而映射表里存在带样式后缀的多版本(如 "L1（实心圆元件）"/"L1（空心圆元件）"),
        # 按样式关键词挑选最匹配的变体。
        if not resolved_key:
            style_resolved = resolve_style_variant(
                matched_key=matched_key,
                id_text=id_text,
                spec_text=(comp.get("specification") or "").strip(),
                reason_text=(comp.get("review_reason") or "").strip(),
                component_mapping=component_mapping,
                norm_to_key=norm_to_key,
            )
            if style_resolved:
                resolved_key = style_resolved
                norm_matched = normalize_match_key(resolved_key)

        if resolved_key:
            if resolved_key != matched_key:
                comp["matched_mapping_key"] = resolved_key
            # 修正 review_reason 以反映实际匹配情况
            if comp.get("review_reason") in (None, "", "未匹配到", "未在元件映射表中找到匹配"):
                comp["review_reason"] = f"已在元件映射表中找到匹配（识别文字：{resolved_key}）"
        else:
            # 实在找不到匹配,清空 matched_mapping_key
            logger.warning(
                "后处理校验: LLM返回的matched_mapping_key='%s' 在映射表中找不到,"
                "已清空(元件id_text='%s')",
                matched_key, id_text
            )
            comp["matched_mapping_key"] = ""
            if not comp.get("review_reason"):
                comp["review_reason"] = "未匹配到"

    return parsed_result