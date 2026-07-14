import paddleocr
print(f"PaddleOCR version: {paddleocr.__version__}")

import inspect
from paddleocr import PaddleOCR
source = inspect.getsourcefile(PaddleOCR)
print(f"PaddleOCR source: {source}")