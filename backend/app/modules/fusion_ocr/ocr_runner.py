from __future__ import annotations

import os
from pathlib import Path
from typing import Any


os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")


def build_ocr(det_model_dir: Path, rec_model_dir: Path, device: str = None) -> Any:
    from paddleocr import PaddleOCR

    use_gpu = device is not None and device != "cpu"
    return PaddleOCR(
        text_detection_model_dir=str(det_model_dir),
        text_recognition_model_dir=str(rec_model_dir),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        use_gpu=use_gpu,
        enable_mkldnn=not use_gpu,
        cpu_threads=10,
    )


def run_ocr(ocr: Any, image_path: Path) -> dict[str, Any]:
    import cv2
    import numpy as np
    
    image = cv2.imread(str(image_path))
    if image is None:
        image = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
    
    if image is None:
        return {"rec_texts": [], "rec_scores": [], "status": "error"}
    
    predictions = ocr(image)
    
    rec_texts = []
    rec_scores = []
    
    if isinstance(predictions, tuple) and len(predictions) >= 2:
        rec_res = predictions[1]
        for item in rec_res:
            if isinstance(item, tuple) and len(item) >= 2:
                text, score = item[0], item[1]
                rec_texts.append(text)
                rec_scores.append(float(score))
    elif isinstance(predictions, list) and len(predictions) > 0:
        result = predictions[0]
        for item in result:
            if isinstance(item, list) and len(item) >= 2:
                rec_result = item[1]
                if isinstance(rec_result, tuple) and len(rec_result) >= 2:
                    text, score = rec_result[0], rec_result[1]
                    rec_texts.append(text)
                    rec_scores.append(float(score))
    
    return {
        "rec_texts": rec_texts,
        "rec_scores": rec_scores,
        "status": "success" if rec_texts else "empty",
    }
