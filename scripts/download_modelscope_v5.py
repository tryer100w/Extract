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

print("Downloading PP-OCRv5_server_det from ModelScope...")
det_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv5_server_det",
    local_dir=str(MODEL_DIR / "PP-OCRv5_server_det_infer")
)
print(f"Detection model downloaded to: {det_model_path}")

print("\nDownloading PP-OCRv5_server_rec from ModelScope...")
rec_model_path = snapshot_download(
    "PaddlePaddle/PP-OCRv5_server_rec",
    local_dir=str(MODEL_DIR / "PP-OCRv5_server_rec_infer")
)
print(f"Recognition model downloaded to: {rec_model_path}")

print("\nPP-OCRv5 models downloaded successfully!")

import glob
det_files = glob.glob(str(MODEL_DIR / "PP-OCRv5_server_det_infer" / "*"))
rec_files = glob.glob(str(MODEL_DIR / "PP-OCRv5_server_rec_infer" / "*"))

print("\n=== Detection Model Files ===")
for f in det_files:
    print(f"  {Path(f).name}")

print("\n=== Recognition Model Files ===")
for f in rec_files:
    print(f"  {Path(f).name}")

has_pdmodel_det = any("inference.pdmodel" in f for f in det_files)
has_pdmodel_rec = any("inference.pdmodel" in f for f in rec_files)

print(f"\nDetection model has inference.pdmodel: {has_pdmodel_det}")
print(f"Recognition model has inference.pdmodel: {has_pdmodel_rec}")

if not (has_pdmodel_det and has_pdmodel_rec):
    print("\nERROR: PP-OCRv5 models do not contain inference.pdmodel files!")
    print("The model may be in PIR format (inference.json) which is not compatible with PaddleOCR 2.x")
    exit(1)
else:
    print("\nSUCCESS: Both models have inference.pdmodel files, compatible with PaddleOCR 2.x")