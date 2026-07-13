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

        prompt = f"""你是一个电气柜图纸分析专家。请分析这张电气柜仓位图片，提取其中的元件信息。

重要规则：
1. top_left_corner为仓号，一般在该仓位图片的右下角
2. top_right_corner为线号，一般在该仓位图片的右上角（如T1N1、TX.D3等）
3. 不要乱返回错误数据，确保识别结果准确反映图片中的实际元件
4. 对每个元件进行识别时，必须同时结合文字信息(key)和特征(feature)进行综合判断
5. 优先在参考元件映射表里找到匹配：如果能找到匹配，line1-line4直接从映射表获取；如果找不到精确匹配，也返回识别到的内容
6. 允许返回未匹配到映射表的元件：即使在映射表中找不到匹配，也要返回识别到的元件信息，review_reason设为"未匹配到"
7. 识别必须完整准确：仔细查看图片中的每个角落，不要遗漏任何元件，特别是像L1、L2、L3、H、T、1、2、3、4、L.T等小型元件或单字符元件
8. 对于L1、L2、L3等小型元件，必须仔细区分它们的特征（如BEFORE SW.实心黑色圆形、AFTER SW.空心白色圆形等），并在映射表中找到精确匹配
9. 对于指示灯类元件（1、2、3、4、N、E、H、T、PO、RUN、STOP等），必须仔细查看图片中的文字标识
10. 如果在映射表中找到了匹配，line1-line4直接使用映射表中的值；如果没有匹配，根据图片内容自行填写
11. 电流数值匹配规则：对于800A、630A、400A、160A等电流数值，如果其他字段（如元件类型、极数、功能描述）都匹配，仅电流数值不同，则视为匹配成功，使用图片中识别到的实际电流数值替换映射表中的数值

{mapping_text}

请严格按照以下JSON格式返回结果，不要包含任何额外的解释或markdown格式：

{{
  "components": [
    {{
      "id_text": "仓位编号/元件编号（如#1H、#2A）",
      "line_name": "线路名称（如MAIN、LINE-A、CLP等）",
      "specification": "规格参数（如630A 4 POLE、160A TPN等）",
      "line1": "工牌第一行文字（从映射表获取）",
      "line2": "工牌第二行文字（从映射表获取）",
      "line3": "工牌第三行文字（从映射表获取）",
      "line4": "工牌第四行文字（从映射表获取）",
      "matched_mapping_key": "匹配到的映射表文字信息（如'630A 4 POLE MCCB'，未匹配则为空字符串）",
      "top_left_corner": "仓号，一般在图片右下角（如#1H）",
      "top_right_corner": "线号，一般在图片右上角（如T1N1）",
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
- line1: 工牌第一行文字，直接从映射表的line1字段获取
- line2: 工牌第二行文字，直接从映射表的line2字段获取
- line3: 工牌第三行文字，直接从映射表的line3字段获取
- line4: 工牌第四行文字，直接从映射表的line4字段获取
- matched_mapping_key: 匹配到的映射表文字信息，必须与映射表中的文字信息完全一致，未匹配则返回空字符串
- top_left_corner: 仓号标识，一般在图片右下角，如#1H
- top_right_corner: 线号标识，一般在图片右上角，如T1N1、TX.D3等
- review_reason: 审核原因，匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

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
            "max_tokens": 4096,
            "temperature": 0.1,
        }

        max_retries = 3
        retry_delay = 2
        last_error = None
        
        for attempt in range(max_retries):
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
                    if attempt > 0:
                        print(f"[MiniMax] Retry succeeded on attempt {attempt + 1}", flush=True)
                    return parsed_result
                
                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "components": [],
                }
                
            except requests.exceptions.RequestException as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    print(f"[MiniMax] API request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...", flush=True)
                    time.sleep(retry_delay)
                    retry_delay *= 2
                continue
            except json.JSONDecodeError as exc:
                return {"error": f"Failed to parse API response: {str(exc)}", "components": []}
        
        return {"error": f"API request failed after {max_retries} attempts: {str(last_error)}", "components": []}

    def extract_components_batch(self, image_paths: List[Path], component_mapping: Dict[str, Dict[str, str]] = None, delay_ms: int = 0, max_workers: int = 4) -> List[Dict[str, Any]]:
        """Extract components from multiple images in batch.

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
                result = self.extract_components_from_image(image_path, component_mapping)
                results.append(result)
                if delay_ms > 0 and image_path != image_paths[-1]:
                    time.sleep(delay_ms / 1000.0)
            return results
        
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        results = [None] * len(image_paths)
        
        def process_image(index: int, image_path: Path) -> tuple:
            try:
                result = self.extract_components_from_image(image_path, component_mapping)
                return (index, result)
            except Exception as e:
                return (index, {"error": str(e), "components": []})
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(process_image, i, path): i for i, path in enumerate(image_paths)}
            
            for future in as_completed(futures):
                index, result = future.result()
                results[index] = result
                print(f"[MiniMax] Parallel completed {index + 1}/{len(image_paths)}", flush=True)
        
        return results


def create_minimax_service(config: Dict[str, Any]) -> MiniMaxAPIService:
    """Create MiniMax API service from configuration."""
    api_key = config.get("minimax", {}).get("api_key", "")
    base_url = config.get("minimax", {}).get("base_url", "https://api.minimax.chat/v1/chat/completions")
    
    if not api_key:
        raise ValueError("MiniMax API key is not configured")
    
    return MiniMaxAPIService(api_key, base_url)


def _load_mapping_from_table(content: str) -> Dict[str, Dict[str, str]]:
    """Load component mapping from markdown table format.
    
    Table format:
    |key（文字信息）|line1|line2|line3|line4|top_left_corner|top_right_corner|feature（特征）|
    
    Args:
        content: Markdown content containing the table.
        
    Returns:
        Dictionary mapping component text info to their standard field values.
    """
    mapping = {}
    
    lines = content.split("\n")
    headers = []
    key_col_idx = -1
    line1_col_idx = -1
    line2_col_idx = -1
    line3_col_idx = -1
    line4_col_idx = -1
    feature_col_idx = -1
    top_left_col_idx = -1
    top_right_col_idx = -1
    
    for line_idx, line in enumerate(lines):
        line = line.strip()
        if not line or not line.startswith("|"):
            continue
        
        parts = [p.strip() for p in line.split("|")]
        
        if line_idx == 0 or ("key" in line.lower() and "文字" in line):
            for i, header in enumerate(parts):
                header_lower = header.lower()
                if "key" in header_lower or "文字" in header_lower:
                    key_col_idx = i
                elif "line1" in header_lower:
                    line1_col_idx = i
                elif "line2" in header_lower:
                    line2_col_idx = i
                elif "line3" in header_lower:
                    line3_col_idx = i
                elif "line4" in header_lower:
                    line4_col_idx = i
                elif "feature" in header_lower or "特征" in header_lower:
                    feature_col_idx = i
                elif "top_left" in header_lower or "左上角" in header_lower:
                    top_left_col_idx = i
                elif "top_right" in header_lower or "右上角" in header_lower:
                    top_right_col_idx = i
            headers = parts
            continue
        
        if line.startswith("|---"):
            continue
        
        if key_col_idx >= 0 and key_col_idx < len(parts):
            key = parts[key_col_idx]
            if not key:
                continue
            
            entry = {
                "line1": "",
                "line2": "",
                "line3": "",
                "line4": "",
                "top_left_corner": "",
                "top_right_corner": "",
                "note": "",
            }
            
            if line1_col_idx >= 0 and line1_col_idx < len(parts):
                entry["line1"] = parts[line1_col_idx].replace("null", "").replace("NULL", "")
            if line2_col_idx >= 0 and line2_col_idx < len(parts):
                entry["line2"] = parts[line2_col_idx].replace("null", "").replace("NULL", "")
            if line3_col_idx >= 0 and line3_col_idx < len(parts):
                entry["line3"] = parts[line3_col_idx].replace("null", "").replace("NULL", "")
            if line4_col_idx >= 0 and line4_col_idx < len(parts):
                entry["line4"] = parts[line4_col_idx].replace("null", "").replace("NULL", "")
            if feature_col_idx >= 0 and feature_col_idx < len(parts):
                entry["note"] = parts[feature_col_idx]
            if top_left_col_idx >= 0 and top_left_col_idx < len(parts):
                entry["top_left_corner"] = parts[top_left_col_idx].replace("null", "").replace("NULL", "")
            if top_right_col_idx >= 0 and top_right_col_idx < len(parts):
                entry["top_right_corner"] = parts[top_right_col_idx].replace("null", "").replace("NULL", "")
            
            key = key.strip()
            if key:
                mapping[key] = entry
                print(f"[Mapping] Loaded table entry: key='{key[:50]}', line1='{entry['line1'][:30]}'", flush=True)
    
    print(f"[Mapping] Loaded {len(mapping)} entries from table format", flush=True)
    return mapping


def load_component_mapping(mapping_path: Path) -> Dict[str, Dict[str, str]]:
    """Load component mapping table from markdown file.
    
    Supports both old format (with 工牌/第一行/第二行) and new format
    (with 文字信息/line1/line2/line3/line4/备注), as well as table format.
    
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
    
    if "|" in content and "key（文字信息）" in content:
        return _load_mapping_from_table(content)
    
    sections = re.split(r"^### \d+\\?\.", content, flags=re.MULTILINE)
    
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
        
        lines = section.split("\n")
        for idx, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
                
            if idx == 0 and not text_info:
                text_info = line.strip()
                continue
                
            text_info_match = re.search(r"\*\*文字信息\*\*：?\s*(.+)", line)
            if text_info_match:
                text_info = text_info_match.group(1).strip()
                continue
                
            line1_match = re.search(r"[•\-*]\s*Line1：?\s*(.+)", line)
            if line1_match:
                entry["line1"] = line1_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line2_match = re.search(r"[•\-*]\s*Line2：?\s*(.+)", line)
            if line2_match:
                entry["line2"] = line2_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line3_match = re.search(r"[•\-*]\s*Line3：?\s*(.+)", line)
            if line3_match:
                entry["line3"] = line3_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            line4_match = re.search(r"[•\-*]\s*Line4：?\s*(.+)", line)
            if line4_match:
                entry["line4"] = line4_match.group(1).strip().replace("null", "").replace("NULL", "").replace("\\", "")
                continue
                
            note_match = re.search(r"[•\-*]\s*备注：?\s*(.+)", line)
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
            elif "左上角" in line:
                match = re.search(r"左上角备注？：?\s*(.+)", line)
                if match:
                    entry["top_left_corner"] = match.group(1).strip()
            elif "右上角" in line:
                match = re.search(r"右上角备注？：?\s*(.+)", line)
                if match:
                    entry["top_right_corner"] = match.group(1).strip()
        
        if text_info and text_info != "NULL" and text_info != "null":
            text_info = text_info.strip()
            text_info = text_info.replace("\\.", ".").replace("\\(", "(").replace("\\)", ")").replace("\\-", "-").replace("\\&", "&")
            if text_info.startswith("# ") or text_info.startswith("## "):
                continue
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