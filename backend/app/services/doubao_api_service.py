"""豆包 Seed 1.6 视觉 API 服务，用于从仓位图片提取元件信息."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import ssl

import httpx
from openai import AsyncOpenAI, OpenAI

from app.core.logger import get_logger
from app.utils.llm_json_parser import try_parse_llm_json

logger = get_logger(__name__)


def _filter_chinese_chars(text: str) -> str:
    """过滤掉中文字符，保留英文、数字和符号.
    
    Args:
        text: 原始文本
        
    Returns:
        过滤后的文本（仅包含英文、数字和常用符号）
    """
    if not text:
        return ""
    # 移除所有中文字符（包括简体和繁体）
    filtered = re.sub(r'[\u4e00-\u9fff\u3400-\u4dbf]', '', text)
    # 清理多余的空格
    filtered = re.sub(r'\s+', ' ', filtered).strip()
    return filtered


class DoubaoAPIError(Exception):
    """豆包 API 调用失败时抛出."""
    pass


class DoubaoAPIService:
    """调用豆包 Seed 1.6 视觉 API 提取元件信息的服务."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://ark.cn-beijing.volces.com/api/v3",
        use_async: bool = False,
    ):
        """初始化豆包 API service.

        Args:
            api_key: 豆包 API 密钥.
            base_url: 豆包 API 基础 URL.
            use_async: 是否同时构造异步客户端（AsyncOpenAI + httpx.AsyncClient）。
                同步客户端始终构造（保留向后兼容）；异步客户端供路由层
                `await *_async(...)` 入口使用。
        """
        self.api_key = api_key
        self.base_url = base_url
        ssl._create_default_https_context = ssl._create_unverified_context
        # 同步客户端始终保留，pipeline_service / mq_consumer / 后台 BackgroundTasks
        # 等同步调用方仍走 self.client.responses.create
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=httpx.Client(
                proxy="http://58.220.95.32:80",
                timeout=httpx.Timeout(300.0, read=300.0),
                verify=False,
            ),
        )
        self.async_client: Optional[AsyncOpenAI] = None
        if use_async:
            self.async_client = AsyncOpenAI(
                base_url=base_url,
                api_key=api_key,
                http_client=httpx.AsyncClient(
                    proxy="http://58.220.95.32:80",
                    timeout=httpx.Timeout(300.0, read=300.0),
                    verify=False,
                ),
            )

    def _build_prompt_with_keys_only(self, component_mapping: Dict[str, Dict[str, str]]) -> str:
        """构建仅包含映射键的提示词（第一阶段，不含 line1-line4 详情）."""
        if not component_mapping:
            return ""
        keys_text = "\n参考元件映射表关键字（仅用于匹配，匹配成功后后台填充详细信息）：\n"
        for idx, key in enumerate(component_mapping.keys(), 1):
            keys_text += f"{idx}. {key}\n"
        # 如果映射表中存在带样式后缀的母线标识(L1/L2/L3 等)多版本，
        # 追加样式区分规则，让 LLM 按图像中的实际样式选择完整键名。
        style_rule = self._build_style_disambiguation_rule(component_mapping)
        if style_rule:
            keys_text += style_rule
        return keys_text

    def _build_style_disambiguation_rule(
        self, component_mapping: Dict[str, Dict[str, str]]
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

    def _build_prompt_full(self, component_mapping: Dict[str, Dict[str, str]], matched_keys: List[str] = None) -> str:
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
        # 与 _build_prompt_with_keys_only 保持一致：追加样式区分规则
        style_rule = self._build_style_disambiguation_rule(component_mapping)
        if style_rule:
            mapping_text += style_rule
        return mapping_text

    def _extract_json_from_response(self, content: str) -> Optional[Dict]:
        """从 API 响应中提取 JSON（委托给统一解析器，失败返回 None）."""
        return try_parse_llm_json(content)

    def _normalize_match_key(self, text: str) -> str:
        """归一化匹配键:去除空格、统一大小写、去除常见装饰符号."""
        if not text:
            return ""
        normalized = text.strip().upper()
        # 去除常见装饰:括号、引号、空格、点
        normalized = re.sub(r'[\s\(\)\[\]\"\'.]+', '', normalized)
        return normalized

    def _post_validate_matches(self, parsed_result: Dict[str, Any],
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
            norm = self._normalize_match_key(key)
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
            norm_matched = self._normalize_match_key(matched_key)
            resolved_key = norm_to_key.get(norm_matched)

            # 2) 防单字符/多字符误匹配:若 mapped_key 比 id_text 长很多,
            #    且映射表中存在 id_text 精确单字符项,优先用单字符.
            if resolved_key and id_text:
                id_norm = self._normalize_match_key(id_text)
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
                    if self._normalize_match_key(single_key) != self._normalize_match_key(resolved_key):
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
                style_resolved = self._resolve_style_variant(
                    matched_key=matched_key,
                    id_text=id_text,
                    spec_text=(comp.get("specification") or "").strip(),
                    reason_text=(comp.get("review_reason") or "").strip(),
                    component_mapping=component_mapping,
                    norm_to_key=norm_to_key,
                )
                if style_resolved:
                    resolved_key = style_resolved
                    norm_matched = self._normalize_match_key(resolved_key)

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

    @staticmethod
    def _extract_style_keywords(text: str) -> set:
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

    def _resolve_style_variant(
        self,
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
        base_norm = self._normalize_match_key(base)

        # 2) 在映射表中找出该 base 的所有候选
        candidates: List[str] = []
        for orig_key in component_mapping.keys():
            if self._normalize_match_key(orig_key).startswith(base_norm):
                candidates.append(orig_key)

        if not candidates:
            return None

        # 3) 区分"裸键候选"和"带样式后缀候选"
        bare_candidates: List[str] = []
        styled_candidates: List[str] = []
        for cand in candidates:
            cand_norm = self._normalize_match_key(cand)
            # 等于 base_norm 或 仅含 base+少量装饰(如 "L1.")算裸键
            if cand_norm == base_norm or cand_norm.rstrip(".") == base_norm:
                bare_candidates.append(cand)
            else:
                # 必须含"实心/空心/元件/填充"等样式词才算样式变体
                if self._extract_style_keywords(cand):
                    styled_candidates.append(cand)

        # 没有样式变体 → 退回裸键(若有)
        if not styled_candidates:
            if bare_candidates:
                return bare_candidates[0]
            return None

        # 4) 收集 LLM 给出的样式线索(按优先级: matched_key > review_reason > spec > id_text)
        clue_texts = [matched_key, reason_text, spec_text, id_text]
        clue_keywords: set = set()
        for text in clue_texts:
            clue_keywords |= self._extract_style_keywords(text)

        # 5) 若线索明确指向 solid/hollow,在 styled_candidates 中挑匹配的那个
        if clue_keywords:
            matched_styles = [
                cand for cand in styled_candidates
                if self._extract_style_keywords(cand) & clue_keywords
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
                    if self._extract_style_keywords(cand) <= self._extract_style_keywords(matched_key):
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

    def _pick_style_candidate_from_list(
        self,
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
            if self._extract_style_keywords(cand):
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
        clue_keywords: set = set()
        for t in clue_texts:
            clue_keywords |= self._extract_style_keywords(t)

        if not clue_keywords:
            return None

        matched = [
            cand for cand in styled
            if self._extract_style_keywords(cand) & clue_keywords
        ]
        if len(matched) == 1:
            return matched[0]
        if len(matched) > 1:
            return matched[0]
        return None

    def _build_slot_annotation_rule(self, jobs_style: str = "白底黑字") -> str:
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

    def extract_components_from_image(self, image_path: Path, component_mapping: Dict[str, Dict[str, str]] = None,
                                     use_keys_only: bool = False, matched_keys: List[str] = None,
                                     extra_hint: str = "", jobs_style: str = "白底黑字") -> Dict[str, Any]:
        """使用豆包 Seed 1.6 视觉 API 从仓位图片提取元件信息（同步入口）.

        参数:
            image_path: 仓位裁剪图片的路径.
            component_mapping: 可选的元件映射字典作为参考.
            use_keys_only: 如果为 True，仅发送映射键以减少 token.
            matched_keys: 如果提供，仅发送这些键的完整详情.
            jobs_style: 用户上传时选择的基色('白底黑字'/'黑底白字').

        返回:
            包含提取元件信息的 JSON 格式字典.
        """
        return self._extract_components_from_image_impl(
            client=self.client,
            image_path=image_path,
            component_mapping=component_mapping,
            use_keys_only=use_keys_only,
            matched_keys=matched_keys,
            extra_hint=extra_hint,
            jobs_style=jobs_style,
        )

    async def extract_components_from_image_async(
        self,
        image_path: Path,
        component_mapping: Dict[str, Dict[str, str]] = None,
        use_keys_only: bool = False,
        matched_keys: List[str] = None,
        extra_hint: str = "",
        jobs_style: str = "白底黑字",
    ) -> Dict[str, Any]:
        """异步单图识别入口：使用 AsyncOpenAI + httpx.AsyncClient，不阻塞事件循环.

        与同步版 extract_components_from_image 共享 prompt / 后处理 / retry 逻辑；
        唯一区别是 HTTP 客户端为 async 版，retry 中 sleep 改为 await asyncio.sleep。
        """
        if self.async_client is None:
            raise RuntimeError(
                "DoubaoAPIService.async_client 未构造，请传入 use_async=True 创建实例。"
            )
        return await self._extract_components_from_image_impl_async(
            client=self.async_client,
            image_path=image_path,
            component_mapping=component_mapping,
            use_keys_only=use_keys_only,
            matched_keys=matched_keys,
            extra_hint=extra_hint,
            jobs_style=jobs_style,
        )

    def _extract_components_from_image_impl(
        self,
        client: OpenAI,
        image_path: Path,
        component_mapping: Dict[str, Dict[str, str]] = None,
        use_keys_only: bool = False,
        matched_keys: List[str] = None,
        extra_hint: str = "",
        jobs_style: str = "白底黑字",
    ) -> Dict[str, Any]:
        """单图识别的同步实现. 由 extract_components_from_image 调用."""
        if not image_path.exists():
            return {"error": "Image file not found", "components": []}

        try:
            with open(image_path, "rb") as f:
                image_bytes = f.read()
            image_base64 = base64.b64encode(image_bytes).decode("utf-8")
        except Exception as exc:
            return {"error": f"Failed to read image: {str(exc)}", "components": []}

        if use_keys_only:
            mapping_text = self._build_prompt_with_keys_only(component_mapping)
        elif matched_keys:
            mapping_text = self._build_prompt_full(component_mapping, matched_keys)
        else:
            mapping_text = self._build_prompt_full(component_mapping)

        slot_annotation_rule = self._build_slot_annotation_rule(jobs_style)

        prompt = f"""你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息，特别注意右下角的公共仓号的识别，不要识别错了或漏了。

重要规则：
1. top_left_corner为该元件自己的仓号。**仓号必须是'# + 数字 + 大写字母'的格式（如#3B、#12A），不符合此格式的文本绝对不能当作仓号**。**每个元件必须独立判断**：先看该元件正下方或元件内部是否有符合'#数字+字母'格式的仓号（包括(#3B)这样被括号包起来的形式），若有则该元件top_left_corner就填它（去掉括号后只保留#3B）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的整体仓号（必须也是'#数字+字母'格式）。**绝对不要把仓位右下角的仓号统一写到所有元件**，必须逐个元件独立判断。**如果某处文本不是'#数字+字母'格式，即使它紧挨着元件，也不能视为仓号**
2. specification必须返回精简后的规格型号，只保留电流数值（如3200A）、极数（4 POLE/TPN/DP）和元件类型（ACB/MCCB/F/SW/SWITCH），去掉D.O.T.、括号内容（如(SECTION)、(ACB-5)）、SET AT 3000A、SECTION等描述性内容；如果型号文字中有FOR或FROM，只保留FOR/FROM本身，后面的内容不要返回。示例：'3200A 4 POLE D.O.T. ACB (SECTION) (ACB-5) (SET AT 3000A) (SECTION)'应返回'3200A 4 POLE ACB'
3. {slot_annotation_rule}
4. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
5. 优先在参考元件映射表里找到匹配：如果能找到匹配，matched_mapping_key填写匹配到的关键字；如果找不到精确匹配，也返回识别到的内容
6. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件，特别是像L1、L2、L3、H、T、1、2、3、4、L.T等小型元件或单字符元件
8. 对于L1、L2、L3等小型元件，必须仔细区分它们的特征（如BEFORE SW.实心黑色圆形、AFTER SW.空心白色圆形等），并在映射表中找到精确匹配
9. 对于指示灯类元件（1、2、3、4、N、E、H、T、PO、RUN、STOP等），必须仔细查看图片中的文字标识
10. 如果在映射表中找到了匹配，matched_mapping_key必须与映射表中的关键字完全一致；line1-line4暂时留空，后台会自动填充
11. 电流电压数值匹配规则：对于800A、630A、400A、160A、100V、200V等电流电压数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流电压数值不同，则视为匹配成功，使用图片中识别到的实际电流电压数值替换映射表中的数值
12. 不要返回不存在的元件信息
13. 注意，仓号格式只能是'#'+数字+字母，如'#1H'、'#2A'等
14. 被矩形包围的'A'和'V'不要识别为电流表和电压表。
15. 没有文字标识的纯几何符号（如孤立的空心圆、实心圆、方块、线条等）不是元件，不要识别为元件。元件必须能辨识出文字信息（编号、名称、规格等），仅有几何形状但无可识别文字的不应输出。
16. 必须在元件旁或元件内能识别到文字信息，才认定为元件。图片中常见的断路器开关符号（空心圆带斜线）若无文字标识不应输出。
17. 严格精确匹配原则（重要）：matched_mapping_key 必须与元件旁/内识别到的文字**完全一致**。
   - 若元件旁只能辨识出"1"，就必须匹配"1"，绝不能匹配到包含"1"作为子串的更长标签（如"L1"、"H1"、"T1"、"11"等）。
   - 若元件旁只能辨识出"L"，就必须匹配"L"，绝不能匹配到"L1"、"L2"、"L3"等。
   - 若元件旁只能辨识出"N"，就必须匹配"N"，绝不能匹配到其他包含"N"的标签。
   - 禁止自行组合、扩展、补全或截断文字。例如元件旁只看到一个"1"字符，绝不能输出"L1"或"1A"等。
   - 单字符元件（1、2、3、4、N、E、H、T、L、R、S、O、P 等）和多字符元件（如L1、L2、L3、H1、T1）是独立条目，必须按视觉识别到的实际字符精确匹配，不得相互替代。
18. 单字符优先规则：当元件旁只显示一个字符时，该字符就是完整的元件标识，不要因为旁边有L1/L2/L3等同组元件就自动推断成"L"+数字的组合。L1/L2/L3 的匹配需要元件旁明确出现"L+数字"的组合文字（如"L1"），单独出现"1"不构成L1的匹配依据。
19. 单独的文字"M"不是元件标识（不要把"M"作为独立元件返回）。如必须需要"M"组合（如"MCCB"、"M/SW"等），需要元件旁明确出现"MCCB"或"M/SW"等完整文字才能返回。
20. 顶层字段 slot_common_code（重要）：这是该仓位**公共仓号**——指仓位图片**右下角**的仓号（如#1H、#13G），**所有元件共享**的仓号。请从图片右下角识别并填入；如果右下角没有可识别的'#数字+字母'格式仓号则填空字符串。后端会用该值与每个元件的 top_left_corner 对比：若 DPA/MPA/CVM/DPM 这 4 类仪表/电表元件的 top_left_corner == slot_common_code（即只是公共仓号回退、没有独立仓号），后端会自动过滤掉不写入结果；其他类型元件不受此对比影响。**因此：必须如实填写 slot_common_code**。

{extra_hint}
{mapping_text}

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{{
  "components": [
    {{
      "id_text": "仓位编号/元件编号（如#1H、#2A）",
      "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
      "specification": "规格参数（如630A 4 POLE、160A TPN等）",
      "line1": "",
      "line2": "",
      "line3": "",
      "line4": "",
      "matched_mapping_key": "匹配到的映射表文字信息（如'630A 4 POLE MCCB'，未匹配则为空字符串）",
      "top_left_corner": "仓号。优先使用该元件正下方或元件内部检测到的'#数字+字母'格式仓号（包括被括号包裹的(#3B)形式）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的仓号（如#1H）。仓号格式只能是'#'+数字+字母",
      "top_right_corner": "线路编号标识。检查仓位图片正上方或正下方中间位置，如果检测到由字母和数字组成的组合文本（如T3GN5、DB-LG-AC-A3、P18N2、T1F01），则该仓位的所有元件top_right_corner都填写该值；否则为空字符串",
      "confidence": 置信度(0-1),
      "review_reason": "说明该元件是否在元件映射表中找到匹配，如'已在元件映射表中找到匹配（文字信息：xxx）'或'未在元件映射表中找到匹配'"
    }}
  ],
  "total_components": 元件总数,
  "recognized": true/false,
  "slot_annotation": "仓位三角R标记:如果该仓位图片右下角仓号正上方存在'三角形内嵌字母R'的符号则填'有',否则填'无'",
  "slot_common_code": "该仓位公共仓号，即仓位图片右下角'#数字+字母'格式的仓号（如'#1H'、'#13G'）。"
}}

字段说明：
- id_text: 仓位编号，通常格式为#数字+字母，如#1H、#2A
- line_name: 线路名称，如MAIN、LINE-A、CLP、SWITCHGEAR等
- specification: 电气规格，包含电流、极数等，如630A 4 POLE MCCB、160A TPN F/SW等
- line1-line4: 工牌文字，暂时留空，后台会根据matched_mapping_key自动填充
- matched_mapping_key: 匹配到的映射表文字信息，必须与映射表中的文字信息完全一致，未匹配则返回空字符串
- top_left_corner: 仓号标识。优先使用该元件正下方或元件内部检测到的'#数字+字母'格式仓号（包括被括号包裹的(#3B)形式）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的仓号（如#1H）。仓号格式只能是'#'+数字+字母
- top_right_corner: 线路编号标识。检查仓位图片正上方或正下方中间位置，如果检测到由字母和数字组成的组合文本（如T3GN5、DB-LG-AC-A3、P18N2、T1F01），则该仓位的所有元件top_right_corner都填写该值；否则为空字符串
- slot_annotation: 仓位三角R标记,检测到三角形内嵌字母R符号时填'有',未检出则填'无'
- review_reason: 审核原因，匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

如果图片中没有可识别的元件，返回空的components数组。
"""

        max_retries = 3
        retry_delay = 2
        last_error = None

        for attempt in range(max_retries):
            try:
                response = client.responses.create(
                    model="doubao-seed-2-0-mini-260215",
                    input=[
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "input_image",
                                    "image_url": f"data:image/png;base64,{image_base64}",
                                },
                                {
                                    "type": "input_text",
                                    "text": prompt,
                                },
                            ],
                        }
                    ],
                )

                content = response.output_text if hasattr(response, 'output_text') and response.output_text else ""
                if not content and hasattr(response, 'output') and response.output:
                    for item in response.output:
                        if hasattr(item, 'content') and item.content:
                            for content_item in item.content:
                                if hasattr(content_item, 'text'):
                                    content += content_item.text
                                    break
                            break

                parsed_result = self._extract_json_from_response(content)
                if parsed_result:
                    # 调试日志: 打印 LLM 返回的完整 JSON（含仓号 top_left_corner / 公共仓号 slot_common_code）
                    logger.info(
                        "Doubao 单图识别返回完整JSON: %s",
                        json.dumps(parsed_result, ensure_ascii=False, indent=2),
                    )
                    # 线路名字段暂时不使用，强制清空（不依赖LLM识别）
                    for comp in parsed_result.get("components", []) or []:
                        comp["top_right_corner"] = ""
                    # 后处理校验:防止单字符/多字符误匹配(如"1"被匹配到"L1")
                    parsed_result = self._post_validate_matches(parsed_result, component_mapping)
                    if attempt > 0:
                        logger.info(f"Doubao Retry succeeded on attempt {attempt + 1}")
                    return parsed_result

                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "components": [],
                }

            except Exception as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    logger.warning(f"Doubao API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...")
                    time.sleep(retry_delay)
                    retry_delay *= 2
                continue

        return {"error": f"API request failed after {max_retries} attempts: {str(last_error)}", "components": []}

    async def _extract_components_from_image_impl_async(
        self,
        client: AsyncOpenAI,
        image_path: Path,
        component_mapping: Dict[str, Dict[str, str]] = None,
        use_keys_only: bool = False,
        matched_keys: List[str] = None,
        extra_hint: str = "",
        jobs_style: str = "白底黑字",
    ) -> Dict[str, Any]:
        """单图识别的异步实现.

        与 _extract_components_from_image_impl 行为完全一致；
        唯一差异：client 是 AsyncOpenAI（await responses.create），
        retry 中 sleep 用 await asyncio.sleep 让出事件循环。
        """
        if not image_path.exists():
            return {"error": "Image file not found", "components": []}

        try:
            with open(image_path, "rb") as f:
                image_bytes = f.read()
            image_base64 = base64.b64encode(image_bytes).decode("utf-8")
        except Exception as exc:
            return {"error": f"Failed to read image: {str(exc)}", "components": []}

        if use_keys_only:
            mapping_text = self._build_prompt_with_keys_only(component_mapping)
        elif matched_keys:
            mapping_text = self._build_prompt_full(component_mapping, matched_keys)
        else:
            mapping_text = self._build_prompt_full(component_mapping)

        slot_annotation_rule = self._build_slot_annotation_rule(jobs_style)

        prompt = f"""你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息，特别注意右下角的公共仓号的识别，不要识别错了或漏了。

重要规则：
1. top_left_corner为该元件自己的仓号。**仓号必须是'# + 数字 + 大写字母'的格式（如#3B、#12A），不符合此格式的文本绝对不能当作仓号**。**每个元件必须独立判断**：先看该元件正下方或元件内部是否有符合'#数字+字母'格式的仓号（包括(#3B)这样被括号包起来的形式），若有则该元件top_left_corner就填它（去掉括号后只保留#3B）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的整体仓号（必须也是'#数字+字母'格式）。**绝对不要把仓位右下角的仓号统一写到所有元件**，必须逐个元件独立判断。**如果某处文本不是'#数字+字母'格式，即使它紧挨着元件，也不能视为仓号**
2. specification必须返回精简后的规格型号，只保留电流数值（如3200A）、极数（4 POLE/TPN/DP）和元件类型（ACB/MCCB/F/SW/SWITCH），去掉D.O.T.、括号内容（如(SECTION)、(ACB-5)）、SET AT 3000A、SECTION等描述性内容；如果型号文字中有FOR或FROM，只保留FOR/FROM本身，后面的内容不要返回。示例：'3200A 4 POLE D.O.T. ACB (SECTION) (ACB-5) (SET AT 3000A) (SECTION)'应返回'3200A 4 POLE ACB'
3. {slot_annotation_rule}
4. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
5. 优先在参考元件映射表里找到匹配：如果能找到匹配，matched_mapping_key填写匹配到的关键字；如果找不到精确匹配，也返回识别到的内容
6. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件，特别是像L1、L2、L3、H、T、1、2、3、4、L.T等小型元件或单字符元件
8. 对于L1、L2、L3等小型元件，必须仔细区分它们的特征（如BEFORE SW.实心黑色圆形、AFTER SW.空心白色圆形等），并在映射表中找到精确匹配
9. 对于指示灯类元件（1、2、3、4、N、E、H、T、PO、RUN、STOP等），必须仔细查看图片中的文字标识
10. 如果在映射表中找到了匹配，matched_mapping_key必须与映射表中的关键字完全一致；line1-line4暂时留空，后台会自动填充
11. 电流电压数值匹配规则：对于800A、630A、400A、160A、100V、200V等电流电压数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流电压数值不同，则视为匹配成功，使用图片中识别到的实际电流电压数值替换映射表中的数值
12. 不要返回不存在的元件信息
13. 注意，仓号格式只能是'#'+数字+字母，如'#1H'、'#2A'等
14. 被矩形包围的'A'和'V'不要识别为电流表和电压表。
15. 没有文字标识的纯几何符号（如孤立的空心圆、实心圆、方块、线条等）不是元件，不要识别为元件。元件必须能辨识出文字信息（编号、名称、规格等），仅有几何形状但无可识别文字的不应输出。
16. 必须在元件旁或元件内能识别到文字信息，才认定为元件。图片中常见的断路器开关符号（空心圆带斜线）若无文字标识不应输出。
17. 严格精确匹配原则（重要）：matched_mapping_key 必须与元件旁/内识别到的文字**完全一致**。
   - 若元件旁只能辨识出"1"，就必须匹配"1"，绝不能匹配到包含"1"作为子串的更长标签（如"L1"、"H1"、"T1"、"11"等）。
   - 若元件旁只能辨识出"L"，就必须匹配"L"，绝不能匹配到"L1"、"L2"、"L3"等。
   - 若元件旁只能辨识出"N"，就必须匹配"N"，绝不能匹配到其他包含"N"的标签。
   - 禁止自行组合、扩展、补全或截断文字。例如元件旁只看到一个"1"字符，绝不能输出"L1"或"1A"等。
   - 单字符元件（1、2、3、4、N、E、H、T、L、R、S、O、P 等）和多字符元件（如L1、L2、L3、H1、T1）是独立条目，必须按视觉识别到的实际字符精确匹配，不得相互替代。
18. 单字符优先规则：当元件旁只显示一个字符时，该字符就是完整的元件标识，不要因为旁边有L1/L2/L3等同组元件就自动推断成"L"+数字的组合。L1/L2/L3 的匹配需要元件旁明确出现"L+数字"的组合文字（如"L1"），单独出现"1"不构成L1的匹配依据。
19. 单独的文字"M"不是元件标识（不要把"M"作为独立元件返回）。如必须需要"M"组合（如"MCCB"、"M/SW"等），需要元件旁明确出现"MCCB"或"M/SW"等完整文字才能返回。
20. 顶层字段 slot_common_code（重要）：这是该仓位**公共仓号**——指仓位图片**右下角**的仓号（如#1H、#13G），**所有元件共享**的仓号。请从图片右下角识别并填入；如果右下角没有可识别的'#数字+字母'格式仓号则填空字符串。后端会用该值与每个元件的 top_left_corner 对比：若 DPA/MPA/CVM/DPM 这 4 类仪表/电表元件的 top_left_corner == slot_common_code（即只是公共仓号回退、没有独立仓号），后端会自动过滤掉不写入结果；其他类型元件不受此对比影响。**因此：必须如实填写 slot_common_code**。

{extra_hint}
{mapping_text}

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{{
  "components": [
    {{
      "id_text": "仓位编号/元件编号（如#1H、#2A）",
      "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
      "specification": "规格参数（如630A 4 POLE、160A TPN等）",
      "line1": "",
      "line2": "",
      "line3": "",
      "line4": "",
      "matched_mapping_key": "匹配到的映射表文字信息（如'630A 4 POLE MCCB'，未匹配则为空字符串）",
      "top_left_corner": "仓号。优先使用该元件正下方或元件内部检测到的'#数字+字母'格式仓号（包括被括号包裹的(#3B)形式）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的仓号（如#1H）。仓号格式只能是'#'+数字+字母",
      "top_right_corner": "线路编号标识。检查仓位图片正上方或正下方中间位置，如果检测到由字母和数字组成的组合文本（如T3GN5、DB-LG-AC-A3、P18N2、T1F01），则该仓位的所有元件top_right_corner都填写该值；否则为空字符串",
      "confidence": 置信度(0-1),
      "review_reason": "说明该元件是否在元件映射表中找到匹配，如'已在元件映射表中找到匹配（文字信息：xxx）'或'未在元件映射表中找到匹配'"
    }}
  ],
  "total_components": 元件总数,
  "recognized": true/false,
  "slot_annotation": "仓位三角R标记:如果该仓位图片右下角仓号正上方存在'三角形内嵌字母R'的符号则填'有',否则填'无'",
  "slot_common_code": "该仓位公共仓号，即仓位图片右下角'#数字+字母'格式的仓号（如'#1H'、'#13G'）。"
}}

字段说明：
- id_text: 仓位编号，通常格式为#数字+字母，如#1H、#2A
- line_name: 线路名称，如MAIN、LINE-A、CLP、SWITCHGEAR等
- specification: 电气规格，包含电流、极数等，如630A 4 POLE MCCB、160A TPN F/SW等
- line1-line4: 工牌文字，暂时留空，后台会根据matched_mapping_key自动填充
- matched_mapping_key: 匹配到的映射表文字信息，必须与映射表中的文字信息完全一致，未匹配则返回空字符串
- top_left_corner: 仓号标识。优先使用该元件正下方或元件内部检测到的'#数字+字母'格式仓号（包括被括号包裹的(#3B)形式）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的仓号（如#1H）。仓号格式只能是'#'+数字+字母
- top_right_corner: 线路编号标识。检查仓位图片正上方或正下方中间位置，如果检测到由字母和数字组成的组合文本（如T3GN5、DB-LG-AC-A3、P18N2、T1F01），则该仓位的所有元件top_right_corner都填写该值；否则为空字符串
- slot_annotation: 仓位三角R标记,检测到三角形内嵌字母R符号时填'有',未检出则填'无'
- review_reason: 审核原因，匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

如果图片中没有可识别的元件，返回空的components数组。
"""

        max_retries = 3
        retry_delay = 2
        last_error = None

        for attempt in range(max_retries):
            try:
                response = await client.responses.create(
                    model="doubao-seed-2-0-mini-260215",
                    input=[
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "input_image",
                                    "image_url": f"data:image/png;base64,{image_base64}",
                                },
                                {
                                    "type": "input_text",
                                    "text": prompt,
                                },
                            ],
                        }
                    ],
                )

                content = response.output_text if hasattr(response, 'output_text') and response.output_text else ""
                if not content and hasattr(response, 'output') and response.output:
                    for item in response.output:
                        if hasattr(item, 'content') and item.content:
                            for content_item in item.content:
                                if hasattr(content_item, 'text'):
                                    content += content_item.text
                                    break
                            break

                parsed_result = self._extract_json_from_response(content)
                if parsed_result:
                    logger.info(
                        "Doubao 单图识别返回完整JSON: %s",
                        json.dumps(parsed_result, ensure_ascii=False, indent=2),
                    )
                    for comp in parsed_result.get("components", []) or []:
                        comp["top_right_corner"] = ""
                    parsed_result = self._post_validate_matches(parsed_result, component_mapping)
                    if attempt > 0:
                        logger.info(f"Doubao Retry succeeded on attempt {attempt + 1}")
                    return parsed_result

                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "components": [],
                }

            except Exception as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    logger.warning(f"Doubao API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...")
                    await asyncio.sleep(retry_delay)
                    retry_delay *= 2
                continue

        return {"error": f"API request failed after {max_retries} attempts: {str(last_error)}", "components": []}

    def extract_components_batch(self, image_paths: List[Path], component_mapping: Dict[str, Dict[str, str]] = None,
                                 delay_ms: int = 0, max_workers: int = 2,
                                 jobs_style: str = "白底黑字") -> List[Dict[str, Any]]:
        """Extract components from multiple images in batch (single slot per request).

        Args:
            image_paths: List of paths to slot crop images.
            component_mapping: Component mapping table for intelligent matching.
            delay_ms: Delay between API calls in milliseconds (serial mode only).
            max_workers: Maximum number of parallel workers (0 for serial mode).
            jobs_style: 用户上传时选择的基色('白底黑字'/'黑底白字').

        Returns:
            List of results for each image, in the same order as input.
        """
        if max_workers <= 1 or len(image_paths) <= 1:
            results = []
            for image_path in image_paths:
                result = self.extract_components_from_image(image_path, component_mapping, use_keys_only=True,
                                                            jobs_style=jobs_style)
                results.append(result)
                if delay_ms > 0 and image_path != image_paths[-1]:
                    time.sleep(delay_ms / 1000.0)
            return results

        from concurrent.futures import ThreadPoolExecutor, as_completed

        results = [None] * len(image_paths)

        def process_image(index: int, image_path: Path) -> tuple:
            try:
                result = self.extract_components_from_image(image_path, component_mapping, use_keys_only=True,
                                                            jobs_style=jobs_style)
                return (index, result)
            except Exception as e:
                return (index, {"error": str(e), "components": []})

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(process_image, i, path): i for i, path in enumerate(image_paths)}

            for future in as_completed(futures):
                index, result = future.result()
                results[index] = result
                logger.info(f"Doubao Parallel completed {index + 1}/{len(image_paths)}")

        return results

    def extract_components_multi_slot(self, image_paths: List[Path], slot_ids: List[str],
                                      component_mapping: Dict[str, Dict[str, str]] = None,
                                      max_images_per_request: int = 2,
                                      jobs_style: str = "白底黑字") -> Dict[str, Dict[str, Any]]:
        """Extract components from multiple slots in a single API request (token optimization).

        Args:
            image_paths: List of paths to slot crop images.
            slot_ids: List of slot IDs corresponding to each image.
            component_mapping: Component mapping table for intelligent matching.
            max_images_per_request: Maximum number of images per API request (default: 4).
            jobs_style: 用户上传时选择的基色('白底黑字'/'黑底白字').

        Returns:
            Dictionary mapping slot_id to extraction result.
        """
        return self._extract_components_multi_slot_impl(
            client=self.client,
            image_paths=image_paths,
            slot_ids=slot_ids,
            component_mapping=component_mapping,
            max_images_per_request=max_images_per_request,
            jobs_style=jobs_style,
        )

    async def extract_components_multi_slot_async(
        self,
        image_paths: List[Path],
        slot_ids: List[str],
        component_mapping: Dict[str, Dict[str, str]] = None,
        max_images_per_request: int = 2,
        jobs_style: str = "白底黑字",
    ) -> Dict[str, Dict[str, Any]]:
        """多图并发识别异步入口.

        内部用 asyncio.gather 并发调用单图识别 async 入口
        （extract_components_from_image_async），整体延迟接近最长单图延迟，
        而非按 max_images_per_request 串行分批累加。

        与同步版 extract_components_multi_slot 行为一致；不共享多图合并
        prompt（合并版是 token 优化路径，async 走并发路径更直观）。
        """
        if self.async_client is None:
            raise RuntimeError(
                "DoubaoAPIService.async_client 未构造，请传入 use_async=True 创建实例。"
            )
        if not image_paths:
            return {}

        # 收集 (slot_id, image_path) 二元组，按原顺序
        items = list(zip(slot_ids, image_paths))

        # 用 asyncio.gather 并发调用 extract_components_from_image_async
        # 单图识别失败/异常时退化为 {"slot_id": slot_id, "error": ..., "components": []}
        async def _one(slot_id: str, img_path: Path) -> Any:
            try:
                data = await self.extract_components_from_image_async(
                    img_path,
                    component_mapping,
                    use_keys_only=True,
                    jobs_style=jobs_style,
                )
                return slot_id, {"slot_id": slot_id, **data}
            except Exception as exc:
                logger.error(
                    "extract_components_multi_slot_async 单图识别失败 slot=%s: %s",
                    slot_id, exc,
                )
                return slot_id, {
                    "slot_id": slot_id,
                    "error": str(exc),
                    "components": [],
                }

        results_list = await asyncio.gather(*[_one(sid, p) for sid, p in items])
        results: Dict[str, Dict[str, Any]] = dict(results_list)
        return results

    def _extract_components_multi_slot_impl(
        self,
        client: OpenAI,
        image_paths: List[Path],
        slot_ids: List[str],
        component_mapping: Dict[str, Dict[str, str]] = None,
        max_images_per_request: int = 2,
        jobs_style: str = "白底黑字",
    ) -> Dict[str, Dict[str, Any]]:
        """多图合并 token 优化路径的同步实现.

        由 extract_components_multi_slot 同步入口调用。
        """
        results = {}

        if not image_paths:
            return results

        mapping_text = self._build_prompt_with_keys_only(component_mapping)

        for batch_start in range(0, len(image_paths), max_images_per_request):
            batch_end = min(batch_start + max_images_per_request, len(image_paths))
            batch_images = image_paths[batch_start:batch_end]
            batch_ids = slot_ids[batch_start:batch_end]
            
            logger.info(f"Doubao Processing batch {batch_start // max_images_per_request + 1}: "
                  f"{len(batch_images)} slots ({', '.join(batch_ids)})")

            try:
                image_contents = []
                for img_path in batch_images:
                    if img_path.exists():
                        with open(img_path, "rb") as f:
                            image_bytes = f.read()
                        image_base64 = base64.b64encode(image_bytes).decode("utf-8")
                        image_contents.append(image_base64)
                    else:
                        image_contents.append(None)

                content_parts = []
                for idx, (slot_id, img_base64) in enumerate(zip(batch_ids, image_contents)):
                    if img_base64:
                        content_parts.append({
                            "type": "input_text",
                            "text": f"\n--- 仓位 {idx + 1}: {slot_id} ---"
                        })
                        content_parts.append({
                            "type": "input_image",
                            "image_url": f"data:image/png;base64,{img_base64}",
                        })

                slot_annotation_rule = self._build_slot_annotation_rule(jobs_style)

                prompt = f"""你是一个电气柜图纸分析专家。请分析以下多个电气柜仓位图片，分别提取每个仓位的元件信息。

重要规则：
1. top_left_corner为该元件自己的仓号。**仓号必须是'# + 数字 + 大写字母'的格式（如#3B、#12A），不符合此格式的文本绝对不能当作仓号**。**每个元件必须独立判断**：先看该元件正下方是否有符合'#数字+字母'格式的文本，若有则该元件top_left_corner就填它；只有当元件正下方找不到任何符合格式的仓号文本时，才回退使用仓位图片右下角的整体仓号（必须也是'#数字+字母'格式）。**绝对不要把仓位右下角的仓号统一写到所有元件**，必须逐个元件独立判断。**如果某处文本不是'#数字+字母'格式，即使它紧挨着元件，也不能视为仓号**
2. top_right_corner为线路编号标识。检查仓位图片正上方中间或正下方中间位置（不是元件旁边），如果检测到由字母和数字组成的组合文本（如T3GN5、DB-LG-AC-A3、P18N2、T1F01），则该仓位的所有元件top_right_corner都填写该值；如果正上方/正下方中间位置没有，则空字符串。**不要把元件旁边的字母数字混淆到top_right_corner**
3. specification必须返回精简后的规格型号，只保留电流数值（如3200A）、极数（4 POLE/TPN/DP）和元件类型（ACB/MCCB/F/SW/SWITCH），去掉D.O.T.、括号内容（如(SECTION)、(ACB-5)）、SET AT 3000A、SECTION等描述性内容；如果型号文字中有FOR或FROM，只保留FOR/FROM本身，后面的内容不要返回。示例：'3200A 4 POLE D.O.T. ACB (SECTION) (ACB-5) (SET AT 3000A) (SECTION)'应返回'3200A 4 POLE ACB'
4. {slot_annotation_rule}
5. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
6. 优先在参考元件映射表里找到匹配：如果能找到匹配，matched_mapping_key填写匹配到的关键字；如果找不到精确匹配，也返回识别到的内容
7. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
8. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件
9. 如果在映射表中找到了匹配，matched_mapping_key必须与映射表中的关键字完全一致；line1-line4暂时留空，后台会自动填充
10. 不要返回不存在的元件信息
11. 电流电压数值匹配规则：对于800A、630A、400A、160A、100V、200V等电流电压数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流电压数值不同，则视为匹配成功，使用图片中识别到的实际电流电压数值替换映射表中的数值
12. 注意，仓号格式只能是'#'+数字+字母，如'#1H'、'#2A'等
13. 没有文字标识的纯几何符号（如孤立的空心圆、实心圆、方块、线条等）不是元件，不要识别为元件。元件必须能辨识出文字信息（编号、名称、规格等），仅有几何形状但无可识别文字的不应输出。
14. 必须在元件旁或元件内能识别到文字信息，才认定为元件。图片中常见的断路器开关符号（空心圆带斜线）若无文字标识不应输出。
15. 单独的文字"M"不是元件标识（不要把"M"作为独立元件返回）。如必须需要"M"组合（如"MCCB"、"M/SW"等），需要元件旁明确出现"MCCB"或"M/SW"等完整文字才能返回。
16. 顶层字段 slot_common_code（重要）：这是该仓位**公共仓号**——指仓位图片**右下角**的仓号（如#1H、#13G），**所有元件共享**的仓号。请从图片右下角识别并填入；如果右下角没有可识别的'#数字+字母'格式仓号则填空字符串。后端会用该值与每个元件的 top_left_corner 对比：若 DPA/MPA/CVM/DPM 这 4 类仪表/电表元件的 top_left_corner == slot_common_code（即只是公共仓号回退、没有独立仓号），后端会自动过滤掉不写入结果；其他类型元件不受此对比影响。**因此：必须如实填写 slot_common_code**，不要照搬其它元件的 top_left_corner。
{mapping_text}

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{{
  "results": [
    {{
      "slot_id": "仓位ID",
      "components": [
        {{
          "id_text": "仓位编号/元件编号（如#1H、#2A）",
          "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
          "specification": "规格参数（如630A 4 POLE、160A TPN等）",
          "line1": "",
          "line2": "",
          "line3": "",
          "line4": "",
          "matched_mapping_key": "匹配到的映射表文字信息，未匹配则为空字符串",
          "top_left_corner": "仓号。优先使用该元件正下方或元件内部检测到的'#数字+字母'格式仓号（包括被括号包裹的(#3B)形式）；只有当元件正下方和元件内部都没有这样的仓号时，才回退使用仓位图片右下角的仓号（如#1H）。仓号格式只能是'#'+数字+字母",
          "top_right_corner": "线路名字段暂时不使用，固定返回空字符串",
          "confidence": 置信度(0-1),
          "review_reason": "说明该元件是否在元件映射表中找到匹配"
        }}
      ],
      "total_components": 元件总数,
      "recognized": true/false,
      "slot_annotation": "仓位三角R标记:如果该仓位图片右下角仓号正上方存在'三角形内嵌字母R'的符号则填'有',否则填'无'",
      "slot_common_code": "该仓位公共仓号，即仓位图片右下角'#数字+字母'格式的仓号（如'#1H'、'#13G'）。如果右下角无法识别则填空字符串"
    }}
  ]
}}

如果某个仓位图片中没有可识别的元件，该仓位的components数组为空。
"""

                content_parts.insert(0, {
                    "type": "input_text",
                    "text": prompt,
                })

                max_retries = 3
                retry_delay = 2
                success = False
                
                for attempt in range(max_retries):
                    try:
                        response = client.responses.create(
                            model="doubao-seed-2-0-mini-260215",
                            input=[
                                {
                                    "role": "user",
                                    "content": content_parts,
                                }
                            ],
                        )

                        content = response.output_text if hasattr(response, 'output_text') and response.output_text else ""
                        if not content and hasattr(response, 'output') and response.output:
                            for item in response.output:
                                if hasattr(item, 'content') and item.content:
                                    for content_item in item.content:
                                        if hasattr(content_item, 'text'):
                                            content += content_item.text
                                            break
                                    break

                        parsed_result = self._extract_json_from_response(content)
                        if parsed_result and "results" in parsed_result:
                            # 调试日志: 打印 LLM 返回的完整 JSON（含仓号 top_left_corner / 公共仓号 slot_common_code）
                            logger.info(
                                "Doubao 多图识别返回完整JSON: %s",
                                json.dumps(parsed_result, ensure_ascii=False, indent=2),
                            )
                            for slot_result in parsed_result["results"]:
                                slot_id = slot_result.get("slot_id", "")
                                # 线路名字段暂时不使用，强制清空每个元件的 top_right_corner
                                for comp in slot_result.get("components", []) or []:
                                    comp["top_right_corner"] = ""
                                if slot_id:
                                    results[slot_id] = slot_result
                                else:
                                    for bid in batch_ids:
                                        if bid not in results:
                                            results[bid] = slot_result
                                            break
                            success = True
                            if attempt > 0:
                                logger.info(f"Doubao Multi-slot retry succeeded on attempt {attempt + 1}")
                            break
                        elif attempt < max_retries - 1:
                            logger.warning(f"Doubao Multi-slot batch parse failed, retrying... ({attempt + 1}/{max_retries})")
                            time.sleep(retry_delay)
                            retry_delay *= 2

                    except Exception as exc:
                        if attempt < max_retries - 1:
                            logger.warning(f"Doubao Multi-slot API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...")
                            time.sleep(retry_delay)
                            retry_delay *= 2
                        continue

                if not success:
                    logger.warning(f"Doubao Multi-slot batch failed, falling back to single slot processing")
                    for slot_id, img_path in zip(batch_ids, batch_images):
                        if slot_id not in results:
                            result = self.extract_components_from_image(img_path, component_mapping, use_keys_only=True)
                            results[slot_id] = {"slot_id": slot_id, **result}

            except Exception as exc:
                logger.error(f"Doubao Multi-slot batch error: {exc}, falling back to single slot processing")
                for slot_id, img_path in zip(batch_ids, batch_images):
                    if slot_id not in results:
                        result = self.extract_components_from_image(img_path, component_mapping, use_keys_only=True)
                        results[slot_id] = {"slot_id": slot_id, **result}

        return results

    def fill_mapping_details(self, results: Dict[str, Dict[str, Any]], 
                            component_mapping: Dict[str, Dict[str, str]]) -> Dict[str, Dict[str, Any]]:
        """Fill line1-line4 details from component mapping based on matched_mapping_key.

        Args:
            results: Dictionary of extraction results from multi-slot API.
            component_mapping: Component mapping table.

        Returns:
            Results with line1-line4 filled in from mapping table.
        """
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
                    # 尝试前缀匹配：API 返回短标识符（如 "L1"），映射表 key 是完整名称（如 "L1（实心圆元件）"）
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
                            style_pick = self._pick_style_candidate_from_list(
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
                                f"(共 {len(candidates)} 候选,样式挑选={bool(style_pick)})"
                            )

                if not mapping_entry:
                    fuzzy_key = self._find_mapping_key(comp, component_mapping)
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
                    
                    self._apply_mapping_entry(comp, mapping_entry, matched_key)
                    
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

    def _find_mapping_key(self, comp: Dict[str, Any],
                          component_mapping: Dict[str, Dict[str, str]]) -> Optional[str]:
        """尝试通过元件类型匹配（忽略电流/电压参数）找到映射项.

        模糊匹配规则：
        1. 去除电流/电压数值后，按单词级别匹配
        2. 要求至少有一个完整单词相同才触发模糊匹配
        3. 中文字符要求至少2个连续字符相同
        4. 英文子串匹配要求至少2个连续字符相同
        """
        import re as re_module

        def _split_tokens(text: str) -> list:
            """将文本拆分为token（英文单词 + 中文字符块）."""
            text = text.strip().upper()
            # 匹配英文单词（字母数字组合）或连续中文字符
            tokens = re_module.findall(r'[A-Z][A-Z0-9/\-\.]*|[\u4e00-\u9fff]+', text)
            return [t.strip() for t in tokens if t.strip()]

        def _has_chinese_consecutive(s1: str, s2: str, min_len: int = 2) -> bool:
            """检查中文字符部分是否存在至少min_len个连续相同字符."""
            cn1 = re_module.sub(r'[^\u4e00-\u9fff]', '', s1)
            cn2 = re_module.sub(r'[^\u4e00-\u9fff]', '', s2)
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
            type_keywords = re_module.sub(r'\d+[AV]', '', field_value).strip().upper()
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
                map_type_keywords = re_module.sub(r'\d+[AV]', '', normalized_map_key).strip()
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

    def _apply_mapping_entry(self, comp: Dict[str, Any],
                             mapping_entry: Dict[str, str],
                             matched_key: str,
                             specification: str = "") -> Dict[str, Any]:
        """应用映射表条目到元件数据."""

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
        # 在备注中同时显示原始识别到的文字信息（如 L.T 等），过滤掉中文字符
        original_text = comp.get("specification") or comp.get("id_text") or ""
        filtered_text = _filter_chinese_chars(original_text)
        if filtered_text:
            comp["review_reason"] = f"已在元件映射表中找到匹配（识别文字：{filtered_text}，匹配：{matched_key}）"
        else:
            comp["review_reason"] = f"已在元件映射表中找到匹配（匹配：{matched_key}）"
        return comp

def create_doubao_service(config: Dict[str, Any], use_async: bool = False) -> DoubaoAPIService:
    """Create Doubao API service from configuration.

    Args:
        config: 应用配置 dict（应包含 doubao.api_key / doubao.base_url）。
        use_async: 是否同时构造异步客户端。HTTP 路由层依赖异步入口时
            传入 True，使 service 同时拥有 sync / async 两个 client。
    """
    api_key = config.get("doubao", {}).get("api_key", "")
    base_url = config.get("doubao", {}).get("base_url", "https://ark.cn-beijing.volces.com/api/v3")

    if not api_key:
        raise ValueError("Doubao API key is not configured")

    return DoubaoAPIService(api_key, base_url, use_async=use_async)