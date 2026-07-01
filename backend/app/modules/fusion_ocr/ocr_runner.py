from __future__ import annotations

import os
from pathlib import Path
from typing import Any


os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")


def build_ocr(det_model_dir: Path, rec_model_dir: Path) -> Any:
    from paddleocr import PaddleOCR

    return PaddleOCR(
        text_detection_model_dir=str(det_model_dir),
        text_recognition_model_dir=str(rec_model_dir),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )


def run_ocr(ocr: Any, image_path: Path) -> dict[str, Any]:
    predictions = ocr.predict(str(image_path))
    if not predictions:
        return {"rec_texts": [], "rec_scores": [], "status": "empty"}
    result = predictions[0]
    return {
        "rec_texts": list(result.get("rec_texts") or []),
        "rec_scores": [float(score) for score in (result.get("rec_scores") or [])],
        "status": "success",
    }
