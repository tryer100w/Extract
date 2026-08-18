"""元件映射后填充（line1-line4 来自映射表）.

承载:
- ``fill_mapping_details``：从映射表填充每个识别元件的 line1-line4 + 校正 review_reason。
- ``find_mapping_key``：类型模糊匹配（忽略电流/电压参数）。
- ``apply_mapping_entry``：把单条映射条目应用到元件 dict。
- ``filter_chinese_chars``：移除中文字符的辅助函数（apply_mapping_entry 等场景共用）。

2026-08 重构：原 ``DoubaoAPIService`` 类内的 ``fill_mapping_details`` / ``_find_mapping_key`` /
``_apply_mapping_entry`` 迁入本模块，业务逻辑完全保留（仍是模块函数）。

调用方：
  - slot_detection.detect_single_slot / detect_multiple_slots（通过旧路径 shim）
  - excel_export 等

依赖：``app.services.doubao.post_process.pick_style_candidate_from_list`` 在
``fill_mapping_details`` 函数体内延迟 import，避免 component ↔ doubao 循环依赖。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from app.core.logger import get_logger

logger = get_logger(__name__)


def filter_chinese_chars(text: str) -> str:
    """过滤掉中文字符，保留英文、数字和符号.

    源自 doubao_api_service（旧名带下划线）；公共契约后由 component 子包提供。
    """
    if not text:
        return ""
    filtered = re.sub(r'[\u4e00-\u9fff\u3400-\u4dbf]', '', text)
    filtered = re.sub(r'\s+', ' ', filtered).strip()
    return filtered


def fill_mapping_details(results: Dict[str, Dict[str, Any]],
                         component_mapping: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, Any]]:
    """Fill line1-line4 details from component mapping based on matched_mapping_key.

    原 DoubaoAPIService.fill_mapping_details 实例方法迁移为模块函数,
    业务逻辑完全一致；不依赖 self。

    Args:
        results: Dictionary of extraction results from multi-slot API.
        component_mapping: Component mapping table.

    Returns:
        Results with line1-line4 filled in from mapping table.
    """
    # 延迟 import 避免 component ↔ doubao 循环依赖
    from app.services.doubao.post_process import pick_style_candidate_from_list

    if not component_mapping:
        return results

    for slot_id, result in results.items():
        components = result.get("components", [])
        # 过滤后保留的组件
        filtered_components = []
        for comp in components:
            # 防御性过滤：只有当四个文字字段（specification / line_name / id_text / matched_mapping_key）
            # 全部为空时，才视为"无文字标识的纯几何符号"，不是元件。
            # 单字符如 T/N/E/H 也是有效元件标识（L1/L2/L3 中的 L.T 实际为 L 和 T 两个独立指示灯），
            # 不能仅凭字段长度过短就过滤。
            raw_texts = [
                (comp.get("specification") or "").strip(),
                (comp.get("line_name") or "").strip(),
                (comp.get("id_text") or "").strip(),
                (comp.get("matched_mapping_key") or "").strip(),
            ]
            if not any(raw_texts):
                comp["review_reason"] = "非元件标识"
                logger.info(f"fill_mapping_details 过滤非元件（无文字标识）: spec='{comp.get('specification', '')}', line_name='{comp.get('line_name', '')}'")
                # 仍然保留，作为已分类的"非元件标识"，便于前端过滤或展示
                filtered_components.append(comp)
                continue

            matched_key = comp.get("matched_mapping_key", "").strip()
            mapping_entry = None

            # 规则（白名单精确匹配）：当 matched_key 是高频指示灯/单字符标识时，
            # 强制用 matched_key 在映射表里做大小写无关的精确匹配，覆盖后续所有回退逻辑，
            # 避免 LLM 把 "3" 错误匹配到键为 "1" 的条目。
            _EXACT_KEY_WHITELIST = {"1", "2", "3", "4", "L.T.", "T", "H"}
            if matched_key and matched_key.upper() in {k.upper() for k in _EXACT_KEY_WHITELIST}:
                for actual_key in component_mapping:
                    if matched_key.strip().upper() == actual_key.strip().upper():
                        mapping_entry = component_mapping[actual_key]
                        matched_key = actual_key
                        logger.info(
                            f"fill_mapping_details 白名单精确匹配: matched_key='{matched_key}' -> 强制命中"
                        )
                        break

            if matched_key and matched_key in component_mapping:
                mapping_entry = component_mapping[matched_key]
            elif matched_key:
                for actual_key in component_mapping:
                    if matched_key.strip().upper() == actual_key.strip().upper():
                        mapping_entry = component_mapping[actual_key]
                        matched_key = actual_key
                        break

            # 即使 LLM 的 matched_mapping_key 在映射表中找到了，也要检查 id_text / specification
            # 是否本身就是一个更精确的映射键。例如 id_text='1' 但 LLM 返回 matched_key='L1（空心圆元件）'，
            # 此时应优先使用 '1' 而非 'L1（xxx）'。
            if mapping_entry:
                for field in ("id_text", "specification"):
                    candidate = (comp.get(field, "") or "").strip()
                    if candidate and candidate in component_mapping and candidate != matched_key:
                        # 候选键更短（≤3 字符）且当前匹配键更长 → 候选键更精确
                        if len(candidate) <= 3 and len(matched_key) > len(candidate):
                            logger.info(
                                f"fill_mapping_details {field} 优先: "
                                f"'{field}'='{candidate}' 替代 matched_key='{matched_key}'（候选键更精确）"
                            )
                            mapping_entry = component_mapping[candidate]
                            matched_key = candidate
                            break

            if not mapping_entry:
                # 回退：当 LLM 返回的 matched_mapping_key 在映射表中找不到时（如 LLM 把 id_text='1' 错配为 '50'），
                # 直接用 id_text / specification 作为键在映射表中精确查找
                for field in ("id_text", "specification"):
                    candidate = (comp.get(field, "") or "").strip()
                    if candidate and candidate in component_mapping:
                        mapping_entry = component_mapping[candidate]
                        matched_key = candidate
                        logger.info(f"fill_mapping_details id/spec 回退匹配: '{field}'='{candidate}' -> 映射表直接命中")
                        break

            if not mapping_entry:
                # 回退：从 review_reason 中提取 LLM 识别的文字信息（格式如"已在元件映射表中找到匹配（文字信息：xxx）"）
                # 当 id_text / specification 为空或不是映射键，但 review_reason 里包含了有效的文字标识时使用
                reason = (comp.get("review_reason") or "").strip()
                reason_match = re.search(r'文字信息[：:]\s*(.+?)[）\)]', reason)
                if reason_match:
                    reason_key = reason_match.group(1).strip()
                    if reason_key and reason_key in component_mapping:
                        mapping_entry = component_mapping[reason_key]
                        matched_key = reason_key
                        logger.info(f"fill_mapping_details review_reason 回退匹配: 提取'{reason_key}' -> 映射表直接命中")
                    elif reason_key:
                        # 提取的键不在映射表中，尝试大小写模糊匹配
                        for actual_key in component_mapping:
                            if reason_key.upper() == actual_key.strip().upper():
                                mapping_entry = component_mapping[actual_key]
                                matched_key = actual_key
                                logger.info(f"fill_mapping_details review_reason 回退匹配(大小写): '{reason_key}' -> '{actual_key}'")
                                break

            if not mapping_entry:
                # 回退：specification 不以 FOR/FROM 结尾时，尝试追加 ' FOR' 再匹配
                # 如 LLM 返回 '100A TPN ACB'，映射表键为 '100A TPN ACB FOR'
                spec = (comp.get("specification") or "").strip()
                if spec and not re.search(r'\b(FOR|FROM)\s*$', spec, re.IGNORECASE):
                    spec_for = spec + " FOR"
                    if spec_for in component_mapping:
                        mapping_entry = component_mapping[spec_for]
                        matched_key = spec_for
                        logger.info(f"fill_mapping_details 追加 FOR 回退匹配: '{spec}' -> '{spec_for}'")
                    else:
                        # 电流值可能不同（如 1000A vs 100A），去掉电流后再试
                        spec_stripped = re.sub(r'\d+[AV]', '', spec).strip()
                        spec_stripped = ' '.join(spec_stripped.split())
                        if spec_stripped:
                            for mk in component_mapping:
                                mk_stripped = re.sub(r'\d+[AV]', '', mk).strip()
                                mk_stripped = ' '.join(mk_stripped.split())
                                if spec_stripped.upper() + " FOR" == mk_stripped.upper():
                                    mapping_entry = component_mapping[mk]
                                    matched_key = mk
                                    logger.info(f"fill_mapping_details 追加 FOR 回退匹配(去电流): '{spec}' -> '{mk}'")
                                    break

            if not mapping_entry:
                # 尝试用其他字段作为前缀匹配的种子（matched_mapping_key 可能为空，但 T 等短标识可能写在 specification/id_text/line_name）
                prefix_seed = matched_key.strip() if matched_key else ""
                if not prefix_seed:
                    for field in ("specification", "id_text", "line_name"):
                        candidate = (comp.get(field, "") or "").strip()
                        if candidate and len(candidate) <= 5:
                            prefix_seed = candidate
                            break
                # 尝试前缀匹配：API 返回短标识符（如 "L1"），映射表 key 是完整名称（如 "L1（实心圆元件））")
                if prefix_seed and len(prefix_seed) <= 5:
                    seed_upper = prefix_seed.strip().upper()
                    candidates = []
                    for mk in component_mapping:
                        if mk.strip().upper().startswith(seed_upper):
                            candidates.append(mk)
                    if len(candidates) == 1:
                        mapping_entry = component_mapping[candidates[0]]
                        matched_key = candidates[0]
                        logger.info(f"fill_mapping_details 前缀匹配: '{matched_key}' -> '{candidates[0]}'")
                    elif len(candidates) > 1:
                        # 多个候选时,按样式关键词(L1（实心圆）/ L1（空心圆）)挑选;
                        # 没有线索时退回首候选并 warning,不再盲选。
                        style_pick = pick_style_candidate_from_list(
                            candidates, comp, component_mapping,
                        )
                        best_candidate = style_pick or candidates[0]
                        mapping_entry = component_mapping[best_candidate]
                        matched_key = best_candidate
                        # 回写到 comp,保证 matched_mapping_key 字段真实反映匹配结果
                        comp["matched_mapping_key"] = best_candidate
                        logger.info(
                            f"fill_mapping_details 前缀匹配(多候选): "
                            f"'{matched_key}' -> '{best_candidate}' "
                            f"(共 {len(candidates)} 个候选,样式挑选={bool(style_pick)})"
                        )

            if not mapping_entry:
                fuzzy_key = find_mapping_key(comp, component_mapping)
                if fuzzy_key:
                    mapping_entry = component_mapping[fuzzy_key]
                    matched_key = fuzzy_key
                    logger.info(f"fill_mapping_details 类型模糊匹配: '{comp.get('specification', '')}' -> '{fuzzy_key}'")

            if mapping_entry:
                # 记录映射条目详情用于调试
                logger.info(f"fill_mapping_details 匹配成功: matched_key='{matched_key}', "
                           f"mapping line1='{mapping_entry.get('line1', '')}', "
                           f"line2='{mapping_entry.get('line2', '')}', "
                           f"line3='{mapping_entry.get('line3', '')}', "
                           f"line4='{mapping_entry.get('line4', '')}'")

                # 关键：检测阶段已经通过 component_mapping dict[text_info] 命中条目,
                # mapping_entry 自带 id（component_mappings.id）。这里直接把它写到
                # comp.mapping_id, 供下游(single_slot/batch/pipeline/save_component_review)
                # 用 (component_detections.id, mapping_id) 一对直接写 Redis,
                # 不再做任何 matched_mapping_key 反查。
                try:
                    comp["mapping_id"] = int(mapping_entry["id"]) if mapping_entry.get("id") is not None else None
                except (TypeError, ValueError):
                    comp["mapping_id"] = None

                apply_mapping_entry(comp, mapping_entry, matched_key)

                # 验证填充结果
                logger.info(f"fill_mapping_details 填充结果: comp line1='{comp.get('line1', '')}', "
                           f"line2='{comp.get('line2', '')}', "
                           f"line3='{comp.get('line3', '')}', "
                           f"line4='{comp.get('line4', '')}'")
            else:
                # 诊断日志：打印未匹配元件的关键字段，方便排查为什么映射表中找不到
                logger.info(
                    f"fill_mapping_details 未匹配到映射条目: "
                    f"matched_mapping_key='{comp.get('matched_mapping_key', '')}', "
                    f"specification='{comp.get('specification', '')}', "
                    f"id_text='{comp.get('id_text', '')}', "
                    f"line_name='{comp.get('line_name', '')}', "
                    f"review_reason='{comp.get('review_reason', '')}'"
                )
                if not comp.get("review_reason"):
                    comp["review_reason"] = "未匹配到"

                if comp.get("specification") and not comp.get("line1"):
                    comp["line1"] = comp["specification"]

                if not comp.get("top_left_corner"):
                    comp["top_left_corner"] = comp.get("id_text", "")

            # 保留 comp["top_right_corner"] 的值，不做强制清空
            filtered_components.append(comp)

        result["components"] = filtered_components

    return results


def find_mapping_key(comp: Dict[str, Any],
                     component_mapping: Dict[str, Dict[str, str]]) -> Optional[str]:
    """尝试通过元件类型匹配（忽略电流/电压参数）找到映射项.

    原 DoubaoAPIService._find_mapping_key 实例方法迁移为模块函数。

    模糊匹配规则：
    1. 去除电流/电压数值后，按单词级别匹配
    2. 要求至少有一个完整单词相同才触发模糊匹配
    3. 中文字符要求至少2个连续字符相同
    4. 英文子串匹配要求至少2个连续字符相同
    """
    def _split_tokens(text: str) -> list:
        """将文本拆分为token（英文单词 + 中文字符块）."""
        text = text.strip().upper()
        # 匹配英文单词（字母数字组合）或连续中文字符
        tokens = re.findall(r'[A-Z][A-Z0-9/\-\.]*|[\u4e00-\u9fff]+', text)
        return [t.strip() for t in tokens if t.strip()]

    def _has_chinese_consecutive(s1: str, s2: str, min_len: int = 2) -> bool:
        """检查中文字符部分是否存在至少min_len个连续相同字符."""
        cn1 = re.sub(r'[^\u4e00-\u9fff]', '', s1)
        cn2 = re.sub(r'[^\u4e00-\u9fff]', '', s2)
        if len(cn1) < min_len or len(cn2) < min_len:
            return False
        for i in range(len(cn1) - min_len + 1):
            if cn1[i:i + min_len] in cn2:
                return True
        return False

    def _extract_english(s: str) -> str:
        """提取字符串中的连续英文字母，忽略中文、数字、空格等。"""
        return ''.join(re.findall(r'[A-Z]+', s.upper()))

    def _has_consecutive_match(s1: str, s2: str, min_len: int = 2) -> bool:
        """检查是否存在至少min_len个连续英文字母相同（忽略中文、数字、空格）。"""
        eng1 = _extract_english(s1)
        eng2 = _extract_english(s2)
        if len(eng1) < min_len or len(eng2) < min_len:
            return False
        for i in range(len(eng1) - min_len + 1):
            if eng1[i:i + min_len] in eng2:
                return True
        return False

    for field in ["specification", "matched_mapping_key", "id_text"]:
        field_value = comp.get(field, "").strip()
        if not field_value:
            continue

        # 去除电流/电压数值
        type_keywords = re.sub(r'\d+[AV]', '', field_value).strip().upper()
        type_keywords = ' '.join(type_keywords.split())

        if not type_keywords or len(type_keywords.replace(' ', '')) < 3:
            continue

        field_tokens = _split_tokens(type_keywords)
        if not field_tokens:
            continue

        best_key = None
        best_type_score = 0

        for mapping_key in component_mapping:
            normalized_map_key = mapping_key.strip().upper()
            map_type_keywords = re.sub(r'\d+[AV]', '', normalized_map_key).strip()
            map_type_keywords = ' '.join(map_type_keywords.split())

            if not map_type_keywords:
                continue

            # 完全相等直接返回
            if type_keywords == map_type_keywords:
                return mapping_key

            map_tokens = _split_tokens(map_type_keywords)
            if not map_tokens:
                continue

            # 计算共同token（完整单词匹配）
            common_tokens = set(field_tokens) & set(map_tokens)
            # 过滤掉过短的token（少于3个字符的不算有效匹配）
            meaningful_common = {t for t in common_tokens if len(t) >= 3}

            if not meaningful_common:
                # 检查中文部分是否有连续3字符匹配
                if _has_chinese_consecutive(type_keywords, map_type_keywords):
                    cn_score = 3
                    if cn_score > best_type_score:
                        best_type_score = cn_score
                        best_key = mapping_key
                # 检查是否有连续3个英文字符匹配
                elif _has_consecutive_match(type_keywords, map_type_keywords):
                    en_score = 3
                    if en_score > best_type_score:
                        best_type_score = en_score
                        best_key = mapping_key
                continue

            # 有完整单词共同时，计算匹配分数
            score = sum(len(t) for t in meaningful_common)

            # 包含关系加分（要求至少3个连续字符匹配）
            if _has_consecutive_match(type_keywords, map_type_keywords):
                score += 5

            # 中文连续匹配加分
            if _has_chinese_consecutive(type_keywords, map_type_keywords):
                score += 2

            # 匹配率惩罚：如果共同token占field_tokens比例过低，降低分数
            match_ratio = len(meaningful_common) / len(field_tokens) if field_tokens else 0
            if match_ratio < 0.3:
                score = score // 2

            if score > best_type_score:
                best_type_score = score
                best_key = mapping_key

        # 要求至少匹配到一个3字符以上的完整单词，或中文连续3字符匹配
        if best_key and best_type_score >= 3:
            return best_key

    return None


def apply_mapping_entry(comp: Dict[str, Any],
                        mapping_entry: Dict[str, str],
                        matched_key: str,
                        specification: str = "") -> Dict[str, Any]:
    """应用映射表条目到元件数据.

    原 DoubaoAPIService._apply_mapping_entry 实例方法迁移为模块函数。
    """
    map_line1 = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
    map_line2 = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
    map_line3 = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
    map_line4 = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")

    spec = specification or comp.get("specification", "")

    # 电流数值替换：将映射表中的电流值替换为实际检测到的值
    current_match = re.search(r'(\d+A)', spec)
    if current_match:
        actual_current = current_match.group(1)
        lines = [map_line1, map_line2, map_line3, map_line4]
        for i, line in enumerate(lines):
            if re.search(r'\d+A', line):
                lines[i] = re.sub(r'\d+A', actual_current, line)
        map_line1, map_line2, map_line3, map_line4 = lines

    # 电压数值替换：将映射表中的电压值替换为实际检测到的值
    voltage_match = re.search(r'(\d+V)', spec)
    if voltage_match:
        actual_voltage = voltage_match.group(1)
        lines = [map_line1, map_line2, map_line3, map_line4]
        for i, line in enumerate(lines):
            if re.search(r'\d+V', line):
                lines[i] = re.sub(r'\d+V', actual_voltage, line)
        map_line1, map_line2, map_line3, map_line4 = lines

    comp["line1"] = map_line1
    comp["line2"] = map_line2
    comp["line3"] = map_line3
    comp["line4"] = map_line4
    # 线路名（top_right_corner）与仓号一样由LLM直接识别透传，不做清空

    # 匹配成功时强制覆盖 review_reason（避免大模型返回的"未匹配到"残留）
    comp["review_reason"] = "已在元件映射表中找到匹配"
    return comp