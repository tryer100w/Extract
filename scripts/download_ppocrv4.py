import os
import ssl

os.environ['HTTP_PROXY'] = 'http://58.220.95.32:80'
os.environ['HTTPS_PROXY'] = 'http://58.220.95.32:80'

ssl._create_default_https_context = ssl._create_unverified_context

from modelscope.hub.snapshot_download import snapshot_download

det_model = snapshot_download(
    'PaddlePaddle/PP-OCRv4_server_det',
    cache_dir='models/paddleocr'
)
print(f"Detection model downloaded to: {det_model}")

rec_model = snapshot_download(
    'PaddlePaddle/PP-OCRv4_server_rec',
    cache_dir='models/paddleocr'
)
print(f"Recognition model downloaded to: {rec_model}")

print("PP-OCRv4 models downloaded successfully!")