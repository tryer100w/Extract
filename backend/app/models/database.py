"""Database schema definitions and constants.

迁移自 app.models.schemas，包含数据库表定义与 schema 版本常量。
"""
from __future__ import annotations

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS cabinet_extra.jobs (
    job_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    source_pdf_name TEXT NOT NULL,
    source_pdf_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    page_count INTEGER NOT NULL,
    manifest_path TEXT,
    slot_summary_path TEXT,
    component_summary_path TEXT,
    ocr_summary_path TEXT,
    excel_path TEXT,
    preview_dpi INTEGER NOT NULL,
    export_dpi INTEGER NOT NULL,
    project_number TEXT,
    cabinet_name TEXT
);

CREATE TABLE IF NOT EXISTS cabinet_extra.rois (
    id SERIAL PRIMARY KEY,
    job_id TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    roi_index INTEGER NOT NULL,
    label TEXT NOT NULL,
    x0 INTEGER NOT NULL,
    y0 INTEGER NOT NULL,
    x1 INTEGER NOT NULL,
    y1 INTEGER NOT NULL,
    preview_w INTEGER NOT NULL,
    preview_h INTEGER NOT NULL,
    pdf_x0 REAL NOT NULL,
    pdf_y0 REAL NOT NULL,
    pdf_x1 REAL NOT NULL,
    pdf_y1 REAL NOT NULL,
    artifact_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, page_index, roi_index)
);

CREATE TABLE IF NOT EXISTS cabinet_extra.component_mappings (
    id SERIAL PRIMARY KEY,
    text_info TEXT NOT NULL UNIQUE,
    line1 TEXT NOT NULL DEFAULT '',
    line2 TEXT NOT NULL DEFAULT '',
    line3 TEXT NOT NULL DEFAULT '',
    line4 TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

JOB_STATUS_OPTIONS = [
    "uploaded",
    "annotating",
    "queued",
    "processing_export",
    "processing_slot_yolo",
    "pending_slot_detection",
    "waiting_slot_review",
    "processing_component_yolo",
    "processing_ocr",
    "waiting_component_review",
    "processing_excel",
    "completed",
    "failed",
]

PIPELINE_SCHEMA_VERSION = "ui_extract_roi_pipeline_v1"
LEGACY_API_SCHEMA_VERSION = "api_freeze_v1"
