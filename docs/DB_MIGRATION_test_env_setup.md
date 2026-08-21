

## 1. 建表语句（按依赖顺序执行）

### 1.1 任务表 — `jobs`

> 17 列，对齐生产 `cabinet_extra.jobs` 真实结构（含 2026-08-07 新增的 `style` 列）。

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.jobs_job_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.jobs (
    job_id            VARCHAR(64)   NOT NULL,
    employee_id       VARCHAR(128)  NOT NULL,
    source_pdf_name   VARCHAR(256)  NOT NULL,
    source_pdf_path   VARCHAR(256)  NOT NULL,
    created_at        TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status            VARCHAR(64)   NOT NULL,
    page_count        INTEGER       NOT NULL,
    manifest_path     VARCHAR(256),
    excel_path        VARCHAR(256),
    preview_dpi       INTEGER       NOT NULL,
    export_dpi        INTEGER       NOT NULL,
    project_number    VARCHAR(128),
    cabinet_name      VARCHAR(128),
    style             VARCHAR(16)   NOT NULL DEFAULT '白底黑字',
    CONSTRAINT jobs_pkey PRIMARY KEY (job_id),
    CONSTRAINT jobs_style_check
        CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字')),
    CONSTRAINT jobs_status_check
        CHECK (status IN (
            'uploaded', 'annotating', 'queued',
            'processing_export', 'processing_slot_yolo', 'pending_slot_detection',
            'waiting_slot_review', 'processing_component_yolo', 'processing_ocr',
            'waiting_component_review', 'review_confirmed', 'detect_queued',
            'processing_excel', 'completed', 'failed'
        ))
);
```

### 1.2 ROI 表 — `rois`

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.rois_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.rois (
    id             INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.rois_id_seq'::regclass) PRIMARY KEY,
    job_id         VARCHAR(64)   NOT NULL,
    page_index     INTEGER       NOT NULL,
    roi_index      INTEGER       NOT NULL,
    label          VARCHAR(32)   NOT NULL,
    x0             INTEGER       NOT NULL,
    y0             INTEGER       NOT NULL,
    x1             INTEGER       NOT NULL,
    y1             INTEGER       NOT NULL,
    preview_w      INTEGER       NOT NULL,
    preview_h      INTEGER       NOT NULL,
    pdf_x0         DOUBLE PRECISION NOT NULL,
    pdf_y0         DOUBLE PRECISION NOT NULL,
    pdf_x1         DOUBLE PRECISION NOT NULL,
    pdf_y1         DOUBLE PRECISION NOT NULL,
    artifact_path  VARCHAR(256),
    created_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_rois_job_id
    ON cabinet_extra_test.rois(job_id);

ALTER TABLE cabinet_extra_test.rois
    ADD CONSTRAINT fk_rois_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra_test.jobs(job_id)
    ON DELETE CASCADE NOT VALID;
```

### 1.3 任务日志表 — `job_logs`

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.job_logs_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.job_logs (
    id          INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.job_logs_id_seq'::regclass) PRIMARY KEY,
    job_id      VARCHAR(64)   NOT NULL,
    log_level   VARCHAR(16)   NOT NULL,
    step_name   VARCHAR(128)  NOT NULL,
    message     TEXT          NOT NULL,
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_job_logs_job_id
    ON cabinet_extra_test.job_logs(job_id);

ALTER TABLE cabinet_extra_test.job_logs
    ADD CONSTRAINT fk_job_logs_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra_test.jobs(job_id)
    ON DELETE CASCADE NOT VALID;
```

### 1.4 元件映射表 — `component_mappings`

> 字段宽度 `VARCHAR(32)` 严格对齐 `DB_ALTER.md` 已执行的列定义。
> 唯一键：`text_info`。

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.component_mappings_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.component_mappings (
    id          INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.component_mappings_id_seq'::regclass) PRIMARY KEY,
    text_info   VARCHAR(32)   NOT NULL UNIQUE,
    line1       VARCHAR(32)   NOT NULL DEFAULT '',
    line2       VARCHAR(32)   NOT NULL DEFAULT '',
    line3       VARCHAR(32)   NOT NULL DEFAULT '',
    line4       VARCHAR(32)   NOT NULL DEFAULT '',
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### 1.5 元件检测明细表 — `component_detections`

> 字段定义严格对齐 `docs/DB_MIGRATION_component_detections.md`。
> 注意：`slot_id` 为 `VARCHAR(128)`（与 `job_logs.step_name` 一致），`detection_id` 为 `VARCHAR(64)` UNIQUE。
> style CHECK 4 枚举（最新版本，已删 `白底橘字`）。

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.component_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.component_detections (
    id               INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.component_detections_id_seq'::regclass),
    job_id           VARCHAR(64)   NOT NULL,
    slot_id          VARCHAR(128)  NOT NULL,
    detection_id     VARCHAR(64)   NOT NULL,
    score            DOUBLE PRECISION,
    id_text          VARCHAR(64)   NOT NULL DEFAULT '',
    specification    VARCHAR(64)   NOT NULL DEFAULT '',
    line1            VARCHAR(64)   NOT NULL DEFAULT '',
    line2            VARCHAR(64)   NOT NULL DEFAULT '',
    line3            VARCHAR(64)   NOT NULL DEFAULT '',
    line4            VARCHAR(64)   NOT NULL DEFAULT '',
    top_left_corner  VARCHAR(32)   NOT NULL DEFAULT '',
    top_right_corner VARCHAR(32)   NOT NULL DEFAULT '',
    review_reason    VARCHAR(64)   NOT NULL DEFAULT '',
    style            VARCHAR(16)   NOT NULL DEFAULT '白底黑字',
    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT component_detections_pkey PRIMARY KEY (id),
    CONSTRAINT component_detections_detection_id_key UNIQUE (detection_id),
    CONSTRAINT component_detections_style_check
        CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字'))
);

CREATE INDEX IF NOT EXISTS idx_component_detections_job_id
    ON cabinet_extra_test.component_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detections_slot_id
    ON cabinet_extra_test.component_detections(job_id, slot_id);

ALTER TABLE cabinet_extra_test.component_detections
    ADD CONSTRAINT fk_component_detections_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra_test.jobs(job_id)
    ON DELETE CASCADE NOT VALID;
```

### 1.6 仓位检测明细表 — `slot_detections`

> 含 `reviewed` 列（2026-08 引入，与 `DB_ALTER.md` 一致）。
> `CHECK` 约束在表后追加（与生产迁移脚本顺序保持一致）。

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.slot_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.slot_detections (
    id              INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.slot_detections_id_seq'::regclass) PRIMARY KEY,
    job_id          VARCHAR(64)   NOT NULL,
    roi_id          VARCHAR(128)  NOT NULL,
    slot_index      INTEGER       NOT NULL,
    version         VARCHAR(16)   NOT NULL DEFAULT 'raw',
    bbox_x0         INTEGER       NOT NULL,
    bbox_y0         INTEGER       NOT NULL,
    bbox_x1         INTEGER       NOT NULL,
    bbox_y1         INTEGER       NOT NULL,
    confidence      DOUBLE PRECISION,
    source_label    VARCHAR(64),
    slot_crop_path  VARCHAR(256),
    decision        VARCHAR(16),
    page_index      INTEGER,
    page_number     INTEGER,
    reviewed        BOOLEAN       NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT slot_detections_unique UNIQUE (job_id, roi_id, slot_index, version)
);

CREATE INDEX IF NOT EXISTS idx_slot_detections_job_id
    ON cabinet_extra_test.slot_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_slot_detections_job_version
    ON cabinet_extra_test.slot_detections(job_id, version);

ALTER TABLE cabinet_extra_test.slot_detections
    ADD CONSTRAINT fk_slot_detections_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra_test.jobs(job_id)
    ON DELETE CASCADE NOT VALID;

-- CHECK 约束(逐条追加,与生产迁移脚本一致)
ALTER TABLE cabinet_extra_test.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_version_check;
ALTER TABLE cabinet_extra_test.slot_detections
    ADD CONSTRAINT slot_detections_version_check
    CHECK (version IN ('raw', 'corrected', 'decision'));

ALTER TABLE cabinet_extra_test.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_bbox_check;
ALTER TABLE cabinet_extra_test.slot_detections
    ADD CONSTRAINT slot_detections_bbox_check
    CHECK (bbox_x1 > bbox_x0 AND bbox_y1 > bbox_y0);

ALTER TABLE cabinet_extra_test.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_confidence_check;
ALTER TABLE cabinet_extra_test.slot_detections
    ADD CONSTRAINT slot_detections_confidence_check
    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1));

ALTER TABLE cabinet_extra_test.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_decision_check;
ALTER TABLE cabinet_extra_test.slot_detections
    ADD CONSTRAINT slot_detections_decision_check
    CHECK (decision IS NULL OR decision IN ('approved', 'rejected', 'modified'));
```

### 1.7 元件检测任务表（MQ 异步）— `component_detection_tasks`

> 含可选的 `replay_count` 列（补偿 worker 用），建表即带上，避免后续 ALTER。

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra_test.component_detection_tasks_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra_test.component_detection_tasks (
    id              INTEGER       NOT NULL DEFAULT nextval('cabinet_extra_test.component_detection_tasks_id_seq'::regclass) PRIMARY KEY,
    task_id         VARCHAR(64)   NOT NULL,
    job_id          VARCHAR(64)   NOT NULL,
    roi_index       INTEGER       NOT NULL,
    slot_index      INTEGER       NOT NULL,
    status          VARCHAR(16)   NOT NULL DEFAULT 'queued',
    payload         JSONB,
    result_summary  JSONB,
    error_message   TEXT,
    replay_count    INTEGER       NOT NULL DEFAULT 0,
    queued_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at      TIMESTAMP WITH TIME ZONE,
    finished_at     TIMESTAMP WITH TIME ZONE,
    CONSTRAINT component_detection_tasks_task_id_key UNIQUE (task_id),
    CONSTRAINT component_detection_tasks_status_check
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled'))
);

CREATE INDEX IF NOT EXISTS idx_component_detection_tasks_job_id
    ON cabinet_extra_test.component_detection_tasks(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detection_tasks_status
    ON cabinet_extra_test.component_detection_tasks(status);

ALTER TABLE cabinet_extra_test.component_detection_tasks
    ADD CONSTRAINT fk_component_detection_tasks_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra_test.jobs(job_id)
    ON DELETE CASCADE NOT VALID;
```

---

## 2. 映射表数据迁移（`component_mappings` 灌库）

> 数据来源于仓库 `sql/component_mappings.sql`，
> 迁移目标 schema 从 `cabinet_extra` 改为 `cabinet_extra_test`，**其余完全一致**。

```sql
SET search_path TO cabinet_extra_test, public;

INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L1（实心圆元件）', 'L1 PHASE (BEFORE SW.)', 'L1 相 (掣前)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L2（实心圆元件）', 'L2 PHASE(BEFORE SW.)', 'L2 相 (掣前)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L3（实心圆元件）', 'L3 PHASE (BEFORE SW.)', 'L3 相 (掣前)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L1（空心圆元件）', 'L1 PHASE (AFTER SW.)', 'L1 相 (掣後)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L2（空心圆元件）', 'L2 PHASE (AFTER SW.)', 'L2 相 (掣後)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L3（空心圆元件）', 'L3 PHASE (AFTER SW.)', 'L3 相 (掣後)', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('N', 'NORMAL SUPPLY', '正常供電', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('E', 'ESSENTIAL SUPPLY', '緊急供電', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('ET', 'ESSENTIAL TRIP', '緊急供電跳脫', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('H', 'HEATER', '加熱器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('FAULT', 'FAULT', '故障', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('START', 'START', '啟動', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BR', 'BUZZER', '蜂鳴器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('ME', 'MUTE', '靜音', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD/BY', 'VFD/BYPASS', '變頻器/旁路', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/O/A', 'MANUAL/OFF/AUTO', '手動/關閉/自動', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD RUN', 'VFD RUNNING', '變頻器運行', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('VFD FAULT', 'VFD FAULT', '變頻器故障', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('EV', 'EV TRIP', '電動汽車充電跳脫', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('KEY BOX', 'KEY BOX', '', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DC', 'DC SUPPLY HEALTHY', '直流電電源供電正常', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('FS', 'FIRE TRIP', '消防跳離', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/A', 'MANUAL/AUTO', '手動/自動', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVO', 'CHILLED WATER VALVE OPEN', '冷凍水閥開啟', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVC', 'CHILLED WATER VALVE CLOSE', '冷凍水閥關閉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('COVO', 'CONDENSING WATER VALVE OPEN', '冷凝水閥開啟', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('COVC', 'CONDENSING WATER VALVE CLOSE', '冷凝水閥關閉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('TVSS', 'TVSS', '瞬態電壓浪湧抑制器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SUPPLY KWH METER CHAMBER', 'SUPPLY KWH METER CHAMBER', '電力公司電錶箱', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC CHARGER', '30V DC CHARGER', '30V 直流充電器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB', '100A TPN MCCB FOR', '100A 三相模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC BATTERY', '30V DC BATTERY', '30V 直流電池', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CABLE COMPARTMENT', 'CABLE COMPARTMENT', '接線倉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('L.T.', 'LAMP TEST', '指示燈測試', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('E-STOP', 'E-STOP', '急停', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PA-I 05', 'DIGITAL MULTI-FUNCTION METER', '多功能電子錶', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('C&S DPR E/F', 'DIGITAL PROTECTION', 'RELAY(E/F)', '電子保護繼電器(漏電)', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('C&S DPR O/L & E/F', 'DIGITAL PROTECTION', 'RELAY(O/C&E/F)', '電子式保護繼電器(過載及漏電)', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('(CLP) SUPPLY CO''S C.T. CHAMBER', 'SUPPLY CO''S C.T. CHAMBER', '電力公司變流器箱', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CONTROL COMPARTMENT', 'CONTROL COMPARTMENT', '自動轉換開關控制倉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M/S/A', 'MANUAL / STOP / AUTO', '手動 / 停止 / 自動', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('T/N', 'TEST / NORMAL', '測試 / 正常', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPD', 'SURGE PROTECTIVE DEVICE', '浪湧保護器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BBC.', 'BUSBAR COMPARTMENT', '匯流排倉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('O/C&E/F DPR C&S', 'DIGITAL PROTECTION', 'RELAY(O/C&E/F)', '電子式保護繼電器 (過載及漏電)', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NPA', 'NORMAL POWER ALARM', 'RELAY(O/C&E/F)', '正常供電警報', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DPM', 'DIGITAL POWER METER', '電子多功能電錶', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('T', 'TRIP', '跳脫指示', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('1', 'ACB ON', '氣掣開啟', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('2', 'ACB OFF', '氣掣關閉', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('3', 'ACB TRIP', '氣掣跳脫', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('4', 'RESET', '重置', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BUSDUCT COMPARTMENT', 'BUSDUCT COMPARTMENT', '母線槽隔室', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('STOP', 'STOP', '停止', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPACE', 'SPACE', '空置空間', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DUMMY', 'DUMMY', '假面板', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NA', 'NA', '空置位', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CVM', 'CVM', '電壓監測儀', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DM', 'DIGITAL POWER METER', '電子錶', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW', '100A TPN F/SW FOR', '100A 三相熔絲開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('800A TPN SWITCH', '800A TPN SWITCH FOR', '800A 三相刀掣開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('DPA', 'DIGITAL POWER', 'ANALYZER', '多功能電路分析表', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CDG31 O/C O/C O/C', 'IDMT OVERCURRENT', 'PROTECTION RELAY', '過載保護繼電器', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('CDG11 E/F', 'IDMT EARTH FAULT', 'PROTECTION RELAY', '漏電保護繼電器', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('6TPFC', 'POWER FACTOR CONTROLLER', '功率因數繼電器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('RELEASE', 'KEY RELEASE', '鑰匙釋放', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BYPASS', 'BYPASS', '旁路', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP ACB FOR', '100A DP ACB FOR 100A', '100A 二極空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP ACB FROM', '100A DP ACB FROM', '100A 二極空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP MCCB FROM', '100A DP MCCB FROM 100A', '100A 二極模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP MCCB FOR', '100A DP MCCB FOR', '100A 二極模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN ACB FOR', '100A TPN ACB FOR', '100A 三相中性空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP SWITCH FOR', '100A DP SWITCH FOR', '100A 二極普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN ACB FROM', '100A TPN ACB FROM', '100A 三相中性空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB FROM', '100A TPN MCCB FROM', '100A 三相中性模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP SWITCH FROM', '100A DP SWITCH FROM', '100A 二極普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP F/SW FROM', '100A DP F/SW FROM', '100A 二極隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW FROM', '100A TPN F/SW FROM', '100A 三相中性隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN SWITCH FROM', '100A TPN SWITCH FROM', '100A 三相中性普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN SWITCH FOR', '100A TPN SWITCH FOR', '100A 三相中性普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN F/SW FOR', '100A TPN F/SW FOR', '100A 三相中性隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A TPN MCCB FOR', '100A TPN MCCB FOR', '100A 三相中性模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A DP F/SW FOR', '100A DP F/SW FOR', '100A 二極隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE ACB FROM', '100A 4 POLE ACB FROM', '100A 四極空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE ACB FOR', '100A 4 POLE ACB FOR', '100A 四極空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB FROM', '100A 4 POLE MCCB FROM', '100A 四極模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE F/SW FROM', '100A 4 POLE F/SW FROM', '100A 四極隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB FOR', '100A 4 POLE MCCB FOR', '100A 四極模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE F/SW FOR', '100A 4 POLE F/SW FOR', '100A 四極隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE SWITCH FOR', '100A 4 POLE SWITCH FOR', '100A 四極普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE SWITCH FROM', '100A 4 POLE SWITCH FROM', '100A 四極普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP ACB FOR', '100V DP ACB FOR', '100V 二極空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP ACB FROM', '100V DP ACB FROM', '100V 二極空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP MCCB FROM', '100V DP MCCB FROM', '100V 二極模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP F/SW FROM', '100V DP F/SW FROM', '100V 二極隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP MCCB FOR', '100V DP MCCB FOR', '100V 二極模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP SWITCH FOR', '100V DP SWITCH FOR', '100V 二極普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP F/SW FOR', '100V DP F/SW FOR', '100V 二極隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V DP SWITCH FROM', '100V DP SWITCH FROM', '100V 二極普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN ACB FROM', '100V TPN ACB FROM', '100V 三相中性空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN ACB FOR', '100V TPN ACB FOR', '100V 三相中性空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN MCCB FROM', '100V TPN MCCB FROM', '100V 三相中性模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN MCCB FOR', '100V TPN MCCB FOR', '100V 三相中性模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW FROM', '100V TPN F/SW FROM', '100V 三相中性隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW FOR', '100V TPN F/SW FOR', '100V 三相中性隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN SWITCH FOR', '100V TPN SWITCH FOR', '100V 三相中性普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN SWITCH FROM', '100V TPN SWITCH FROM', '100V 三相中性普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE ACB FOR', '100V 4 POLE ACB FOR', '100V 四極空氣斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE ACB FROM', '100V 4 POLE ACB FROM', '100V 四極空氣斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE MCCB FROM', '100V 4 POLE MCCB FROM', '100V 四極模殼斷路器由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE MCCB FOR', '100V 4 POLE MCCB FOR', '100V 四極模殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE F/SW FOR', '100V 4 POLE F/SW FOR', '100V 四極隔離開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE F/SW FROM', '100V 4 POLE F/SW FROM', '100V 四極隔離開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE SWITCH FROM', '100V 4 POLE SWITCH FROM', '100V 四極普通開關由', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V 4 POLE SWITCH FOR', '100V 4 POLE SWITCH FOR', '100V 四極普通開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100A 4 POLE MCCB', '100A 4 POLE MCCB FOR', '100A 四極殼斷路器供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('100V TPN F/SW', '100V TPN F/SW FOR', '100V 三相熔絲開關供', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('30V DC BATTERY & CHARGER', '30V DC', 'BATTERY & CHARGER', '30V 直流電池連充電器', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PO', 'PO', '電源輸出端', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('R/L', 'R/L', '右/左相', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('M', 'M', '馬達', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('NT', 'NT', '零線端子', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPACE FOR 200A MCCB', 'SPACE FOR 200A MCCB', '預留 200 A塑殼斷路器安裝空間', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('SPARE', 'SPARE', '備位', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('BUZZER', 'BUZZER', '蜂鳴器', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('PA', 'PA', '電流表', '', '');
INSERT INTO cabinet_extra_test.component_mappings (text_info, line1, line2, line3, line4) VALUES ('B.B.C.', 'BUSBAR COMPARTMENT', '匯流排倉', '', '');
```

> 数据条数：`127` 条。
> 如后续映射表更新，需要重新跑对应 INSERT（带 `ON CONFLICT (text_info) DO UPDATE`
> 的 upsert 形式，见 §5 增量同步）。

