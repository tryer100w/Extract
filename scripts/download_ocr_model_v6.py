import os
import sys
import ssl
from pathlib import Path

os.environ.setdefault("PADDLE_DISABLE_DOWNLOAD", "0")

os.environ["HTTP_PROXY"] = "http://58.220.95.32:80"
os.environ["HTTPS_PROXY"] = "http://58.220.95.32:80"

try:
    ssl._create_default_https_context = ssl._create_unverified_context
except Exception:
    pass

from modelscope.hub.snapshot_download import snapshot_download

MODEL_DIR = Path(__file__).parent.parent / "models" / "paddleocr"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

print("Downloading PP-OCRv6_medium_det model...")
det_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv6_medium_det",
    local_dir=str(MODEL_DIR / "ch_PP-OCRv6_medium_det_infer"),
    ignore_file_pattern=["*.md", "*.json"]
)
print(f"Detection model downloaded to: {det_model_path}")

print("\nDownloading PP-OCRv6_medium_rec model...")
rec_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv6_medium_rec",
    local_dir=str(MODEL_DIR / "ch_PP-OCRv6_medium_rec_infer"),
    ignore_file_pattern=["*.md", "*.json"]
)
print(f"Recognition model downloaded to: {rec_model_path}")

print("\nPP-OCRv6 model download completed!")