"""MiniMax M3 API service for component extraction from slot images."""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests


class MiniMaxAPIError(Exception):
    """Raised when MiniMax API call fails."""
    pass


class MiniMaxAPIService:
    """Service for calling MiniMax M3 API to extract component information."""

    def __init__(self, api_key: str, base_url: str = "https://api.minimax.chat/v1/chat/completions"):
        self.api_key = api_key
        self.base_url = base_url
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self.session = requests.Session()
        self.session.proxies = {
            "http": "http://58.220.95.32:80",
            "https": "http://58.220.95.32:80",
        }
        self.session.verify = False

    def extract_components_from_image(self, image_path: Path, component_mapping: Dict[str, Dict[str, str]] = None) -> Dict[str, Any]:
        """Extract component information from a slot image using MiniMax M3.

        Args:
            image_path: Path to the slot crop image.
            component_mapping: Optional component mapping dictionary for reference.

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

        mapping_text = ""
        if component_mapping:
            mapping_text = "\n参考元件映射表格式（识别时请匹配文字信息和备注）：\n"
            for idx, (text_info, entry) in enumerate(component_mapping.items(), 1):
                mapping_text += f"{idx}. 文字信息：{text_info}\n"
                mapping_text += f"   line1：{entry.get('line1', '').replace('null', '')}\n"
                mapping_text += f"   line2：{entry.get('line2', '').replace('null', '')}\n"
                mapping_text += f"   line3：{entry.get('line3', '').replace('null', '')}\n"
                mapping_text += f"   line4：{entry.get('line4', '').replace('null', '')}\n"
                mapping_text += f"   备注：{entry.get('note', '').replace('null', '')}\n"
                if idx >= 5:
                    mapping_text += "...（共{}条记录）\n".format(len(component_mapping))
                    break

        prompt = f"""你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息。

重要规则：
1. top_left_corner为仓号，一般在该仓位图片的右下角
2. top_right_corner暂时都返回空字符串
3. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
4. 对每个元件进行识别时，必须同时结合文字信息和备注内容进行综合判断
5. 强制约束：识别结果必须在参考元件映射表里找到依据，只有在映射表中能找到匹配的元件才能返回
6. 如果在映射表中找不到匹配的元件，请不要返回该元件，或在review_reason中明确说明"未在元件映射表中找到匹配"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件，特别是像L1、L2、L3、H、T、1、2、3、4、L.T等小型元件或单字符元件
8. 对于L1、L2、L3等小型元件，必须仔细区分它们的类型（如BEFORE SW.实心黑色、AFTER SW.空心白色等），并在映射表中找到精确匹配

{mapping_text}

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{{
  "components": [
    {{
      "label": "元件类型标签（如ACB、MCCB、DPR、KWH、CVM、DMM、MPA等）",
      "id_text": "仓位编号/元件编号（如#1H、#2A）",
      "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
      "specification": "规格参数（如2500A 4 POLE、400A等）",
      "line1_en": "英文名前缀（电流+极数+功能+设备类型，如2500A 4 POLE INCOMING）",
      "line2_en": "英文设备对象（如FOR C&I、FROM CLP、INCOMING等）",
      "line3_zh": "中文名前缀（如2500A 四極 來電總掣）",
      "line4_zh": "中文设备对象（如中華電力智能電錶、由正常供電等）",
      "top_left_corner": "仓号，一般在图片右下角（如#1H）",
      "top_right_corner": "",
      "confidence": 置信度(0-1),
      "review_reason": "说明该元件是否在元件映射表中找到匹配，如'已在元件映射表中找到匹配（文字信息：xxx）'或'未在元件映射表中找到匹配'"
    }}
  ],
  "total_components": 元件总数,
  "recognized": true/false
}}

字段说明：
- label: 元件类型标签，参考元件映射表（如ACB、MCCB、DPR、KWH、CVM、DMM、MPA、L1_B、L2_B、L3_B、L1_A、L2_A、L3_A、1_ON、2_OFF、3_TRIP、4_RESET、L_T、H、T、CABLE_COMPARTMENT、BUSDUCT_COMPARTMENT、CONTROL_COMPARTMENT、SPACE、DUMMY、CDG11、CDG31、C_T、30V_DC等）
- id_text: 仓位编号，通常格式为#数字+字母，如#1H、#2A
- line_name: 线路名称，如MAIN、LINE-A、CLP、SWITCHGEAR等
- specification: 电气规格，包含电流、极数等，如2500A 4 POLE、400A 3 POLE等
- line1_en: 英文名称第一行，包含规格和功能描述
- line2_en: 英文名称第二行，包含设备对象或来源/去向
- line3_zh: 中文名称第一行，对应line1_en的中文翻译
- line4_zh: 中文名称第二行，对应line2_en的中文翻译
- top_left_corner: 仓号标识，一般在图片右下角，如#1H
- top_right_corner: 暂时返回空字符串
- review_reason: 审核原因，必须说明该元件是否在元件映射表中找到匹配

如果图片中没有可识别的元件，返回空的components数组。
"""

        payload = {
            "model": "minimax-m3",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": prompt,
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{image_base64}",
                            },
                        },
                    ],
                }
            ],
            "max_tokens": 2048,
            "temperature": 0.1,
        }

        max_retries = 3
        for retry in range(max_retries):
            try:
                response = self.session.post(self.base_url, headers=self.headers, json=payload, timeout=120)
                response.raise_for_status()
                
                result = response.json()
                content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
                
                start_idx = content.find("{")
                end_idx = content.rfind("}") + 1
                if start_idx >= 0 and end_idx > start_idx:
                    json_str = content[start_idx:end_idx]
                    parsed_result = json.loads(json_str)
                    return parsed_result
                
                if retry < max_retries - 1:
                    print(f"[MiniMax] Retry {retry + 1}/{max_retries} for {image_path.name}: Failed to extract JSON from response", flush=True)
                    time.sleep(3)
                    continue
                    
                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "components": [],
                }
                
            except requests.exceptions.RequestException as exc:
                if retry < max_retries - 1:
                    print(f"[MiniMax] Retry {retry + 1}/{max_retries} for {image_path.name}: {str(exc)}", flush=True)
                    time.sleep(3)
                else:
                    return {"error": f"API request failed after {max_retries} retries: {str(exc)}", "components": []}
            except json.JSONDecodeError as exc:
                if retry < max_retries - 1:
                    print(f"[MiniMax] Retry {retry + 1}/{max_retries} for {image_path.name}: Failed to parse API response", flush=True)
                    time.sleep(3)
                else:
                    return {"error": f"Failed to parse API response after {max_retries} retries: {str(exc)}", "components": []}

    def extract_components_batch(self, image_paths: List[Path], delay_ms: int = 1000) -> List[Dict[str, Any]]:
        """Extract components from multiple images in batch.

        Args:
            image_paths: List of paths to slot crop images.
            delay_ms: Delay between API calls in milliseconds.

        Returns:
            List of results for each image.
        """
        results = []
        for image_path in image_paths:
            result = self.extract_components_from_image(image_path)
            results.append(result)
            if delay_ms > 0 and image_path != image_paths[-1]:
                time.sleep(delay_ms / 1000.0)
        return results


def create_minimax_service(config: Dict[str, Any]) -> MiniMaxAPIService:
    """Create MiniMax API service from configuration."""
    api_key = config.get("minimax", {}).get("api_key", "")
    base_url = config.get("minimax", {}).get("base_url", "https://api.minimax.chat/v1/chat/completions")
    
    if not api_key:
        raise ValueError("MiniMax API key is not configured")
    
    return MiniMaxAPIService(api_key, base_url)


def load_component_mapping(mapping_path: Path) -> Dict[str, Dict[str, str]]:
    """Load component mapping table from markdown file.
    
    Supports both old format (with 工牌/第一行/第二行) and new format
    (with 文字信息/line1/line2/line3/line4/备注).
    
    Args:
        mapping_path: Path to the component mapping markdown file.
        
    Returns:
        Dictionary mapping component labels/text info to their standard field values.
    """
    mapping = {}
    
    print(f"[Mapping] Loading component mapping from: {mapping_path}", flush=True)
    
    if not mapping_path.exists():
        print(f"[Mapping] Error: Component mapping file not found: {mapping_path}", flush=True)
        return mapping
    
    try:
        content = mapping_path.read_text(encoding="utf-8")
        print(f"[Mapping] Component mapping content loaded, length: {len(content)}", flush=True)
    except Exception as exc:
        print(f"[Mapping] Error: Failed to read component mapping: {exc}", flush=True)
        return mapping
    
    sections = re.split(r"^### \d+", content, flags=re.MULTILINE)
    
    for section in sections:
        if not section.strip():
            continue
        
        text_info = None
        note = ""
        entry = {
            "line1": "",
            "line2": "",
            "line3": "",
            "line4": "",
            "top_left_corner": "",
            "top_right_corner": "",
            "note": "",
        }
        
        for line in section.split("\n"):
            line = line.strip()
            if not line:
                continue
                
            text_info_match = re.search(r"\*\*文字信息\*\*：?\s*(.+)", line)
            if text_info_match:
                text_info = text_info_match.group(1).strip()
                continue
                
            line1_match = re.search(r"\*\*line1\*\*：?\s*(.+)", line)
            if line1_match:
                entry["line1"] = line1_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line2_match = re.search(r"\*\*line2\*\*：?\s*(.+)", line)
            if line2_match:
                entry["line2"] = line2_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line3_match = re.search(r"\*\*line3\*\*：?\s*(.+)", line)
            if line3_match:
                entry["line3"] = line3_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line4_match = re.search(r"\*\*line4\*\*：?\s*(.+)", line)
            if line4_match:
                entry["line4"] = line4_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            note_match = re.search(r"\*\*备注\*\*：?\s*(.+)", line)
            if note_match:
                note = note_match.group(1).strip().replace("null", "").replace("NULL", "")
                entry["note"] = note
                continue
                
            if line.startswith("工牌"):
                match = re.search(r"工牌(?:名称|标签)：?\s*(.+)", line)
                if match:
                    if not text_info:
                        text_info = match.group(1).strip()
            elif line.startswith("第一行"):
                match = re.search(r"第一行：?\s*(.+)", line)
                if match and not entry["line1"]:
                    entry["line1"] = match.group(1).strip()
            elif line.startswith("第二行"):
                match = re.search(r"第二行：?\s*(.+)", line)
                if match and not entry["line2"]:
                    entry["line2"] = match.group(1).strip()
            elif line.startswith("第三行"):
                match = re.search(r"第三行：?\s*(.+)", line)
                if match and not entry["line3"]:
                    entry["line3"] = match.group(1).strip()
            elif line.startswith("第四行"):
                match = re.search(r"第四行：?\s*(.+)", line)
                if match and not entry["line4"]:
                    entry["line4"] = match.group(1).strip()
            elif line.startswith("左上角"):
                match = re.search(r"左上角：?\s*(.+)", line)
                if match:
                    entry["top_left_corner"] = match.group(1).strip()
            elif line.startswith("右上角"):
                match = re.search(r"右上角：?\s*(.+)", line)
                if match:
                    entry["top_right_corner"] = match.group(1).strip()
        
        if text_info and text_info != "NULL" and text_info != "null":
            mapping[text_info] = entry
            print(f"[Mapping] Added entry: '{text_info}' -> line1='{entry['line1']}', line3='{entry['line3']}'", flush=True)
    
    print(f"[Mapping] Component mapping loaded successfully, total entries: {len(mapping)}", flush=True)
    if mapping:
        first_key = next(iter(mapping.keys()))
        print(f"[Mapping] First entry key: '{first_key}'", flush=True)
    return mapping


def get_component_mapping(label: str, mapping: Dict[str, Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Get component mapping entry for a given label.
    
    Args:
        label: Component label to look up.
        mapping: Component mapping dictionary.
        
    Returns:
        Mapping entry or None if not found.
    """
    return mapping.get(label)