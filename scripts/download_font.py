import os
import ssl
import requests
from pathlib import Path

try:
    ssl._create_default_https_context = ssl._create_unverified_context
except Exception:
    pass

PROXY = "http://58.220.95.32:80"

FONT_URLS = {
    "PingFang-SC-Regular.ttf": "https://paddle-model-ecology.bj.bcebos.com/paddlex/PaddleX3.0/fonts/PingFang-SC-Regular.ttf",
    "simfang.ttf": "https://paddle-model-ecology.bj.bcebos.com/paddlex/PaddleX3.0/fonts/simfang.ttf",
}

font_dir = Path(os.path.expanduser("~")) / ".paddlex" / "fonts"
font_dir.mkdir(parents=True, exist_ok=True)

session = requests.Session()
session.proxies = {"http": PROXY, "https": PROXY}
session.verify = False

for font_name, url in FONT_URLS.items():
    font_path = font_dir / font_name
    if font_path.exists():
        print(f"Font {font_name} already exists, skipping...")
        continue
        
    print(f"Downloading {font_name}...")
    response = session.get(url, stream=True, timeout=300)
    response.raise_for_status()
    
    total_size = int(response.headers.get("content-length", 0))
    downloaded_size = 0
    
    with open(font_path, "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                f.write(chunk)
                downloaded_size += len(chunk)
                if total_size > 0:
                    progress = (downloaded_size / total_size) * 100
                    print(f"\rProgress: {progress:.1f}%", end="")
    print(f"\n{font_name} downloaded successfully!")

print("\nAll fonts downloaded!")