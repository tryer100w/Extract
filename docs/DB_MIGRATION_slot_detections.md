# 仓位明细迁库 — 待用户执行的 DDL

> 本文件由 spec `slot-detections-to-postgres` 自动生成。
> **请由具备 `cabinet_extra` 写权限的运维人员执行**。执行完毕后,再启动应用层代码改造。

## 执行顺序

1. 执行"CREATE TABLE slot_detections"(含 sequence / 表 / 索引);
2. 执行"添加外键与 CHECK 约束";
3. 校验:`\d cabinet_extra.slot_detections`。

---

## 1. 新建 slot_detections 仓位明细表

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.slot_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.slot_detections (
    id            INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.slot_detections_id_seq'::regclass) PRIMARY KEY,
    job_id        VARCHAR(64)   NOT NULL,
    roi_id        VARCHAR(128)  NOT NULL,
    slot_index    INTEGER       NOT NULL,
    version       VARCHAR(16)   NOT NULL DEFAULT 'raw',
    bbox_x0       INTEGER       NOT NULL,
    bbox_y0       INTEGER       NOT NULL,
    bbox_x1       INTEGER       NOT NULL,
    bbox_y1       INTEGER       NOT NULL,
    confidence    DOUBLE PRECISION,
    source_label  VARCHAR(64),
    slot_crop_path VARCHAR(256),
    decision      VARCHAR(16),
    page_index    INTEGER,
    page_number   INTEGER,
    created_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT slot_detections_unique UNIQUE (job_id, roi_id, slot_index, version)
);

-- 外键(若 jobs.job_id 重命名为其他,改用实际列名)
ALTER TABLE cabinet_extra.slot_detections
    ADD CONSTRAINT fk_slot_detections_job_id
    FOREIGN KEY (job_id)
    REFERENCES cabinet_extra.jobs (job_id)
    ON DELETE CASCADE
    NOT VALID;

-- 索引CREATE INDEX IF NOT EXISTS idx_slot_detections_job_id
    ON cabinet_extra.slot_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_slot_detections_job_version
    ON cabinet_extra.slot_detections(job_id, version);
```

## 2. 添加 CHECK 约束

```sql
-- version 取值限定
ALTER TABLE cabinet_extra.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_version_check;
ALTER TABLE cabinet_extra.slot_detections
    ADD CONSTRAINT slot_detections_version_check
    CHECK (version IN ('raw', 'corrected', 'decision'));

-- bbox 矩形合法
ALTER TABLE cabinet_extra.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_bbox_check;
ALTER TABLE cabinet_extra.slot_detections
    ADD CONSTRAINT slot_detections_bbox_check
    CHECK (bbox_x1 > bbox_x0 AND bbox_y1 > bbox_y0);

-- confidence 取值范围(允许 NULL)
ALTER TABLE cabinet_extra.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_confidence_check;
ALTER TABLE cabinet_extra.slot_detections
    ADD CONSTRAINT slot_detections_confidence_check
    CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1));

-- decision 取值限定(允许 NULL)
ALTER TABLE cabinet_extra.slot_detections
    DROP CONSTRAINT IF EXISTS slot_detections_decision_check;
ALTER TABLE cabinet_extra.slot_detections
    ADD CONSTRAINT slot_detections_decision_check
    CHECK (decision IS NULL OR decision IN ('approved', 'rejected', 'modified'));
```

## 3. 校验

```sql
\d cabinet_extra.slot_detections
```

预期输出:
- 18 列 + 主键 + 唯一约束 + 4 个 CHECK 约束 + 外键
- `id` 为 `integer`、默认值为 `nextval(...)`
- `job_id VARCHAR(64) NOT NULL` 且 FK 到 `cabinet_extra.jobs.job_id`
- `UNIQUE (job_id, roi_id, slot_index, version)`
- 索引 `idx_slot_detections_job_id`、`idx_slot_detections_job_version`

## 4. 字段类型对照表(对齐库内已有约定)

| 字段 | 类型 | 对齐依据 |
|---|---|---|
| `id` | `INTEGER` + sequence | 同 `component_detections.id` |
| `job_id` | `VARCHAR(64) NOT NULL` | 同 `jobs.job_id VARCHAR(64)` |
| `roi_id` | `VARCHAR(128)` | 同 `job_logs.step_name VARCHAR(128)` |
| `slot_index` | `INTEGER` | 同 `rois.page_index INTEGER` |
| `version` | `VARCHAR(16)` + CHECK | 枚举值最长 `decision` 8 字符,留余量 |
| `bbox_x0/y0/x1/y1` | `INTEGER` | 同 `rois.x0/y0/x1/y1 INTEGER` |
| `confidence` | `DOUBLE PRECISION` | 同 `rois.pdf_* DOUBLE PRECISION` |
| `source_label` | `VARCHAR(64)` | 同 `jobs.status VARCHAR(64)` |
| `slot_crop_path` | `VARCHAR(256)` | 同 `rois.artifact_path VARCHAR(256)` |
| `decision` | `VARCHAR(16)` + CHECK | 枚举值最长 `rejected` 8 字符 |
| `page_index / page_number` | `INTEGER` | 同 `rois.page_index INTEGER` |
| `created_at / updated_at` | `TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP` | 同 `component_detections` |

## 5. 执行后回执

执行完毕后请告知:
- `slot_detections` 表是否创建成功
- 索引与外键是否生效
- 校验输出是否符合预期