import os
import ssl

os.environ['HTTP_PROXY'] = 'http://58.220.95.32:80'
os.environ['HTTPS_PROXY'] = 'http://58.220.95.32:80'

ssl._create_default_https_context = ssl._create_unverified_context

import requests
requests.packages.urllib3.disable_warnings()

from paddleocr import PaddleOCR

print("Downloading default PaddleOCR models with proxy...")
ocr = PaddleOCR(use_angle_cls=False, lang='ch', device='cpu')
print("Default models downloaded successfully!")