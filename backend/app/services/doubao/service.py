"""豆包 API 公开入口（模块函数）.

模块级函数（第一个参数显式接 client / service 对象），由
``client.DoubaoAPIService`` 同名实例方法薄包装调用，保证现有
``api_service.extract_components_*`` 调用方零改动。

公开 API：
- ``extract_components_from_image`` / ``extract_components_from_image_async``
- ``extract_components_batch``
- ``extract_components_multi_slot`` / ``extract_components_multi_slot_async``
- ``create_doubao_service``
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

from openai import AsyncOpenAI, OpenAI

from app.core.logger import get_logger
from app.utils.llm_json_parser import try_parse_llm_json

from .post_process import post_validate_matches
from .prompts import (
    build_prompt_full,
    build_prompt_with_keys_only,
    build_slot_annotation_rule,
)

logger = get_logger(__name__)


# =====================================================================
# 单图识别（同步）
# =====================================================================

def extract_components_from_image(
    client: OpenAI,
    image_path: Path,
    component_mapping: Dict[str, Dict[str, str]] = None,
    use_keys_only: bool = False,
    matched_keys: List[str] = None,
    extra_hint: str = "",
    jobs_style: str = "白底黑字",
) -> Dict[str, Any]:
    """使用豆包 Seed 1.6 视觉 API 从仓位图片提取元件信息（同步入口）.

    参数:
        client: OpenAI 同步客户端（``DoubaoAPIService.client``）。
        image_path: 仓位裁剪图片的路径.
        component_mapping: 可选的元件映射字典作为参考.
        use_keys_only: 如果为 True，仅发送映射键以减少 token.
        matched_keys: 如果提供，仅发送这些键的完整详情.
        jobs_style: 用户上传时选择的基色('白底黑字'/'黑底白字').

    返回:
        包含提取元件信息的 JSON 格式字典.
    """
    return _extract_components_from_image_impl(
        client=client,
        image_path=image_path,
        component_mapping=component_mapping,
        use_keys_only=use_keys_only,
        matched_keys=matched_keys,
        extra_hint=extra_hint,
        jobs_style=jobs_style,
    )


def _extract_components_from_image_impl(
    client: OpenAI,
    image_path: Path,
    component_mapping: Dict[str, Dict[str, str]] = None,
    use_keys_only: bool = False,
    matched_keys: List[str] = None,
    extra_hint: str = "",
    jobs_style: str = "白底黑字",
) -> Dict[str, Any]:
    """单图识别的同步实现. 由 ``extract_components_from_image`` 调用."""
    if not image_path.exists():
        return {"error": "Image file not found", "components": []}

    try:
        with open(image_path, "rb") as f:
            image_bytes = f.read()
        image_base64 = base64.b64encode(image_bytes).decode("utf-8")
    except Exception as exc:
        return {"error": f"Failed to read image: {str(exc)}", "components": []}

    if use_keys_only:
        mapping_text = build_prompt_with_keys_only(component_mapping)
    elif matched_keys:
        mapping_text = build_prompt_full(component_mapping, matched_keys)
    else:
        mapping_text = build_prompt_full(component_mapping)

    slot_annotation_rule = build_slot_annotation_rule(jobs_style)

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
- review_reason: 审核原因,匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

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

            parsed_result = try_parse_llm_json(content)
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
                parsed_result = post_validate_matches(parsed_result, component_mapping)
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


# =====================================================================
# 单图识别（异步）
# =====================================================================

async def extract_components_from_image_async(
    client: AsyncOpenAI,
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
    return await _extract_components_from_image_impl_async(
        client=client,
        image_path=image_path,
        component_mapping=component_mapping,
        use_keys_only=use_keys_only,
        matched_keys=matched_keys,
        extra_hint=extra_hint,
        jobs_style=jobs_style,
    )


async def _extract_components_from_image_impl_async(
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
        mapping_text = build_prompt_with_keys_only(component_mapping)
    elif matched_keys:
        mapping_text = build_prompt_full(component_mapping, matched_keys)
    else:
        mapping_text = build_prompt_full(component_mapping)

    slot_annotation_rule = build_slot_annotation_rule(jobs_style)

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
- review_reason: 审核原因,匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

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

            parsed_result = try_parse_llm_json(content)
            if parsed_result:
                logger.info(
                    "Doubao 单图识别返回完整JSON: %s",
                    json.dumps(parsed_result, ensure_ascii=False, indent=2),
                )
                for comp in parsed_result.get("components", []) or []:
                    comp["top_right_corner"] = ""
                parsed_result = post_validate_matches(parsed_result, component_mapping)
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


# =====================================================================
# 批量（同步）
# =====================================================================

def extract_components_batch(
    service: Any,
    image_paths: List[Path],
    component_mapping: Dict[str, Dict[str, str]] = None,
    delay_ms: int = 0,
    max_workers: int = 2,
    jobs_style: str = "白底黑字",
) -> List[Dict[str, Any]]:
    """Extract components from multiple images in batch (single slot per request).

    Args:
        service: 任意拥有 ``extract_components_from_image`` 方法的对象
            （如 ``DoubaoAPIService`` 实例）。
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
            result = service.extract_components_from_image(image_path, component_mapping, use_keys_only=True,
                                                            jobs_style=jobs_style)
            results.append(result)
            if delay_ms > 0 and image_path != image_paths[-1]:
                time.sleep(delay_ms / 1000.0)
        return results

    results = [None] * len(image_paths)

    def process_image(index: int, image_path: Path) -> tuple:
        try:
            result = service.extract_components_from_image(image_path, component_mapping, use_keys_only=True,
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


# =====================================================================
# 多图合并（同步）
# =====================================================================

def extract_components_multi_slot(
    client: OpenAI,
    image_paths: List[Path],
    slot_ids: List[str],
    component_mapping: Dict[str, Dict[str, str]] = None,
    max_images_per_request: int = 2,
    jobs_style: str = "白底黑字",
) -> Dict[str, Dict[str, Any]]:
    """Extract components from multiple slots in a single API request (token optimization).

    Args:
        client: OpenAI 同步客户端（``DoubaoAPIService.client``）。
        image_paths: List of paths to slot crop images.
        slot_ids: List of slot IDs corresponding to each image.
        component_mapping: Component mapping table for intelligent matching.
        max_images_per_request: Maximum number of images per API request (default: 4).
        jobs_style: 用户上传时选择的基色('白底黑字'/'黑底白字').

    Returns:
        Dictionary mapping slot_id to extraction result.
    """
    return _extract_components_multi_slot_impl(
        client=client,
        image_paths=image_paths,
        slot_ids=slot_ids,
        component_mapping=component_mapping,
        max_images_per_request=max_images_per_request,
        jobs_style=jobs_style,
    )


def _extract_components_multi_slot_impl(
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

    mapping_text = build_prompt_with_keys_only(component_mapping)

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

            slot_annotation_rule = build_slot_annotation_rule(jobs_style)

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

                    parsed_result = try_parse_llm_json(content)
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
                        # 回退单图识别需要 service 对象；这里使用模块函数 + 客户端
                        result = extract_components_from_image(
                            client=client,
                            image_path=img_path,
                            component_mapping=component_mapping,
                            use_keys_only=True,
                        )
                        results[slot_id] = {"slot_id": slot_id, **result}

        except Exception as exc:
            logger.error(f"Doubao Multi-slot batch error: {exc}, falling back to single slot processing")
            for slot_id, img_path in zip(batch_ids, batch_images):
                if slot_id not in results:
                    result = extract_components_from_image(
                        client=client,
                        image_path=img_path,
                        component_mapping=component_mapping,
                        use_keys_only=True,
                    )
                    results[slot_id] = {"slot_id": slot_id, **result}

    return results


# =====================================================================
# 多图并发（异步）
# =====================================================================

async def extract_components_multi_slot_async(
    service: Any,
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
    if service.async_client is None:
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
            data = await service.extract_components_from_image_async(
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


# =====================================================================
# 工厂
# =====================================================================

def create_doubao_service(config: Dict[str, Any], use_async: bool = False) -> Any:
    """Create Doubao API service from configuration.

    Args:
        config: 应用配置 dict（应包含 doubao.base_url；api_key 走 ENV）。
        use_async: 是否同时构造异步客户端。HTTP 路由层依赖异步入口时
            传入 True，使 service 同时拥有 sync / async 两个 client。

    密钥解析优先级: DOUBAO_API_KEY 环境变量 > config.doubao.api_key。
    生产环境推荐把真实密钥放进 .env_pro / .env,通过 ENV 注入,避免 yaml
    入版本库后泄露。dev 环境若 yaml 里有遗留硬编码 key,ENV 未设置时仍
    可作为兜底使用(便于本地启动)。
    """
    # 延迟导入避免循环依赖
    from .client import DoubaoAPIService

    doubao_cfg = config.get("doubao", {}) or {}
    api_key = os.getenv("DOUBAO_API_KEY") or doubao_cfg.get("api_key", "")
    base_url = doubao_cfg.get("base_url", "https://ark.cn-beijing.volces.com/api/v3")

    if not api_key:
        raise ValueError(
            "Doubao API key is not configured. Set DOUBAO_API_KEY env var "
            "or config.doubao.api_key in config.yaml."
        )

    return DoubaoAPIService(api_key, base_url, use_async=use_async)