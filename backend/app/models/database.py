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
    status TEXT NOT NULL
          CONSTRAINT jobs_status_check
          CHECK (status IN (
              'uploaded', 'annotating', 'queued',
              'processing_export', 'processing_slot_yolo', 'pending_slot_detection',
              'waiting_slot_review', 'processing_component_yolo', 'processing_ocr',
              'waiting_component_review', 'review_confirmed', 'detect_queued',
              'processing_excel', 'completed', 'failed'
          )),
    page_count INTEGER NOT NULL,
    manifest_path TEXT,
    excel_path TEXT,
    preview_dpi INTEGER NOT NULL,
    export_dpi INTEGER NOT NULL,
    project_number TEXT,
    cabinet_name TEXT,
    style TEXT NOT NULL DEFAULT '白底黑字'
          CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字'))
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

-- 元件映射表. 字段宽度严格对齐 PG alter.md 实际库(varchar(32),INTEGER+sequence).
-- 历史: 之前在 DB_SCHEMA 里写 TEXT/SERIAL,但 PG 实际列是 varchar(32)/INTEGER+sequence;
-- 若 init_db() 重跑 CREATE TABLE IF NOT EXISTS 会保留旧 TEXT 列;
-- 实际库由 alter.md 直接 ALTER TYPE 收窄,本 DDL 与实际库当前一致.
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.component_mappings_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.component_mappings (
    id            INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.component_mappings_id_seq'::regclass) PRIMARY KEY,
    text_info     VARCHAR(32)   NOT NULL UNIQUE,
    line1         VARCHAR(32)   NOT NULL DEFAULT '',
    line2         VARCHAR(32)   NOT NULL DEFAULT '',
    line3         VARCHAR(32)   NOT NULL DEFAULT '',
    line4         VARCHAR(32)   NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- 元件检测明细表(2026-08-06 迁库). 建表 SQL 同步见 docs/DB_MIGRATION_component_detections.md.
-- 字段类型已对齐 alter.md 实际库(VARCHAR(64)/NOT NULL DEFAULT ''),非空字段不能省略.
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.component_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.component_detections (
    id               INTEGER NOT NULL DEFAULT nextval('cabinet_extra.component_detections_id_seq'::regclass) PRIMARY KEY,
    job_id           VARCHAR(64)  NOT NULL,
    slot_id          VARCHAR(128) NOT NULL,
    detection_id     VARCHAR(64)  NOT NULL UNIQUE,
    score            DOUBLE PRECISION,
    id_text          VARCHAR(64)  NOT NULL DEFAULT '',
    specification    VARCHAR(64)  NOT NULL DEFAULT '',
    line1            VARCHAR(64)  NOT NULL DEFAULT '',
    line2            VARCHAR(64)  NOT NULL DEFAULT '',
    line3            VARCHAR(64)  NOT NULL DEFAULT '',
    line4            VARCHAR(64)  NOT NULL DEFAULT '',
    top_left_corner  VARCHAR(32)  NOT NULL DEFAULT '',
    top_right_corner VARCHAR(32)  NOT NULL DEFAULT '',
    review_reason    VARCHAR(64)  NOT NULL DEFAULT '',
    style            VARCHAR(16)  NOT NULL DEFAULT '白底黑字'
                    CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_component_detections_job_id
    ON cabinet_extra.component_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detections_slot_id
    ON cabinet_extra.component_detections(job_id, slot_id);

-- 仓位检测明细表(2026-08-06 迁库). 建表 SQL 同步见 docs/DB_MIGRATION_slot_detections.md.
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.slot_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.slot_detections (
    id            INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.slot_detections_id_seq'::regclass) PRIMARY KEY,
    job_id        VARCHAR(64)   NOT NULL,
    roi_id        VARCHAR(128)  NOT NULL,
    slot_index    INTEGER       NOT NULL,
    version       VARCHAR(16)   NOT NULL DEFAULT 'raw'
                  CHECK (version IN ('raw', 'corrected', 'decision')),
    bbox_x0       INTEGER       NOT NULL,
    bbox_y0       INTEGER       NOT NULL,
    bbox_x1       INTEGER       NOT NULL,
    bbox_y1       INTEGER       NOT NULL,
    confidence    DOUBLE PRECISION
                  CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    source_label  VARCHAR(64),
    slot_crop_path VARCHAR(256),
    decision      VARCHAR(16)
                  CHECK (decision IS NULL OR decision IN ('approved', 'rejected', 'modified')),
    page_index    INTEGER,
    page_number   INTEGER,
    created_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT slot_detections_unique UNIQUE (job_id, roi_id, slot_index, version),
    CONSTRAINT slot_detections_bbox_check CHECK (bbox_x1 > bbox_x0 AND bbox_y1 > bbox_y0)
);

CREATE INDEX IF NOT EXISTS idx_slot_detections_job_id
    ON cabinet_extra.slot_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_slot_detections_job_version
    ON cabinet_extra.slot_detections(job_id, version);

-- 元件检测任务表(MQ 异步化). UUID4 hex task_id,状态机 queued/running/succeeded/failed/cancelled.
CREATE TABLE IF NOT EXISTS cabinet_extra.component_detection_tasks (
    id            SERIAL PRIMARY KEY,
    task_id       VARCHAR(64) NOT NULL UNIQUE,
    job_id        VARCHAR(64) NOT NULL,
    roi_index     INTEGER     NOT NULL,
    slot_index    INTEGER     NOT NULL,
    status        VARCHAR(16) NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    payload       JSONB,
    result_summary JSONB,
    error_message TEXT,
    queued_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at    TIMESTAMP WITH TIME ZONE,
    finished_at   TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_component_detection_tasks_job_id
    ON cabinet_extra.component_detection_tasks(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detection_tasks_status
    ON cabinet_extra.component_detection_tasks(status);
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
    "review_confirmed",
    "detect_queued",
    "processing_excel",
    "completed",
    "failed",
]

PIPELINE_SCHEMA_VERSION = "ui_extract_roi_pipeline_v1"
LEGACY_API_SCHEMA_VERSION = "api_freeze_v1"
