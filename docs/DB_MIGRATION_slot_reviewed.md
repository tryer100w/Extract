# 元件审核状态字段 — 待用户执行的 DDL

> 本次迁移为元件审核新增"逐仓位确认审核"能力而引入 `slot_detections.reviewed`
> 字段。`reviewed=true` 表示该仓位下的所有元件都已被用户点过"确认元件审核"。
> 状态机：
> - 所有 `slot_detections.version='corrected'` 行的 reviewed 均为 true → `jobs.status='review_confirmed'`
> - 存在任一 reviewed=false 的仓位 → `jobs.status='waiting_component_review'`
> - 用户点过"确认并导出"且全部仓位 reviewed → `jobs.status='completed'`
>
> 注意：**不新增 `jobs.component_reviewed`** —— 元件审核是否已确认完全由
> `jobs.status` 表达(`waiting_component_review` vs `review_confirmed` vs `completed`),
> 单独 boolean 字段与 status 重复,删除以避免维护两份"事实"。

## 执行顺序

1. `ALTER TABLE cabinet_extra.slot_detections ADD COLUMN IF NOT EXISTS reviewed BOOLEAN NOT NULL DEFAULT FALSE;`
2. `ALTER TABLE cabinet_extra.jobs ADD CONSTRAINT jobs_status_check CHECK (status IN (...));`（如已存在则跳过）
3. 校验：`\d cabinet_extra.slot_detections`、`\d cabinet_extra.jobs`。

---

## 1. slot_detections 新增 reviewed 列

```sql
ALTER TABLE cabinet_extra.slot_detections
    ADD COLUMN IF NOT EXISTS reviewed BOOLEAN NOT NULL DEFAULT FALSE;
```

字段含义：

| 字段       | 类型      | 默认值 | 含义                                                                       |
|------------|-----------|--------|----------------------------------------------------------------------------|
| `reviewed` | `BOOLEAN` | `FALSE` | 用户是否在该仓位上点过"确认元件审核"。`true` 表示该仓位的元件审核已确认完成。 |

历史数据：`DEFAULT FALSE` 保证存量行无需回填,存量默认为未审核。

## 2. (不新增 jobs.component_reviewed)

`jobs.component_reviewed` 字段**不新增** —— 元件审核是否已确认完全靠
`jobs.status` 区分:

| `jobs.status`               | 含义                                   |
|----------------------------|----------------------------------------|
| `waiting_component_review` | 元件审核未确认(默认)                    |
| `review_confirmed`         | 元件审核已确认,等待导出(中间态)         |
| `completed`                | 全部完成(用户点过"确认并导出")          |

如果之前在某些环境已经手动添加过 `component_reviewed` 列,可保留(不影响逻辑),后续如
确认无用可执行：

```sql
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS component_reviewed;
```

## 3. 校验

```sql
\d cabinet_extra.slot_detections
\d cabinet_extra.jobs
```

预期：

- `slot_detections.reviewed | boolean | not null default false`
- `jobs` 表存在 `jobs_status_check` CHECK 约束,允许列表包含 `review_confirmed`

## 4. (新建库用) DB_SCHEMA 同步

`backend/app/models/database.py` 的 `DB_SCHEMA` 已同步加上 `status` CHECK 与
`review_confirmed`,在空库执行 `init_db()` 即可得到带 CHECK 的 jobs 表。

## 5. (新增) jobs_status_check CHECK 约束

为防止 status 出现非白名单字符串(例如拼写错误漏进 `review_conformed`),
`jobs.status` 加 CHECK 约束,枚举与 `JOB_STATUS_OPTIONS` + `'review_confirmed'` 对齐:

```sql
-- 若 jobs_status_check 已存在(例如用 ORM 自动建表的库),跳过本段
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
```

字段含义:

| 字段    | 类型        | 含义                                   |
|---------|-------------|----------------------------------------|
| `status` | `TEXT` + CHECK | 任务状态枚举白名单,新值需先更新 ORM 与 DB_SCHEMA |

## 6. 执行后回执

- 是否 `reviewed` 列添加成功
- 校验输出是否包含新增列