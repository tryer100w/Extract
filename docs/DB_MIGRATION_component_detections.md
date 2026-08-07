# 元件明细迁库 — 待用户执行的 DDL

> 本文件由 spec `component-detections-to-postgres` 自动生成。
> **请由具备 `cabinet_extra` 写权限的运维人员执行**。执行完毕后,再启动应用层代码改造。

## 执行顺序

1. 先执行"DROP COLUMN"(三列);
2. 再执行"CREATE TABLE component_detections";
3. 最后执行"建索引与外键";
4. 校验:`\d cabinet_extra.component_detections`。

---

## 1. 删除 jobs 表三个无用路径列

```sql
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS slot_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS component_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS ocr_summary_path;
```

## 2. 新建 component_detections 元件明细表

```sql
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.component_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.component_detections (
    id               INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.component_detections_id_seq'::regclass),
    job_id           VARCHAR(64)   NOT NULL,
    slot_id          VARCHAR(64)  NOT NULL,
    detection_id     VARCHAR(64)  NOT NULL,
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
    style            VARCHAR(16)   NOT NULL DEFAULT '白底黑字',
    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT component_detections_pkey PRIMARY KEY (id),
    CONSTRAINT component_detections_detection_id_key UNIQUE (detection_id),
    CONSTRAINT component_detections_style_check
        CHECK (style IN ('白底红字', '白底橘字', '白底黑字'))
);

-- 外键(若 jobs.job_id 重命名为其他,改用实际列名)
ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT fk_component_detections_job_id
    FOREIGN KEY (job_id)
    REFERENCES cabinet_extra.jobs (job_id)
    ON DELETE CASCADE
    NOT VALID;

-- 索引CREATE INDEX IF NOT EXISTS idx_component_detections_job_id
    ON cabinet_extra.component_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detections_slot_id
    ON cabinet_extra.component_detections(job_id, slot_id);
```

## 3. 校验

```sql
\d cabinet_extra.component_detections
```

预期输出:
- 17 列 + 主键 + 唯一约束 + CHECK 约束 + 外键
- `id` 为 `integer`、默认值为 `nextval(...)`
- `job_id VARCHAR(64) NOT NULL`
- `detection_id VARCHAR(160)` 且 UNIQUE
- `style VARCHAR(16)` 且 CHECK 约束生效
- 索引 `idx_component_detections_job_id`、`idx_component_detections_slot_id`

## 4. 字段类型对照表(对齐库内已有约定)

| 字段 | 类型 | 对齐依据 |
|---|---|---|
| `id` | `INTEGER` + sequence | 同 `component_mappings.id`、`rois.id`(均为 integer + sequence) |
| `job_id` | `VARCHAR(64) NOT NULL` | 同 `jobs.job_id VARCHAR(64)` |
| `slot_id` | `VARCHAR(128)` | 同 `job_logs.step_name VARCHAR(128)` |
| `detection_id` | `VARCHAR(160)` UNIQUE | 比 step_name 长以容纳 slot 索引 |
| `score` | `DOUBLE PRECISION` | 同 `rois.pdf_* DOUBLE PRECISION` |
| `id_text` / `specification` / `line1`～`line4` / `review_reason` | `TEXT` | 同 `job_logs.message TEXT` |
| `top_left_corner` / `top_right_corner` | `VARCHAR(32)` | 同 `rois.label VARCHAR(32)` |
| `style` | `VARCHAR(16)` + CHECK | 中文 4 字符,留余量 |
| `created_at` / `updated_at` | `TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP` | 同 `jobs.created_at` |

## 5. 执行后回执

执行完毕后请告知:
- 是否三列删除成功
- `component_detections` 表是否创建成功
- 索引与外键是否生效
- 校验输出是否符合预期

## 6. (可选) 新增 replay_count 列(MQ 补偿 worker 用)

> 仅当启用 MQ 异步元件检测(`MQ_ENABLED=true`)并部署 `scripts/compensation_worker.py` 时需要执行。

```sql
ALTER TABLE cabinet_extra.component_detection_tasks
    ADD COLUMN IF NOT EXISTS replay_count INTEGER NOT NULL DEFAULT 0;
```

字段含义:
- `replay_count`: 该 task_id 被补偿 worker 重发的次数,达到 3 时改 `failed` 并 `error_message` 追加 `[replay exhausted]`。
- 默认值 0 保证历史数据兼容(存量行无需回填)。

执行后回执:
- `\d cabinet_extra.component_detection_tasks` 输出包含 `replay_count | integer | not null default 0`
- 补偿 worker 启动日志无 `column "replay_count" does not exist`