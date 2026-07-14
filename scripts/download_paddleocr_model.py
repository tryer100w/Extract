"""Download PaddleOCR PP-OCRv4 models (compatible with PaddleOCR 2.x)."""
import os
import sys
import tarfile
import shutil
import ssl
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = PROJECT_ROOT / "models" / "paddleocr"

print("=" * 60)
print("PaddleOCR Model Download (PP-OCRv4 for PaddleOCR 2.x)")
print("=" * 60)

try:
    import requests
    print("✅ requests library available")
except ImportError:
    print("❌ requests library not available, installing...")
    os.system(f"{sys.executable} -m pip install requests")
    import requests

PROXY = "http://58.220.95.32:80"

def download_file(url, save_path, chunk_size=1024*1024):
    print(f"\nDownloading: {url}")
    print(f"Saving to: {save_path}")
    print(f"Using proxy: {PROXY}")
    print("SSL verification: disabled")
    
    ssl_context = ssl.create_default_context()
    ssl_context.check_hostname = False
    ssl_context.verify_mode = ssl.CERT_NONE
    
    proxies = {
        'http': PROXY,
        'https': PROXY,
    }
    
    try:
        response = requests.get(url, stream=True, timeout=300, proxies=proxies, verify=False)
        response.raise_for_status()
        
        total_size = int(response.headers.get('content-length', 0))
        downloaded = 0
        
        with open(save_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=chunk_size):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total_size > 0:
                        progress = (downloaded / total_size) * 100
                        print(f"\rProgress: {progress:.1f}% ({downloaded/1024/1024:.1f} MB / {total_size/1024/1024:.1f} MB)", end='')
        
        print(f"\n✅ Download completed!")
        return True
    except Exception as e:
        print(f"\n❌ Download failed: {e}")
        return False

def extract_tar(tar_path, extract_dir):
    print(f"\nExtracting: {tar_path}")
    print(f"To: {extract_dir}")
    
    modes = ['r:gz', 'r:', 'r']
    for mode in modes:
        try:
            with tarfile.open(tar_path, mode) as tar:
                tar.extractall(extract_dir)
            print(f"✅ Extraction completed! (mode: {mode})")
            return True
        except Exception as e:
            print(f"  ❌ Failed with mode {mode}: {e}")
    
    return False

DET_URL = "https://paddleocr.bj.bcebos.com/PP-OCRv4/chinese/ch_PP-OCRv4_det_infer.tar"
REC_URL = "https://paddleocr.bj.bcebos.com/PP-OCRv4/chinese/ch_PP-OCRv4_rec_infer.tar"
CLS_URL = "https://paddleocr.bj.bcebos.com/dygraph_v2.0/ch/ch_ppocr_mobile_v2.0_cls_infer.tar"

DET_TAR = MODEL_DIR / "ch_PP-OCRv4_det_infer.tar"
REC_TAR = MODEL_DIR / "ch_PP-OCRv4_rec_infer.tar"
CLS_TAR = MODEL_DIR / "ch_ppocr_mobile_v2.0_cls_infer.tar"

print("\n--- Step 1: Download DET model ---")
if DET_TAR.exists():
    print(f"⚠️  {DET_TAR} already exists")
else:
    download_file(DET_URL, DET_TAR)

print("\n--- Step 2: Download REC model ---")
if REC_TAR.exists():
    print(f"⚠️  {REC_TAR} already exists")
else:
    download_file(REC_URL, REC_TAR)

print("\n--- Step 3: Download CLS model ---")
if CLS_TAR.exists():
    print(f"⚠️  {CLS_TAR} already exists")
else:
    download_file(CLS_URL, CLS_TAR)

print("\n--- Step 4: Extract DET model ---")
det_extract_dir = MODEL_DIR / "ch_PP-OCRv4_det_infer"
if det_extract_dir.exists():
    shutil.rmtree(det_extract_dir)
if DET_TAR.exists():
    extract_tar(DET_TAR, MODEL_DIR)

print("\n--- Step 5: Extract REC model ---")
rec_extract_dir = MODEL_DIR / "ch_PP-OCRv4_rec_infer"
if rec_extract_dir.exists():
    shutil.rmtree(rec_extract_dir)
if REC_TAR.exists():
    extract_tar(REC_TAR, MODEL_DIR)

print("\n--- Step 6: Extract CLS model ---")
cls_extract_dir = MODEL_DIR / "ch_ppocr_mobile_v2.0_cls_infer"
if cls_extract_dir.exists():
    shutil.rmtree(cls_extract_dir)
if CLS_TAR.exists():
    extract_tar(CLS_TAR, MODEL_DIR)

print("\n--- Step 7: Copy models to target directories ---")
DET_TARGET = MODEL_DIR / "PP-OCRv5_server_det"
REC_TARGET = MODEL_DIR / "PP-OCRv5_server_rec"
CLS_TARGET = MODEL_DIR / "PP-LCNet_x1_0_textline_ori"

if det_extract_dir.exists():
    DET_TARGET.mkdir(parents=True, exist_ok=True)
    for f in det_extract_dir.glob("*"):
        target = DET_TARGET / f.name
        if f.is_file():
            shutil.copy(f, target)
            print(f"Copied: {f.name}")

if rec_extract_dir.exists():
    REC_TARGET.mkdir(parents=True, exist_ok=True)
    for f in rec_extract_dir.glob("*"):
        target = REC_TARGET / f.name
        if f.is_file():
            shutil.copy(f, target)
            print(f"Copied: {f.name}")

if cls_extract_dir.exists():
    CLS_TARGET.mkdir(parents=True, exist_ok=True)
    for f in cls_extract_dir.glob("*"):
        target = CLS_TARGET / f.name
        if f.is_file():
            shutil.copy(f, target)
            print(f"Copied: {f.name}")

print("\n--- Step 8: Verify ---")
print(f"\nDET model files:")
for f in DET_TARGET.glob("*"):
    size = f.stat().st_size / 1024 / 1024 if f.is_file() else 0
    print(f"  {f.name}: {size:.2f} MB" if size > 0 else f"  {f.name}/")

print(f"\nREC model files:")
for f in REC_TARGET.glob("*"):
    size = f.stat().st_size / 1024 / 1024 if f.is_file() else 0
    print(f"  {f.name}: {size:.2f} MB" if size > 0 else f"  {f.name}/")

print(f"\nCLS model files:")
for f in CLS_TARGET.glob("*"):
    size = f.stat().st_size / 1024 / 1024 if f.is_file() else 0
    print(f"  {f.name}: {size:.2f} MB" if size > 0 else f"  {f.name}/")

pdmodel_det = DET_TARGET / "inference.pdmodel"
pdmodel_rec = REC_TARGET / "inference.pdmodel"
pdmodel_cls = CLS_TARGET / "inference.pdmodel"
print(f"\n✅ inference.pdmodel DET exists: {pdmodel_det.exists()}")
print(f"✅ inference.pdmodel REC exists: {pdmodel_rec.exists()}")
print(f"✅ inference.pdmodel CLS exists: {pdmodel_cls.exists()}")

print("\n" + "=" * 60)
print("Download completed")
print("=" * 60)
