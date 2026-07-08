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

    def extract_components_from_image(self, image_path: Path) -> Dict[str, Any]:
        """Extract component information from a slot image using MiniMax M3.

        Args:
            image_path: Path to the slot crop image.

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

        prompt = """你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息。

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{
  "components": [
    {
      "label": "元件类型标签（如ACB、MCCB、DPR、KWH、CVM、DMM、MPA等）",
      "id_text": "仓位编号/元件编号（如#1H、#2A）",
      "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
      "specification": "规格参数（如2500A 4 POLE、400A等）",
      "line1_en": "英文名前缀（电流+极数+功能+设备类型，如2500A 4 POLE INCOMING）",
      "line2_en": "英文设备对象（如FOR C&I、FROM CLP、INCOMING等）",
      "line3_zh": "中文名前缀（如2500A 四極 來電總掣）",
      "line4_zh": "中文设备对象（如中華電力智能電錶、由正常供電等）",
      "top_left_corner": "左上角仓号标识（如#1H，来自ID检测）",
      "top_right_corner": "右上角线路名（如MAIN、LINE-A，来自线路名检测）",
      "confidence": 置信度(0-1)
    }
  ],
  "total_components": 元件总数,
  "recognized": true/false
}

字段说明：
- label: 工牌标签/元件类型，参考标准元件映射表（如ACB、MCCB、DPR、DPR_EF、KWH、CVM、DMM、MPA、L1_B、L2_B、L3_B、L1_A、L2_A、L3_A、1_ON、2_OFF、3_TRIP、4_RESET、L_T、H、T、CABLE_COMPARTMENT、BUSDUCT_COMPARTMENT、CONTROL_COMPARTMENT、SPACE、DUMMY、CDG11、CDG31、C_T、30V_DC等）
- id_text: 仓位编号，通常格式为#数字+字母，如#1H、#2A
- line_name: 线路名称，如MAIN、LINE-A、CLP、SWITCHGEAR等
- specification: 电气规格，包含电流、极数等，如2500A 4 POLE、400A 3 POLE等
- line1_en: 英文名称第一行，包含规格和功能描述
- line2_en: 英文名称第二行，包含设备对象或来源/去向
- line3_zh: 中文名称第一行，对应line1_en的中文翻译
- line4_zh: 中文名称第二行，对应line2_en的中文翻译
- top_left_corner: 左上角的仓号标识
- top_right_corner: 右上角的线路名标识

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

        try:
            response = self.session.post(self.base_url, headers=self.headers, json=payload, timeout=60)
            response.raise_for_status()
        except requests.exceptions.RequestException as exc:
            return {"error": f"API request failed: {str(exc)}", "components": []}

        try:
            result = response.json()
        except json.JSONDecodeError:
            return {"error": "Failed to parse API response", "components": []}

        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        
        try:
            start_idx = content.find("{")
            end_idx = content.rfind("}") + 1
            if start_idx >= 0 and end_idx > start_idx:
                json_str = content[start_idx:end_idx]
                parsed_result = json.loads(json_str)
                return parsed_result
        except json.JSONDecodeError:
            pass

        return {
            "error": "Failed to extract JSON from response",
            "raw_content": content,
            "components": [],
        }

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
    """Load standard component mapping table from markdown file.
    
    Args:
        mapping_path: Path to the standard component mapping markdown file.
        
    Returns:
        Dictionary mapping component labels to their standard field values.
    """
    mapping = {}
    
    if not mapping_path.exists():
        return mapping
    
    try:
        content = mapping_path.read_text(encoding="utf-8")
    except Exception as exc:
        return mapping
    
    blocks = re.split(r"\n\n+", content.strip())
    
    for block in blocks:
        if not block.strip():
            continue
        
        lines = block.split("\n")
        label = None
        entry = {
            "line1": "",
            "line2": "",
            "line3": "",
            "line4": "",
            "top_left_corner": "",
            "top_right_corner": "",
        }
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
                
            if line.startswith("工牌"):
                match = re.search(r"工牌(?:名称|标签)：?\s*(.+)", line)
                if match:
                    label = match.group(1).strip()
            elif line.startswith("第一行"):
                match = re.search(r"第一行：?\s*(.+)", line)
                if match:
                    entry["line1"] = match.group(1).strip()
            elif line.startswith("第二行"):
                match = re.search(r"第二行：?\s*(.+)", line)
                if match:
                    entry["line2"] = match.group(1).strip()
            elif line.startswith("第三行"):
                match = re.search(r"第三行：?\s*(.+)", line)
                if match:
                    entry["line3"] = match.group(1).strip()
            elif line.startswith("第四行"):
                match = re.search(r"第四行：?\s*(.+)", line)
                if match:
                    entry["line4"] = match.group(1).strip()
            elif line.startswith("左上角"):
                match = re.search(r"左上角：?\s*(.+)", line)
                if match:
                    entry["top_left_corner"] = match.group(1).strip()
            elif line.startswith("右上角"):
                match = re.search(r"右上角：?\s*(.+)", line)
                if match:
                    entry["top_right_corner"] = match.group(1).strip()
        
        if label and label != "NULL":
            mapping[label] = entry
    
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