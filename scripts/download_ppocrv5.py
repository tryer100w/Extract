import os
import ssl

os.environ['HTTP_PROXY'] = 'http://58.220.95.32:80'
os.environ['HTTPS_PROXY'] = 'http://58.220.95.32:80'
os.environ['REQUESTS_CA_BUNDLE'] = ''
os.environ['CURL_CA_BUNDLE'] = ''

ssl._create_default_https_context = ssl._create_unverified_context

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

import requests
requests.packages.urllib3.disable_warnings()
from requests.adapters import HTTPAdapter
session = requests.Session()
session.verify = False

from modelscope.hub.snapshot_download import snapshot_download

det_model = snapshot_download(
    'PaddlePaddle/PP-OCRv5_server_det',
    cache_dir='models/paddleocr'
)
print(f"Detection model downloaded to: {det_model}")

rec_model = snapshot_download(
    'PaddlePaddle/PP-OCRv5_server_rec',
    cache_dir='models/paddleocr'
)
print(f"Recognition model downloaded to: {rec_model}")

print("PP-OCRv5 models downloaded successfully!")