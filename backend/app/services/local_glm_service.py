"""Local GLM-4.6V-Flash service for component extraction using llama.cpp."""
from __future__ import annotations

import base64
import json
import subprocess
import time
import urllib3
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class LocalGLMError(Exception):
    """Raised when local GLM service call fails."""
    pass


class LocalGLMService:
    """Service for calling local GLM-4.6V-Flash model via llama.cpp server."""

    def __init__(self, model_path: str, server_port: int = 8080, n_ctx: int = 8192, n_threads: int = 8):
        self.model_path = model_path
        self.server_port = server_port
        self.n_ctx = n_ctx
        self.n_threads = n_threads
        self.server_process = None
        self.base_url = f"http://localhost:{server_port}"
        self.client = httpx.Client(
            timeout=httpx.Timeout(300.0, read=300.0),
            verify=False,
        )

    def start_server(self) -> bool:
        """Start llama.cpp server in background."""
        if self.server_process is not None and self.server_process.poll() is None:
            return True

        llama_bin_path = Path(r"C:\models\llama_bin_en\llama-server.exe")
        if not llama_bin_path.exists():
            raise LocalGLMError(f"llama-server.exe not found: {llama_bin_path}")

        cmd = [
            str(llama_bin_path),
            "-m", self.model_path,
            "-c", str(self.n_ctx),
            "-t", str(self.n_threads),
            "-ngl", "0",
            "--port", str(self.server_port),
            "--host", "0.0.0.0",
            "--no-warmup",
        ]

        print(f"[LocalGLM] Starting llama-server with: {' '.join(cmd)}", flush=True)
        self.server_process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(llama_bin_path.parent),
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

        for _ in range(120):
            try:
                response = self.client.get(f"{self.base_url}/health")
                if response.status_code == 200:
                    print(f"[LocalGLM] Server started successfully on port {self.server_port}", flush=True)
                    print(f"[LocalGLM] Waiting for model to load (30 seconds)...", flush=True)
                    time.sleep(30)
                    return True
            except Exception:
                pass
            time.sleep(2)

        raise LocalGLMError("Failed to start llama-server within 240 seconds")

    def stop_server(self) -> None:
        """Stop the llama.cpp server."""
        if self.server_process is not None and self.server_process.poll() is None:
            try:
                self.server_process.terminate()
                self.server_process.wait(timeout=5)
                print(f"[LocalGLM] Server stopped", flush=True)
            except Exception:
                self.server_process.kill()
        self.server_process = None

    def is_server_running(self) -> bool:
        """Check if server is running."""
        if self.server_process is None:
            return False
        return self.server_process.poll() is None

    def extract_components_from_image(self, image_path: Path, component_mapping: Dict[str, Dict[str, str]] = None) -> Dict[str, Any]:
        """Extract component information from a slot image using local GLM-4.6V-Flash."""
        if not image_path.exists():
            return {"error": "Image file not found", "components": []}

        try:
            with open(image_path, "rb") as f:
                image_bytes = f.read()
            image_base64 = base64.b64encode(image_bytes).decode("utf-8")
        except Exception as exc:
            return {"error": f"Failed to read image: {str(exc)}", "components": []}

        if not self.is_server_running():
            try:
                self.start_server()
            except Exception as exc:
                return {"error": f"Failed to start local GLM server: {str(exc)}", "components": []}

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
2. top_right_corner一般为空，除非在仓位检测到T1F01、T1N03、F1这种独立存在的文字，作为右上角字段的值返回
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
      "top_right_corner": "一般为空，除非检测到T1F01、T1N03、F1等独立文字",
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
- top_right_corner: 一般为空，除非在仓位检测到T1F01、T1N03、F1这种独立存在的文字，作为右上角字段的值返回
- review_reason: 审核原因，匹配到映射表则说明匹配信息，未匹配到则设为"未匹配到"

如果图片中没有可识别的元件，返回空的components数组。"""

        max_retries = 3
        retry_delay = 5
        last_error = None

        for attempt in range(max_retries):
            try:
                payload = {
                    "model": "GLM-4.6V-Flash",
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:image/png;base64,{image_base64}"
                                    }
                                },
                                {
                                    "type": "text",
                                    "text": prompt
                                }
                            ]
                        }
                    ],
                    "temperature": 0.8,
                    "top_p": 0.6,
                    "top_k": 2,
                    "max_tokens": 4096,
                    "repeat_penalty": 1.1,
                }

                response = self.client.post(
                    f"{self.base_url}/v1/chat/completions",
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )

                if response.status_code != 200:
                    last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                    if attempt < max_retries - 1:
                        print(f"[LocalGLM] HTTP error {response.status_code}, retrying in {retry_delay}s...", flush=True)
                        time.sleep(retry_delay)
                        retry_delay *= 2
                    continue

                result = response.json()
                message = result.get("choices", [{}])[0].get("message", {})
                content = message.get("content", "")
                reasoning_content = message.get("reasoning_content", "")

                full_content = content
                if not full_content and reasoning_content:
                    full_content = reasoning_content

                start_idx = full_content.find("{")
                end_idx = full_content.rfind("}") + 1
                if start_idx >= 0 and end_idx > start_idx:
                    json_str = full_content[start_idx:end_idx]
                    parsed_result = json.loads(json_str)
                    if attempt > 0:
                        print(f"[LocalGLM] Retry succeeded on attempt {attempt + 1}", flush=True)
                    return parsed_result

                return {
                    "error": "Failed to extract JSON from response",
                    "raw_content": content,
                    "reasoning_content": reasoning_content,
                    "components": [],
                }

            except Exception as exc:
                last_error = exc
                if attempt < max_retries - 1:
                    print(f"[LocalGLM] Request failed on attempt {attempt + 1}/{max_retries}: {exc}, retrying in {retry_delay}s...", flush=True)
                    time.sleep(retry_delay)
                    retry_delay *= 2
                continue

        return {"error": f"Local GLM request failed after {max_retries} attempts: {str(last_error)}", "components": []}

    def extract_components_batch(self, image_paths: List[Path], component_mapping: Dict[str, Dict[str, str]] = None, delay_ms: int = 5000, max_workers: int = 1) -> List[Dict[str, Any]]:
        """Extract components from multiple images in batch."""
        results = []
        for image_path in image_paths:
            result = self.extract_components_from_image(image_path, component_mapping)
            results.append(result)
            if delay_ms > 0 and image_path != image_paths[-1]:
                time.sleep(delay_ms / 1000.0)
        return results


def create_local_glm_service(config: Dict[str, Any]) -> LocalGLMService:
    """Create local GLM service from configuration."""
    model_path = config.get("local_glm", {}).get("model_path", "")
    server_port = config.get("local_glm", {}).get("server_port", 8080)
    n_ctx = config.get("local_glm", {}).get("n_ctx", 8192)
    n_threads = config.get("local_glm", {}).get("n_threads", 8)

    if not model_path:
        raise ValueError("Local GLM model path is not configured")

    return LocalGLMService(model_path, server_port, n_ctx, n_threads)
