-- 1. 新增仓位审核状态字段
ALTER TABLE cabinet_extra.slot_detections
    ADD COLUMN IF NOT EXISTS reviewed BOOLEAN NOT NULL DEFAULT FALSE;

-- 2. 收紧 jobs.status 白名单(已存在则先 drop)
ALTER TABLE cabinet_extra.jobs
    DROP CONSTRAINT IF EXISTS jobs_status_check;
ALTER TABLE cabinet_extra.jobs
    ADD CONSTRAINT jobs_status_check
    CHECK (status IN (
        'uploaded', 'annotating', 'queued',
        'processing_export', 'processing_slot_yolo', 'pending_slot_detection',
        'waiting_slot_review', 'processing_component_yolo', 'processing_ocr',
        'waiting_component_review', 'review_confirmed', 'detect_queued',
        'processing_excel', 'completed', 'failed'
    ));