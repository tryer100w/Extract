"""Doubao Seed 1.6 Vision API service for component extraction from slot images."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import ssl

import httpx
from openai import OpenAI


class DoubaoAPIError(Exception):
    """Raised when Doubao API call fails."""
    pass


class DoubaoAPIService:
    """Service for calling Doubao Seed 1.6 Vision API to extract component information."""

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
        """Build prompt with only mapping keys (no line1-line4 details) for first phase."""
        if not component_mapping:
            return ""
        keys_text = "\n参考元件映射表关键字（仅用于匹配，匹配成功后后台填充详细信息）：\n"
        for idx, key in enumerate(component_mapping.keys(), 1):
            keys_text += f"{idx}. {key}\n"
        return keys_text

    def _build_prompt_full(self, component_mapping: Dict[str, Dict[str, str]], matched_keys: List[str] = None) -> str:
        """Build prompt with full mapping entries for specified keys only."""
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
        """Extract JSON from API response."""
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
        """Extract component information from a slot image using Doubao Seed 1.6 Vision.

        Args:
            image_path: Path to the slot crop image.
            component_mapping: Optional component mapping dictionary for reference.
            use_keys_only: If True, only send mapping keys to reduce tokens.
            matched_keys: If provided, only send full details for these keys.

        Returns:
            Dictionary containing extracted component information in JSON format.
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
                        print(f"[Doubao] Retry succeeded on attempt {attempt + 1}", flush=True)
                    return parsed_result

                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "components": [],
                }

            except Exception as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    print(f"[Doubao] API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...", flush=True)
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
                print(f"[Doubao] Parallel completed {index + 1}/{len(image_paths)}", flush=True)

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
            
            print(f"[Doubao] Processing batch {batch_start // max_images_per_request + 1}: "
                  f"{len(batch_images)} slots ({', '.join(batch_ids)})", flush=True)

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
                                print(f"[Doubao] Multi-slot retry succeeded on attempt {attempt + 1}", flush=True)
                            break
                        elif attempt < max_retries - 1:
                            print(f"[Doubao] Multi-slot batch parse failed, retrying... ({attempt + 1}/{max_retries})", flush=True)
                            time.sleep(retry_delay)
                            retry_delay *= 2

                    except Exception as exc:
                        if attempt < max_retries - 1:
                            print(f"[Doubao] Multi-slot API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...", flush=True)
                            time.sleep(retry_delay)
                            retry_delay *= 2
                        continue

                if not success:
                    print(f"[Doubao] Multi-slot batch failed, falling back to single slot processing", flush=True)
                    for slot_id, img_path in zip(batch_ids, batch_images):
                        if slot_id not in results:
                            result = self.extract_components_from_image(img_path, component_mapping, use_keys_only=True)
                            results[slot_id] = {"slot_id": slot_id, **result}

            except Exception as exc:
                print(f"[Doubao] Multi-slot batch error: {exc}, falling back to single slot processing", flush=True)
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

        import re

        for slot_id, result in results.items():
            components = result.get("components", [])
            for comp in components:
                matched_key = comp.get("matched_mapping_key", "").strip()
                if matched_key and matched_key in component_mapping:
                    mapping_entry = component_mapping[matched_key]
                    comp["line1"] = mapping_entry.get("line1", "").replace("NULL", "").replace("null", "")
                    comp["line2"] = mapping_entry.get("line2", "").replace("NULL", "").replace("null", "")
                    comp["line3"] = mapping_entry.get("line3", "").replace("NULL", "").replace("null", "")
                    comp["line4"] = mapping_entry.get("line4", "").replace("NULL", "").replace("null", "")
                    
                    specification = comp.get("specification", "")
                    current_match = re.search(r'(\d+A)', specification)
                    if current_match:
                        actual_current = current_match.group(1)
                        for line_key in ["line1", "line2", "line3", "line4"]:
                            line_value = comp.get(line_key, "")
                            if re.search(r'\d+A', line_value):
                                comp[line_key] = re.sub(r'\d+A', actual_current, line_value)
                    
                    voltage_match = re.search(r'(\d+V)', specification)
                    if voltage_match:
                        actual_voltage = voltage_match.group(1)
                        for line_key in ["line1", "line2", "line3", "line4"]:
                            line_value = comp.get(line_key, "")
                            if re.search(r'\d+V', line_value):
                                comp[line_key] = re.sub(r'\d+V', actual_voltage, line_value)
                    
                    if not comp.get("review_reason"):
                        comp["review_reason"] = f"已在元件映射表中找到匹配（文字信息：{matched_key}）"
                else:
                    if not comp.get("review_reason"):
                        comp["review_reason"] = "未匹配到"
                    
                    if comp.get("specification") and not comp.get("line1"):
                        comp["line1"] = comp["specification"]
                    
                    if not comp.get("top_left_corner"):
                        comp["top_left_corner"] = comp.get("id_text", "")

        return results


def create_doubao_service(config: Dict[str, Any]) -> DoubaoAPIService:
    """Create Doubao API service from configuration."""
    api_key = config.get("doubao", {}).get("api_key", "")
    base_url = config.get("doubao", {}).get("base_url", "https://ark.cn-beijing.volces.com/api/v3")

    if not api_key:
        raise ValueError("Doubao API key is not configured")

    return DoubaoAPIService(api_key, base_url)