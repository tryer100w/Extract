# 数据库 DDL 全量文档

> 与代码保持一致:`backend/app/models/database.py` 的 `DB_SCHEMA` 字符串。
> **请由具备 `cabinet_extra` 写权限的运维人员执行**(建议先在 dev 库验证,再上 prod)。

## 0. 适用范围

- 库: PostgreSQL (与 psycopg2 兼容)
- 模式(schema): `cabinet_extra`
- 执行入口: `psql` / `pgAdmin` / DataGrip 任选
- 幂等性: 全部 `CREATE ... IF NOT EXISTS`,可重复执行

## 1. 执行顺序

1. `jobs` 与 `rois`(核心表,最早建)
2. `component_mappings`(识别码映射字典)
3. `component_detections`(元件明细,2026-08-06 迁库)
4. `slot_detections`(仓位检测明细,2026-08-06 迁库)
5. `component_detection_tasks`(MQ 任务表,2026-08-06 新增)
6. 校验:`\d cabinet_extra.component_detection_tasks`

---

## 2. DDL 全量脚本

```sql
-- ============================================================
-- 2.1 任务主表 jobs
-- ============================================================
CREATE TABLE IF NOT EXISTS cabinet_extra.jobs (
    job_id           TEXT PRIMARY KEY,
    employee_id      TEXT NOT NULL,
    source_pdf_name  TEXT NOT NULL,
    source_pdf_path  TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    status           TEXT NOT NULL,
    page_count       INTEGER NOT NULL,
    manifest_path    TEXT,
    excel_path       TEXT,
    preview_dpi      INTEGER NOT NULL,
    export_dpi       INTEGER NOT NULL,
    project_number   TEXT,
    cabinet_name     TEXT
);

-- ============================================================
-- 2.2 感兴趣区域 rois
-- ============================================================
CREATE TABLE IF NOT EXISTS cabinet_extra.rois (
    id            SERIAL PRIMARY KEY,
    job_id        TEXT NOT NULL,
    page_index    INTEGER NOT NULL,
    roi_index     INTEGER NOT NULL,
    label         TEXT NOT NULL,
    x0            INTEGER NOT NULL,
    y0            INTEGER NOT NULL,
    x1            INTEGER NOT NULL,
    y1            INTEGER NOT NULL,
    preview_w     INTEGER NOT NULL,
    preview_h     INTEGER NOT NULL,
    pdf_x0        REAL NOT NULL,
    pdf_y0        REAL NOT NULL,
    pdf_x1        REAL NOT NULL,
    pdf_y1        REAL NOT NULL,
    artifact_path TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE(job_id, page_index, roi_index)
);

-- ============================================================
-- 2.3 元件识别码映射字典 component_mappings
-- ============================================================
CREATE TABLE IF NOT EXISTS cabinet_extra.component_mappings (
    id          SERIAL PRIMARY KEY,
    text_info   TEXT NOT NULL UNIQUE,
    line1       TEXT NOT NULL DEFAULT '',
    line2       TEXT NOT NULL DEFAULT '',
    line3       TEXT NOT NULL DEFAULT '',
    line4       TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 2.4 元件检测明细 component_detections
--   - 与 docs/DB_MIGRATION_component_detections.md 等价
--   - 字段类型已对齐 alter.md 实际库
-- ============================================================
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

-- ============================================================
-- 2.5 仓位检测明细 slot_detections
--   - 与 docs/DB_MIGRATION_slot_detections.md 等价
-- ============================================================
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

-- ============================================================
-- 2.6 元件检测任务表 component_detection_tasks (MQ 异步化)
--   - 状态机: queued / running / succeeded / failed / cancelled
--   - task_id 由 producer 端生成 (UUID4 hex, 32 字符)
-- ============================================================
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
```

---

## 3. 应用层提示

- `ctx.init_db()` 会**全量执行** `DB_SCHEMA` 中的所有语句(因为 `IF NOT EXISTS`,幂等)。
- 启动顺序应先建表,再启 HTTP / consumer。
- 已存在的老表(无写权限)会被 `CREATE TABLE IF NOT EXISTS` 跳过,无副作用。
- 应用层**不会**修改已建表的字段(避免 `InsufficientPrivilege`);新增字段由 DBA 单独 ALTER。

## 4. 常见权限问题

```
psycopg2.errors.InsufficientPrivilege: 错误: 必须是表 component_detections 的属主
```

→ 当前 DB 用户不是已建表的属主。两种解法:
1. 用表的属主账号(如 `postgres`)执行 `GRANT ALL ON cabinet_extra.<table> TO FSL_user;`
2. 联系 DBA 重设属主:`ALTER TABLE cabinet_extra.component_detections OWNER TO FSL_user;`

## 5. 历史兼容

- 已存在的 `jobs` / `rois` / `component_mappings` 表结构与上述 DDL 一致时,`IF NOT EXISTS` 直接跳过。
- 历史 `alter.md` 已记录的部分字段类型/默认值,本文件已对齐。
- 不再使用的旧表/字段(若存在)由 DBA 单独清理,**不在本 DDL 范围**。