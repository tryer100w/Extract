import os
import sys
import ssl
import requests
import tarfile
from pathlib import Path

os.environ.setdefault("PADDLE_DISABLE_DOWNLOAD", "0")

try:
    ssl._create_default_https_context = ssl._create_unverified_context
except Exception:
    pass

PROXY = "http://58.220.95.32:80"

MODEL_URLS = {
    "det": "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv6_medium_det_infer.tar",
    "rec": "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-OCRv6_medium_rec_infer.tar",
    "cls": "https://paddleocr.bj.bcebos.com/dygraph_v2.0/ch/ch_ppocr_mobile_v2.0_cls_infer.tar",
}

MODEL_DIR = Path(__file__).parent.parent / "models" / "paddleocr"

def download_file(url, save_path):
    print(f"Downloading {url}...")
    session = requests.Session()
    session.proxies = {"http": PROXY, "https": PROXY}
    session.verify = False
    
    try:
        response = session.get(url, stream=True, timeout=300)
        response.raise_for_status()
        
        total_size = int(response.headers.get("content-length", 0))
        downloaded_size = 0
        
        with open(save_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded_size += len(chunk)
                    if total_size > 0:
                        progress = (downloaded_size / total_size) * 100
                        print(f"\rProgress: {progress:.1f}%", end="")
        print(f"\nDownloaded: {save_path}")
        return True
    except Exception as e:
        print(f"\nDownload failed: {e}")
        return False

def extract_tar(tar_path, extract_dir):
    print(f"Extracting {tar_path}...")
    try:
        with tarfile.open(tar_path, "r:") as tar:
            tar.extractall(extract_dir)
        print(f"Extracted to: {extract_dir}")
        return True
    except Exception as e:
        print(f"Extract failed: {e}")
        return False

if __name__ == "__main__":
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    
    for model_name, url in MODEL_URLS.items():
        tar_path = MODEL_DIR / f"{model_name}_v6.tar"
        extract_dir = MODEL_DIR / f"ch_PP-OCRv6_medium_{model_name}_infer"
        
        if download_file(url, tar_path):
            extract_tar(tar_path, MODEL_DIR)
            os.remove(tar_path)
        else:
            print(f"Failed to download {model_name} model")
    
    print("\nPP-OCRv6 model download completed!")