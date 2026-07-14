import os
import ssl
from pathlib import Path

os.environ["HTTP_PROXY"] = "http://58.220.95.32:80"
os.environ["HTTPS_PROXY"] = "http://58.220.95.32:80"

try:
    ssl._create_default_https_context = ssl._create_unverified_context
except Exception:
    pass

from modelscope.hub.snapshot_download import snapshot_download

MODEL_DIR = Path(__file__).parent.parent / "models" / "paddleocr"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

print("Downloading PP-OCRv6_medium_det from ModelScope...")
det_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv6_medium_det",
    local_dir=str(MODEL_DIR / "PP-OCRv6_medium_det_infer")
)
print(f"Detection model downloaded to: {det_model_path}")

print("\nDownloading PP-OCRv6_medium_rec from ModelScope...")
rec_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv6_medium_rec",
    local_dir=str(MODEL_DIR / "PP-OCRv6_medium_rec_infer")
)
print(f"Recognition model downloaded to: {rec_model_path}")

print("\nPP-OCRv6 models downloaded successfully!")