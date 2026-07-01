"""Test script for mock OCR data generation and Excel export."""
from __future__ import annotations

import json
from pathlib import Path

# Setup path
project_root = Path(__file__).parent.parent
backend_dir = project_root / "backend"

# Add backend to path
import sys
sys.path.insert(0, str(backend_dir))

from app.services.mock_data_service import MockOcrGenerator, build_enhanced_mock_pipeline_contract
from app.models.schemas import AppContext


def test_mock_data_generation():
    print("=== Testing Mock OCR Data Generation ===")
    
    generator = MockOcrGenerator(random_seed=42)
    
    test_cases = [
        ("normal", "正常识别场景"),
        ("missing_id", "缺失仓号场景"),
        ("invalid_id", "仓号格式无效场景"),
        ("low_confidence_components", "组件低置信度场景"),
        ("very_low_confidence", "极低置信度场景"),
        ("misrecognized_components", "字符误识别场景"),
        ("missing_line_name", "缺失线路名场景"),
        ("error_id_no_hash", "仓号缺少#符号"),
        ("error_id_no_letter", "仓号缺少字母"),
        ("error_id_no_number", "仓号缺少数字"),
        ("error_id_chinese", "仓号包含中文"),
        ("error_id_special_chars", "仓号包含特殊字符"),
        ("error_line_name_empty", "线路名为空"),
        ("error_line_name_chinese", "线路名包含中文"),
        ("error_component_empty", "组件OCR结果为空"),
        ("error_component_chinese", "组件包含中文"),
        ("error_component_invalid_current", "组件电流无效"),
        ("error_component_extra_fields", "组件字段过多"),
        ("duplicate_detection_ids", "重复检测ID"),
        ("out_of_bounds_coords", "坐标越界"),
        ("negative_confidence", "负置信度"),
        ("confidence_over_1", "置信度超1"),
        ("empty_ocr_texts", "OCR文本为空"),
        ("null_ocr_results", "OCR结果为None"),
        ("very_long_text", "超长文本"),
        ("unicode_characters", "Unicode字符"),
        ("missing_detections", "无检测结果"),
        ("extra_detections", "过多检测结果"),
        ("mixed_valid_invalid", "混合有效无效"),
        ("partial_data", "部分数据"),
    ]
    
    for slot_type, description in test_cases:
        print(f"\n--- {description} ({slot_type}) ---")
        
        try:
            slot = generator.generate_slot("test_roi_001", 1, 1, 1, slot_type)
            
            print(f"  Slot ID: {slot.slot_id}")
            print(f"  Category: {slot.slot_category}")
            print(f"  Recognized Code: {slot.recognized_code!r}")
            print(f"  Confidence: {slot.confidence:.4f}")
            print(f"  Failure Reason: {slot.failure_reason!r}")
            print(f"  Detection Count: {len(slot.detections)}")
            print(f"  OCR Results Count: {len(slot.ocr_results)}")
            
            for det in slot.detections:
                ocr = slot.ocr_results.get(det.detection_id)
                if ocr is None:
                    print(f"    - {det.label:20} ocr_results: None")
                else:
                    print(f"    - {det.label:20} texts: {ocr.rec_texts}")
                    print(f"              scores: {ocr.rec_scores}")
                    print(f"              confidence: {ocr.confidence:.4f}")
                    print(f"              status: {ocr.status}")
            print("  [OK]")
        except Exception as e:
            print(f"  [ERROR] {type(e).__name__}: {e}")
    
    print("\n=== Mock Data Generation Test Completed ===")


def test_excel_export_flow():
    print("\n=== Testing Excel Export Flow ===")
    
    from app.core.config import load_config
    from app.core.utils import write_simple_xlsx
    
    config_path = project_root / "config" / "config.yaml"
    config = load_config(config_path)
    
    ctx = AppContext(
        base_dir=project_root,
        config_path=config_path,
        config=config,
        storage_root=project_root / "data" / "runtime_data",
        db_path=project_root / "data" / "runtime_data" / "test.db",
        preview_dpi=120,
        export_dpi=450,
        pipeline_mode="mock",
        poll_interval_ms=1800,
    )
    
    job_root = ctx.resolve_job_root({
        "employee_id": "test_employee",
        "created_at": "2026-06-30 10:00:00",
        "job_id": "test_job_20260630_000001",
    })
    job_root.mkdir(parents=True, exist_ok=True)
    
    mock_job_row = {
        "job_id": "test_job_20260630_000001",
        "employee_id": "test_employee",
        "source_pdf_name": "test.pdf",
        "source_pdf_path": str(job_root / "input" / "test.pdf"),
        "created_at": "2026-06-30 10:00:00",
        "updated_at": "2026-06-30 10:00:00",
        "status": "annotating",
        "page_count": 2,
        "pipeline_mode": "mock",
        "preview_dpi": 120,
        "export_dpi": 450,
    }
    
    mock_manifest = {
        "rois": [
            {
                "roi_id": "roi_001",
                "page_index": 0,
                "page_number": 1,
                "roi_index": 0,
                "roi_png_path": "roi/roi_001.png",
            },
            {
                "roi_id": "roi_002",
                "page_index": 0,
                "page_number": 1,
                "roi_index": 1,
                "roi_png_path": "roi/roi_002.png",
            },
        ]
    }
    
    manifest_path = job_root / "roi" / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(mock_manifest, indent=2), encoding="utf-8")
    
    try:
        pipeline_payload = build_enhanced_mock_pipeline_contract(ctx, mock_job_row, manifest_path)
        
        print(f"\nGenerated Data Summary:")
        print(f"  Slot Summary: {pipeline_payload['slot_summary']['summary']}")
        print(f"  Component Summary: {pipeline_payload['component_summary']['summary']}")
        print(f"  OCR Summary: {pipeline_payload['ocr_summary']['summary']}")
        print(f"  Pipeline Result: {pipeline_payload['pipeline_result']['summary']}")
        
        excel_rows = pipeline_payload["excel_rows"]
        print(f"\nExcel Rows Generated: {len(excel_rows)}")
        
        for i, row in enumerate(excel_rows[:5], 1):
            print(f"\n  Row {i}:")
            print(f"    recognized_code: {row.get('recognized_code', '')}")
            print(f"    matched_name: {row.get('matched_name', '')}")
            print(f"    confidence: {row.get('confidence', 0):.4f}")
            print(f"    status: {row.get('status', '')}")
            print(f"    component_count: {row.get('component_count', 0)}")
            print(f"    review_reason: {row.get('review_reason', '')}")
        
        excel_path = project_root / "data" / "test_output.xlsx"
        write_simple_xlsx(excel_path, excel_rows)
        print(f"\nExcel file generated: {excel_path}")
        print(f"File size: {excel_path.stat().st_size} bytes")
        
        print("\n=== Excel Export Flow Test Completed ===")
        
    finally:
        if manifest_path.exists():
            manifest_path.unlink()


if __name__ == "__main__":
    test_mock_data_generation()
    test_excel_export_flow()
