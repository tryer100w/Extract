"""豆包 Seed 1.6 视觉 API 服务，用于从仓位图片提取元件信息."""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import ssl

import httpx
from openai import OpenAI

from app.core.logger import get_logger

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

    def __init__(self, api_key: str, base_url: str = "https://ark.cn-beijing.volces.com/api/v3"):
        self.api_key = api_key
        self.base_url = base_url
        ssl._create_default_https_context = ssl._create_unverified_context
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=httpx.Client(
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
        return keys_text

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
        return mapping_text

    def _extract_json_from_response(self, content: str) -> Optional[Dict]:
        """从 API 响应中提取 JSON."""
        start_idx = content.find("{")
        end_idx = content.rfind("}") + 1
        if start_idx >= 0 and end_idx > start_idx:
            json_str = content[start_idx:end_idx]
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                return None
        return None

    def extract_components_from_image(self, image_path: Path, component_mapping: Dict[str, Dict[str, str]] = None, 
                                     use_keys_only: bool = False, matched_keys: List[str] = None) -> Dict[str, Any]:
        """使用豆包 Seed 1.6 视觉 API 从仓位图片提取元件信息.

        参数:
            image_path: 仓位裁剪图片的路径.
            component_mapping: 可选的元件映射字典作为参考.
            use_keys_only: 如果为 True，仅发送映射键以减少 token.
            matched_keys: 如果提供，仅发送这些键的完整详情.

        返回:
            包含提取元件信息的 JSON 格式字典.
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

        prompt = f"""你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息。

重要规则：
1. top_left_corner为仓号，一般在该仓位图片的右下角
2. top_right_corner为线路编号标识，一般为空，除非在仓位检测到T1F01、T1N03、F1这种独立存在的文字，作为右上角字段的值返回
3. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
4. 对每个元件进行识别时，必须同时结合文字信息(key)和特征(feature)进行综合判断
5. 优先在参考元件映射表里找到匹配：如果能找到匹配，matched_mapping_key填写匹配到的关键字；如果找不到精确匹配，也返回识别到的内容
6. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件，特别是像L1、L2、L3、H、T、1、2、3、4、L.T等小型元件或单字符元件
8. 对于L1、L2、L3等小型元件，必须仔细区分它们的特征（如BEFORE SW.实心黑色圆形、AFTER SW.空心白色圆形等），并在映射表中找到精确匹配
9. 对于指示灯类元件（1、2、3、4、N、E、H、T、PO、RUN、STOP等），必须仔细查看图片中的文字标识
10. 如果在映射表中找到了匹配，matched_mapping_key必须与映射表中的关键字完全一致；line1-line4暂时留空，后台会自动填充
11. 电流电压数值匹配规则：对于800A、630A、400A、160A、100V、200V等电流电压数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流电压数值不同，则视为匹配成功，使用图片中识别到的实际电流电压数值替换映射表中的数值
12. 不要返回不存在的元件信息
13. 注意，仓号只能为'#'+数字的形式,如'#1H'、'#2A'等
14. 被矩形包围的'A'和'V'不要识别为电流表和电压表。
15. 没有文字标识的纯几何符号（如孤立的空心圆、实心圆、方块、线条等）不是元件，不要识别为元件。元件必须能辨识出文字信息（编号、名称、规格等），仅有几何形状但无可识别文字的不应输出。
16. 特征（feature）仅作为辅助区分手段，不能仅凭特征匹配。必须在元件旁或元件内能识别到文字信息，才认定为元件。图片中常见的断路器开关符号（空心圆带斜线）若无文字标识不应输出。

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
      "top_left_corner": "仓号，一般在图片右下角，只能为'#'加数字加字母的格式（如#1H）！",
      "top_right_corner": "线路编号标识，一般为空，除非检测到T1F01、T1N03、F1等独立文字",
      "confidence": 置信度(0-1),
      "review_reason": "说明该元件是否在元件映射表中找到匹配，如'已在元件映射表中找到匹配（文字信息：xxx）'或'未在元件映射表中找到匹配'"
    }}
  ],
  "total_components": 元件总数,
  "recognized": true/false
}}

字段说明：
- id_text: 仓位编号，通常格式为#数字+字母，如#1H、#2A
- line_name: 线路名称，如MAIN、LINE-A、CLP、SWITCHGEAR等
- specification: 电气规格，包含电流、极数等，如630A 4 POLE MCCB、160A TPN F/SW等
- line1-line4: 工牌文字，暂时留空，后台会根据matched_mapping_key自动填充
- matched_mapping_key: 匹配到的映射表文字信息，必须与映射表中的文字信息完全一致，未匹配则返回空字符串
- top_left_corner: 仓号标识，一般在图片右下角，如#1H
- top_right_corner: 线路编号标识，一般为空，除非在仓位检测到T1F01、T1N03、F1这种独立存在的文字，作为右上角字段的值返回
- review_reason: 审核原因，匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

如果图片中没有可识别的元件，返回空的components数组。
"""

        max_retries = 3
        retry_delay = 2
        last_error = None

        for attempt in range(max_retries):
            try:
                response = self.client.responses.create(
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

    def extract_components_batch(self, image_paths: List[Path], component_mapping: Dict[str, Dict[str, str]] = None, 
                                 delay_ms: int = 0, max_workers: int = 2) -> List[Dict[str, Any]]:
        """Extract components from multiple images in batch (single slot per request).

        Args:
            image_paths: List of paths to slot crop images.
            component_mapping: Component mapping table for intelligent matching.
            delay_ms: Delay between API calls in milliseconds (serial mode only).
            max_workers: Maximum number of parallel workers (0 for serial mode).

        Returns:
            List of results for each image, in the same order as input.
        """
        if max_workers <= 1 or len(image_paths) <= 1:
            results = []
            for image_path in image_paths:
                result = self.extract_components_from_image(image_path, component_mapping, use_keys_only=True)
                results.append(result)
                if delay_ms > 0 and image_path != image_paths[-1]:
                    time.sleep(delay_ms / 1000.0)
            return results

        from concurrent.futures import ThreadPoolExecutor, as_completed

        results = [None] * len(image_paths)

        def process_image(index: int, image_path: Path) -> tuple:
            try:
                result = self.extract_components_from_image(image_path, component_mapping, use_keys_only=True)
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
                                      max_images_per_request: int = 2) -> Dict[str, Dict[str, Any]]:
        """Extract components from multiple slots in a single API request (token optimization).

        Args:
            image_paths: List of paths to slot crop images.
            slot_ids: List of slot IDs corresponding to each image.
            component_mapping: Component mapping table for intelligent matching.
            max_images_per_request: Maximum number of images per API request (default: 4).

        Returns:
            Dictionary mapping slot_id to extraction result.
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

                prompt = f"""你是一个电气柜图纸分析专家。请分析以下多个电气柜仓位图片，分别提取每个仓位的元件信息。

重要规则：
1. top_left_corner为仓号，一般在该仓位图片的右下角
2. top_right_corner为线路编号标识，一般为空，除非在仓位检测到T1F01、T1N03、F1这种独立存在的文字，作为右上角字段的值返回
3. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
4. 对每个元件进行识别时，必须同时结合文字信息(key)和特征(feature)进行综合判断
5. 优先在参考元件映射表里找到匹配：如果能找到匹配，matched_mapping_key填写匹配到的关键字；如果找不到精确匹配，也返回识别到的内容
6. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件
8. 如果在映射表中找到了匹配，matched_mapping_key必须与映射表中的关键字完全一致；line1-line4暂时留空，后台会自动填充
9. 不要返回不存在的元件信息
10. 电流电压数值匹配规则：对于800A、630A、400A、160A、100V、200V等电流电压数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流电压数值不同，则视为匹配成功，使用图片中识别到的实际电流电压数值替换映射表中的数值
11. 注意，仓号只能为'#'+数字的形式,如'#1H'、'#2A'等
12. 没有文字标识的纯几何符号（如孤立的空心圆、实心圆、方块、线条等）不是元件，不要识别为元件。元件必须能辨识出文字信息（编号、名称、规格等），仅有几何形状但无可识别文字的不应输出。
13. 特征（feature）仅作为辅助区分手段，不能仅凭特征匹配。必须在元件旁或元件内能识别到文字信息，才认定为元件。图片中常见的断路器开关符号（空心圆带斜线）若无文字标识不应输出。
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
          "top_left_corner": "仓号，一般在图片右下角，格式只能为'#'+数字+字母（如#1H）！",
          "top_right_corner": "线路编号标识，一般为空",
          "confidence": 置信度(0-1),
          "review_reason": "说明该元件是否在元件映射表中找到匹配"
        }}
      ],
      "total_components": 元件总数,
      "recognized": true/false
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
                        response = self.client.responses.create(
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
                            for slot_result in parsed_result["results"]:
                                slot_id = slot_result.get("slot_id", "")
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

                if matched_key and matched_key in component_mapping:
                    mapping_entry = component_mapping[matched_key]
                elif matched_key:
                    for actual_key in component_mapping:
                        if matched_key.strip().upper() == actual_key.strip().upper():
                            mapping_entry = component_mapping[actual_key]
                            matched_key = actual_key
                            break

                if not mapping_entry:
                    # 尝试前缀匹配：API 返回短标识符（如 "L1"），映射表 key 是完整名称（如 "L1（实心圆元件）"）
                    if matched_key and len(matched_key.strip()) <= 5:
                        candidates = []
                        for mk in component_mapping:
                            if mk.strip().upper().startswith(matched_key.strip().upper()):
                                candidates.append(mk)
                        if len(candidates) == 1:
                            mapping_entry = component_mapping[candidates[0]]
                            matched_key = candidates[0]
                            logger.info(f"fill_mapping_details 前缀匹配: '{matched_key}' -> '{candidates[0]}'")
                        elif len(candidates) > 1:
                            # 多个候选时，使用元件的 feature/specification 辅助判别
                            comp_feature = (comp.get("feature", "") or comp.get("specification", "") or "").strip().upper()
                            best_candidate = None
                            for c in candidates:
                                entry_feature = component_mapping[c].get("feature", "").strip().upper()
                                if entry_feature and comp_feature and comp_feature in entry_feature:
                                    best_candidate = c
                                    break
                            if not best_candidate:
                                best_candidate = candidates[0]
                            mapping_entry = component_mapping[best_candidate]
                            matched_key = best_candidate
                            logger.info(f"fill_mapping_details 前缀匹配(多候选): '{matched_key}' -> '{best_candidate}'")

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
                    if not comp.get("review_reason"):
                        comp["review_reason"] = "未匹配到"

                    if comp.get("specification") and not comp.get("line1"):
                        comp["line1"] = comp["specification"]

                    if not comp.get("top_left_corner"):
                        comp["top_left_corner"] = comp.get("id_text", "")

                comp["top_right_corner"] = ""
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
        comp["top_right_corner"] = ""
        
        # 匹配成功时强制覆盖 review_reason（避免大模型返回的"未匹配到"残留）
        # 在备注中同时显示原始识别到的文字信息（如 L.T 等），过滤掉中文字符
        original_text = comp.get("specification") or comp.get("line_name") or comp.get("id_text") or ""
        filtered_text = _filter_chinese_chars(original_text)
        if filtered_text:
            comp["review_reason"] = f"已在元件映射表中找到匹配（识别文字：{filtered_text}，匹配：{matched_key}）"
        else:
            comp["review_reason"] = f"已在元件映射表中找到匹配（匹配：{matched_key}）"
        return comp

def create_doubao_service(config: Dict[str, Any]) -> DoubaoAPIService:
    """Create Doubao API service from configuration."""
    api_key = config.get("doubao", {}).get("api_key", "")
    base_url = config.get("doubao", {}).get("base_url", "https://ark.cn-beijing.volces.com/api/v3")

    if not api_key:
        raise ValueError("Doubao API key is not configured")

    return DoubaoAPIService(api_key, base_url)