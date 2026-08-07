# 数据库字段类型优化方案

## 当前数据库字段类型问题分析

### jobs 表

| 字段名 | 当前类型 | 问题 | 建议类型 |
|--------|---------|------|---------|
| job_id | TEXT | 无长度限制，不利于索引和存储 | VARCHAR(64) |
| employee_id | TEXT | 无长度限制 | VARCHAR(128) |
| source_pdf_name | TEXT | 文件名有固定长度范围 | VARCHAR(256) |
| source_pdf_path | TEXT | 文件路径可能很长，但应限制最大长度 | VARCHAR(1024) |
| created_at | TEXT | 存储时间戳应该使用TIMESTAMP类型，便于时间查询和比较 | TIMESTAMP WITH TIME ZONE |
| updated_at | TEXT | 同上 | TIMESTAMP WITH TIME ZONE |
| status | TEXT | 状态值有限，使用TEXT浪费空间 | VARCHAR(64) |
| pipeline_mode | TEXT | 模式值有限 | VARCHAR(32) |
| project_number | TEXT | 项目编号有固定格式 | VARCHAR(128) |
| cabinet_name | TEXT | 柜名有固定长度 | VARCHAR(128) |
| manifest_path | TEXT | 文件路径 | VARCHAR(1024) |
| slot_summary_path | TEXT | 文件路径 | VARCHAR(1024) |
| component_summary_path | TEXT | 文件路径 | VARCHAR(1024) |
| ocr_summary_path | TEXT | 文件路径 | VARCHAR(1024) |
| excel_path | TEXT | 文件路径 | VARCHAR(1024) |
| error_message | TEXT | 错误信息可能较长，保留TEXT | TEXT |
| preview_dpi | INTEGER | DPI值应大于0 | INTEGER (加CHECK约束) |
| export_dpi | INTEGER | DPI值应大于0 | INTEGER (加CHECK约束) |
| page_count | INTEGER | 页数应大于0 | INTEGER (加CHECK约束) |

### rois 表

| 字段名 | 当前类型 | 问题 | 建议类型 |
|--------|---------|------|---------|
| id | INTEGER | 主键，使用SERIAL自动递增 | SERIAL |
| job_id | TEXT | 外键字段，应与jobs表一致 | VARCHAR(64) |
| label | TEXT | 标签长度有限 | VARCHAR(128) |
| pdf_x0, pdf_y0, pdf_x1, pdf_y1 | REAL | REAL精度不够（约7位有效数字），坐标计算需要更高精度 | DOUBLE PRECISION |
| artifact_path | TEXT | 文件路径 | VARCHAR(256) |
| created_at | TEXT | 时间字段应使用TIMESTAMP | TIMESTAMP WITH TIME ZONE |
| updated_at | TEXT | 时间字段应使用TIMESTAMP | TIMESTAMP WITH TIME ZONE |
| x0, y0, x1, y1 | INTEGER | 坐标值应满足x1 > x0, y1 > y0 | INTEGER (加CHECK约束) |
| preview_w, preview_h | INTEGER | 尺寸应大于0 | INTEGER (加CHECK约束) |

### 索引缺失问题

| 表名 | 缺失索引 | 原因 |
|------|---------|------|
| jobs | employee_id | 按员工查询任务列表 |
| jobs | status | 按状态筛选任务 |
| jobs | created_at | 按时间排序 |
| rois | job_id | 查询任务的ROI列表 |
| rois | page_index | 查询页面的ROI列表 |
| rois | (job_id, page_index) | 联合查询优化 |

### 约束缺失问题

| 表名 | 缺失约束 | 原因 |
|------|---------|------|
| jobs | CHECK(preview_dpi > 0) | 确保DPI值有效 |
| jobs | CHECK(export_dpi > 0) | 确保DPI值有效 |
| jobs | CHECK(page_count > 0) | 确保页数有效 |
| rois | CHECK(x1 > x0) | 确保矩形坐标有效 |
| rois | CHECK(y1 > y0) | 确保矩形坐标有效 |
| rois | CHECK(preview_w > 0) | 确保预览尺寸有效 |
| rois | CHECK(preview_h > 0) | 确保预览尺寸有效 |
| rois | FOREIGN KEY(job_id) REFERENCES jobs(job_id) | 确保数据完整性 |

## 修改SQL语句

### 方案一：创建新表结构（推荐方案）

由于PostgreSQL的ALTER TABLE修改列类型可能涉及数据转换，推荐创建新表并迁移数据：

```sql
-- 创建新的jobs表
CREATE TABLE IF NOT EXISTS cabinet_extra.jobs_new (
    job_id VARCHAR(64) PRIMARY KEY,
    employee_id VARCHAR(32) NOT NULL,
    source_pdf_name VARCHAR(64) NOT NULL,
    source_pdf_path VARCHAR(256) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(32) NOT NULL,
    page_count INTEGER NOT NULL CHECK(page_count > 0),
    pipeline_mode VARCHAR(32) NOT NULL,
    manifest_path VARCHAR(256),
    slot_summary_path VARCHAR(256),
    component_summary_path VARCHAR(256),
    ocr_summary_path VARCHAR(256),
    excel_path VARCHAR(256),
    error_message VARCHAR(64),
    preview_dpi INTEGER NOT NULL CHECK(preview_dpi > 0),
    export_dpi INTEGER NOT NULL CHECK(export_dpi > 0),
    project_number VARCHAR(32),
    cabinet_name VARCHAR(32)
);

-- 创建新的rois表
CREATE TABLE IF NOT EXISTS cabinet_extra.rois_new (
    id SERIAL PRIMARY KEY,
    job_id VARCHAR(64) NOT NULL,
    page_index INTEGER NOT NULL,
    roi_index INTEGER NOT NULL,
    label VARCHAR(32) NOT NULL,
    x0 INTEGER NOT NULL,
    y0 INTEGER NOT NULL,
    x1 INTEGER NOT NULL,
    y1 INTEGER NOT NULL,
    preview_w INTEGER NOT NULL CHECK(preview_w > 0),
    preview_h INTEGER NOT NULL CHECK(preview_h > 0),
    pdf_x0 DOUBLE PRECISION NOT NULL,
    pdf_y0 DOUBLE PRECISION NOT NULL,
    pdf_x1 DOUBLE PRECISION NOT NULL,
    pdf_y1 DOUBLE PRECISION NOT NULL,
    artifact_path VARCHAR(256),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(job_id, page_index, roi_index),
    CHECK(x1 > x0),
    CHECK(y1 > y0)
);

-- 迁移jobs表数据
INSERT INTO cabinet_extra.jobs_new (
    job_id, employee_id, source_pdf_name, source_pdf_path,
    created_at, updated_at, status, page_count, pipeline_mode,
    manifest_path, slot_summary_path, component_summary_path,
    ocr_summary_path, excel_path, error_message,
    preview_dpi, export_dpi, project_number, cabinet_name
)
SELECT
    job_id, employee_id, source_pdf_name, source_pdf_path,
    TO_TIMESTAMP(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS created_at,
    TO_TIMESTAMP(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS updated_at,
    status, page_count, pipeline_mode,
    manifest_path, slot_summary_path, component_summary_path,
    ocr_summary_path, excel_path, error_message,
    preview_dpi, export_dpi, project_number, cabinet_name
FROM cabinet_extra.jobs;

-- 迁移rois表数据
INSERT INTO cabinet_extra.rois_new (
    id, job_id, page_index, roi_index, label,
    x0, y0, x1, y1,
    preview_w, preview_h,
    pdf_x0, pdf_y0, pdf_x1, pdf_y1,
    artifact_path, created_at, updated_at
)
SELECT
    id, job_id, page_index, roi_index, label,
    x0, y0, x1, y1,
    preview_w, preview_h,
    pdf_x0::DOUBLE PRECISION, pdf_y0::DOUBLE PRECISION,
    pdf_x1::DOUBLE PRECISION, pdf_y1::DOUBLE PRECISION,
    artifact_path,
    TO_TIMESTAMP(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS created_at,
    TO_TIMESTAMP(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US') AS updated_at
FROM cabinet_extra.rois;

-- 删除旧表
DROP TABLE cabinet_extra.rois;
DROP TABLE cabinet_extra.jobs;

-- 重命名新表
ALTER TABLE cabinet_extra.jobs_new RENAME TO jobs;
ALTER TABLE cabinet_extra.rois_new RENAME TO rois;

-- 添加外键约束
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT fk_rois_jobs
    FOREIGN KEY (job_id) REFERENCES cabinet_extra.jobs(job_id) ON DELETE CASCADE;

-- 添加索引
CREATE INDEX idx_jobs_employee_id ON cabinet_extra.jobs(employee_id);
CREATE INDEX idx_jobs_status ON cabinet_extra.jobs(status);
CREATE INDEX idx_jobs_created_at ON cabinet_extra.jobs(created_at);
CREATE INDEX idx_rois_job_id ON cabinet_extra.rois(job_id);
CREATE INDEX idx_rois_page_index ON cabinet_extra.rois(page_index);
CREATE INDEX idx_rois_job_page ON cabinet_extra.rois(job_id, page_index);
```

### 方案二：直接修改现有表（备选方案）

如果无法停机迁移，可以直接修改现有表结构：

```sql
-- 修改jobs表字段类型
ALTER TABLE cabinet_extra.jobs ALTER COLUMN job_id TYPE VARCHAR(64);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN employee_id TYPE VARCHAR(128);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN source_pdf_name TYPE VARCHAR(256);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN source_pdf_path TYPE VARCHAR(1024);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN status TYPE VARCHAR(64);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN pipeline_mode TYPE VARCHAR(32);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN project_number TYPE VARCHAR(128);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN cabinet_name TYPE VARCHAR(128);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN manifest_path TYPE VARCHAR(1024);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN slot_summary_path TYPE VARCHAR(1024);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN component_summary_path TYPE VARCHAR(1024);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN ocr_summary_path TYPE VARCHAR(1024);
ALTER TABLE cabinet_extra.jobs ALTER COLUMN excel_path TYPE VARCHAR(1024);

-- 修改时间字段类型（需要先转换数据）
ALTER TABLE cabinet_extra.jobs ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE
    USING TO_TIMESTAMP(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.US');
ALTER TABLE cabinet_extra.jobs ALTER COLUMN updated_at TYPE TIMESTAMP WITH TIME ZONE
    USING TO_TIMESTAMP(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US');

-- 添加CHECK约束
ALTER TABLE cabinet_extra.jobs ADD CONSTRAINT chk_jobs_page_count CHECK(page_count > 0);
ALTER TABLE cabinet_extra.jobs ADD CONSTRAINT chk_jobs_preview_dpi CHECK(preview_dpi > 0);
ALTER TABLE cabinet_extra.jobs ADD CONSTRAINT chk_jobs_export_dpi CHECK(export_dpi > 0);

-- 修改rois表字段类型
ALTER TABLE cabinet_extra.rois ALTER COLUMN job_id TYPE VARCHAR(64);
ALTER TABLE cabinet_extra.rois ALTER COLUMN label TYPE VARCHAR(128);
ALTER TABLE cabinet_extra.rois ALTER COLUMN artifact_path TYPE VARCHAR(256);
ALTER TABLE cabinet_extra.rois ALTER COLUMN pdf_x0 TYPE DOUBLE PRECISION;
ALTER TABLE cabinet_extra.rois ALTER COLUMN pdf_y0 TYPE DOUBLE PRECISION;
ALTER TABLE cabinet_extra.rois ALTER COLUMN pdf_x1 TYPE DOUBLE PRECISION;
ALTER TABLE cabinet_extra.rois ALTER COLUMN pdf_y1 TYPE DOUBLE PRECISION;

-- 修改时间字段类型
ALTER TABLE cabinet_extra.rois ALTER COLUMN created_at TYPE TIMESTAMP WITH TIME ZONE
    USING TO_TIMESTAMP(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.US');
ALTER TABLE cabinet_extra.rois ALTER COLUMN updated_at TYPE TIMESTAMP WITH TIME ZONE
    USING TO_TIMESTAMP(updated_at, 'YYYY-MM-DD"T"HH24:MI:SS.US');

-- 添加CHECK约束
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT chk_rois_x1_gt_x0 CHECK(x1 > x0);
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT chk_rois_y1_gt_y0 CHECK(y1 > y0);
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT chk_rois_preview_w CHECK(preview_w > 0);
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT chk_rois_preview_h CHECK(preview_h > 0);

-- 添加外键约束
ALTER TABLE cabinet_extra.rois ADD CONSTRAINT fk_rois_jobs
    FOREIGN KEY (job_id) REFERENCES cabinet_extra.jobs(job_id) ON DELETE CASCADE;

-- 添加索引
CREATE INDEX idx_jobs_employee_id ON cabinet_extra.jobs(employee_id);
CREATE INDEX idx_jobs_status ON cabinet_extra.jobs(status);
CREATE INDEX idx_jobs_created_at ON cabinet_extra.jobs(created_at);
CREATE INDEX idx_rois_job_id ON cabinet_extra.rois(job_id);
CREATE INDEX idx_rois_page_index ON cabinet_extra.rois(page_index);
CREATE INDEX idx_rois_job_page ON cabinet_extra.rois(job_id, page_index);
```

## 数据迁移注意事项

1. **备份数据**：执行任何修改前，请确保备份数据库
2. **停机维护**：推荐方案需要停机维护，因为涉及表重命名
3. **时间格式兼容性**：TO_TIMESTAMP函数需要根据实际存储的时间格式调整
4. **索引重建**：修改表结构后需要重建索引以优化查询性能
5. **应用代码更新**：数据库修改后，应用代码需要适配新的数据类型
6. **CHECK约束验证**：添加CHECK约束前，确保现有数据满足约束条件

## 迁移验证

执行迁移后，运行以下查询验证数据完整性：

```sql
-- 验证jobs表数据行数
SELECT COUNT(*) FROM cabinet_extra.jobs;

-- 验证rois表数据行数
SELECT COUNT(*) FROM cabinet_extra.rois;

-- 验证时间字段格式
SELECT job_id, created_at, updated_at FROM cabinet_extra.jobs LIMIT 5;

-- 验证ROI坐标精度
SELECT id, job_id, pdf_x0, pdf_y0, pdf_x1, pdf_y1 FROM cabinet_extra.rois LIMIT 5;

-- 验证外键约束
SELECT COUNT(*) FROM cabinet_extra.rois r
    LEFT JOIN cabinet_extra.jobs j ON r.job_id = j.job_id
    WHERE j.job_id IS NULL;

-- 查看表结构
\d+ cabinet_extra.jobs;
\d+ cabinet_extra.rois;
```

## SQLAlchemy ORM 模型更新

迁移完成后，ORM模型应更新为：

```python
from sqlalchemy import Column, Integer, String, DateTime, Double, CheckConstraint, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.sql import func

Base = declarative_base()

class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("page_count > 0", name="chk_jobs_page_count"),
        CheckConstraint("preview_dpi > 0", name="chk_jobs_preview_dpi"),
        CheckConstraint("export_dpi > 0", name="chk_jobs_export_dpi"),
        {"schema": "cabinet_extra"},
    )
    
    job_id = Column(String(64), primary_key=True, index=True)
    employee_id = Column(String(128), nullable=False, index=True)
    source_pdf_name = Column(String(256), nullable=False)
    source_pdf_path = Column(String(1024), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    status = Column(String(64), nullable=False, index=True)
    page_count = Column(Integer, nullable=False)
    pipeline_mode = Column(String(32), nullable=False)
    manifest_path = Column(String(1024))
    slot_summary_path = Column(String(1024))
    component_summary_path = Column(String(1024))
    ocr_summary_path = Column(String(1024))
    excel_path = Column(String(1024))
    error_message = Column(String(5000))
    preview_dpi = Column(Integer, nullable=False)
    export_dpi = Column(Integer, nullable=False)
    project_number = Column(String(128))
    cabinet_name = Column(String(128))

class Roi(Base):
    __tablename__ = "rois"
    __table_args__ = (
        CheckConstraint("x1 > x0", name="chk_rois_x1_gt_x0"),
        CheckConstraint("y1 > y0", name="chk_rois_y1_gt_y0"),
        CheckConstraint("preview_w > 0", name="chk_rois_preview_w"),
        CheckConstraint("preview_h > 0", name="chk_rois_preview_h"),
        {"schema": "cabinet_extra"},
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), ForeignKey("cabinet_extra.jobs.job_id", ondelete="CASCADE"), nullable=False, index=True)
    page_index = Column(Integer, nullable=False, index=True)
    roi_index = Column(Integer, nullable=False)
    label = Column(String(128), nullable=False)
    x0 = Column(Integer, nullable=False)
    y0 = Column(Integer, nullable=False)
    x1 = Column(Integer, nullable=False)
    y1 = Column(Integer, nullable=False)
    preview_w = Column(Integer, nullable=False)
    preview_h = Column(Integer, nullable=False)
    pdf_x0 = Column(Double, nullable=False)
    pdf_y0 = Column(Double, nullable=False)
    pdf_x1 = Column(Double, nullable=False)
    pdf_y1 = Column(Double, nullable=False)
    artifact_path = Column(String(256))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
```

## 变更记录：风格字段独立持久化 + 旧路径字段待删除

### 1. 业务变更说明（2026-08-06）

-- ============================================================
-- 任务一:删除 jobs 表三个无用路径字段
-- ============================================================
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS slot_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS component_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS ocr_summary_path;

-- ============================================================
-- 任务二:新建 component_detections 元件明细表(style字段)
--  字段类型严格按 cabinet_extra.* 现有约定:
--     - varchar(64)  job_id(同 jobs.job_id)
--     - integer id 主键(同 component_mappings/rois)
--     - varchar(128) slot_id(同 job_logs.step_name)
--     - varchar(160) detection_id(类似 step_name 但稍长以容纳 slot索引)
--     - double precision score(同 rois.pdf_*)
--     - text          长文本字段
--     - varchar(32)   top_left_corner / top_right_corner(同 rois.label)
--     - varchar(16)   style(枚举值最长"白底橘字"为 4 字符,留余量)
--     - timestamp with time zone + DEFAULT CURRENT_TIMESTAMP(同 jobs/rois)
-- ============================================================
CREATE TABLE IF NOT EXISTS cabinet_extra.component_detections (
    id               INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.component_detections_id_seq'::regclass),
    job_id           VARCHAR(64)   NOT NULL,
    slot_id          VARCHAR(128)  NOT NULL,
    detection_id     VARCHAR(160)  NOT NULL,
    score DOUBLE PRECISION,
    id_text          TEXT,
    specification TEXT,
    line1            TEXT,
    line2            TEXT,
    line3            TEXT,
    line4            TEXT,
    top_left_corner  VARCHAR(32),
    top_right_corner VARCHAR(32),
    review_reason    TEXT,
    style VARCHAR(16)   NOT NULL DEFAULT '白底黑字',
    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT component_detections_pkey PRIMARY KEY (id),
    CONSTRAINT component_detections_detection_id_key UNIQUE (detection_id)
);

-- 自增序列(若上面 nextval 失败,可手动建)
CREATE SEQUENCE IF NOT EXISTS cabinet_extra.component_detections_id_seq;

-- 外键(同 jobs.job_id,模式为 cabinet_extra)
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

-- style 取值约束ALTER TABLE cabinet_extra.component_detections
    DROP CONSTRAINT IF EXISTS component_detections_style_check;
ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT component_detections_style_check
    CHECK (style IN ('白底红字', '白底橘字', '白底黑字'));

---

## 变更记录:元件明细迁库(方案 A · 2026-08-06)

### 背景

- `cabinet_extra` schema 原本只有 4 张表(`component_mappings` / `job_logs` / `jobs` / `rois`),无任何表存元件明细。
- 全部元件明细以 JSON 文件落盘于 `<job_dir>/component_yolo/component_summary.json`(LLM 原始)与 `<job_dir>/component_yolo/corrected_component_summary.json`(用户审核后)。
- 无法 SQL 聚合/跨任务查询/`style` 字段无 CHECK 约束。

### 已完成事项

#### 1. 删除三列(代码层全部清理,DDL 待用户执行)

- `slot_summary_path` / `component_summary_path` / `ocr_summary_path` 三个 jobs 字段均已从 ORM、database.py、pipeline_service.py、roi_service.py、component_review.py 中清除引用。
- 实际产物路径由 `ctx.artifact_dir(job_row, '<sub>') / <summary_filename>` 推导,不再依赖 DB 字段。
- `corrected_component_summary.json` 路径统一约定为 `<job_dir>/component_yolo/corrected_component_summary.json`。

#### 2. 新建 component_detections 表(代码已完成,DDL 待用户执行)

- ORM 新增 `backend/app/models/orm.py::ComponentDetection`,字段顺序/类型/约束与 SQL 一致。
- DB_SCHEMA(`backend/app/models/database.py`)同步。
- 新增 `backend/app/repositories/component_detection_repository.py`,提供:
  - `bulk_upsert(session, detections)` —— 用 `INSERT ... ON CONFLICT (detection_id) DO UPDATE` 保证幂等
  - `list_by_job(session, job_id)` —— 按 `(slot_id, id)` 排序读出
  - `delete_by_job(session, job_id)` —— 删除某 job 全部元件
- 风格字段 `style` 在 repository 中归一化(`白底红字`/`白底橘字`/`白底黑字`),非法值兜底为 `白底黑字`。

#### 3. 应用层改造

- `save_component_review()`(component_review.py)在写 `corrected_component_summary.json` 的同时,把每个 `detection` 平铺为 `(job_id, slot_id, detection_id, score, ...)` 元组并 `bulk_upsert`,DB 写入失败仅记录告警不影响 JSON/Excel 落盘。
- 新增 `read_component_detections()`(component_match.py):从 DB 读出并组装为 `roi_results[].slot_results[].detections[]` 等价结构。
- `read_component_summary()` 改为三段式优先级:`component_detections` DB → `component_summary.json` → `corrected_component_summary.json`,DB 无记录时自动 fallback JSON。

#### 4. 历史数据回填

- 新增 `scripts/backfill_component_detections.py`:
  - `--dry-run`:扫描 `STORAGE_ROOT_DIR` 统计各任务 detection 数,不写入。
  - `--apply`:把 JSON 平铺批量 `bulk_upsert` 到 `component_detections`,500 行/批。
  - 幂等:`ON CONFLICT (detection_id) DO UPDATE`,重复执行无副作用。
  - 自动跳过 schema 不识别的 JSON 文件,失败清单打印前 20 条。

#### 5. 文档同步

- `README.md` 数据表结构章节追加 `component_detections` 表结构与索引;Repository 表格追加 `component_detection_repository.py`;三列路径字段标"已删除"。
- 完整的可执行 DDL 在 `docs/DB_MIGRATION_component_detections.md`(由用户执行)。

### 待执行(需要具备 cabinet_extra DDL 权限)

```sql
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS slot_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS component_summary_path;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS ocr_summary_path;

CREATE SEQUENCE IF NOT EXISTS cabinet_extra.component_detections_id_seq;

CREATE TABLE IF NOT EXISTS cabinet_extra.component_detections (
    id               INTEGER       NOT NULL DEFAULT nextval('cabinet_extra.component_detections_id_seq'::regclass) PRIMARY KEY,
    job_id           VARCHAR(64)   NOT NULL,
    slot_id          VARCHAR(128)  NOT NULL,
    detection_id     VARCHAR(160)  NOT NULL,
    score DOUBLE PRECISION,
    id_text          TEXT,
    specification TEXT,
    line1            TEXT,
    line2            TEXT,
    line3            TEXT,
    line4            TEXT,
    top_left_corner  VARCHAR(32),
    top_right_corner VARCHAR(32),
    review_reason    TEXT,
    style VARCHAR(16)   NOT NULL DEFAULT '白底黑字'
                    CHECK (style IN ('白底红字', '白底橘字', '白底黑字')),
    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT fk_component_detections_job_id
    FOREIGN KEY (job_id) REFERENCES cabinet_extra.jobs (job_id) ON DELETE CASCADE NOT VALID;

ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT component_detections_detection_id_key UNIQUE (detection_id);

CREATE INDEX IF NOT EXISTS idx_component_detections_job_id
    ON cabinet_extra.component_detections(job_id);
CREATE INDEX IF NOT EXISTS idx_component_detections_slot_id
    ON cabinet_extra.component_detections(job_id, slot_id);
```

### 验证 checklist

- [ ] 用户执行完上述 DDL
- [ ] 运行 `python scripts/backfill_component_detections.py --dry-run` 统计应回填的 detection 数
- [ ] 运行 `python scripts/backfill_component_detections.py --apply` 把历史 corrected_component_summary.json 全部入库
- [ ] 在 psql 执行 `SELECT COUNT(*) FROM cabinet_extra.component_detections;` 核对入库条数
- [ ] 测试用例:前端 `GET /api/jobs/{id}/component-review` 返回数据与回填后 DB 一致
- [ ] 测试非法值:在 psql 执行 `INSERT INTO cabinet_extra.component_detections(...) VALUES (..., '黑底红字', ...);` 应被 CHECK 拒绝
- [ ] 测试 ON DELETE CASCADE:`DELETE FROM cabinet_extra.jobs WHERE job_id='xxx';` 后对应 `component_detections` 行自动删除

---

## 变更记录:仓位明细迁库(slot_detections · 2026-08-06)

### 背景

- 当前仓位检测结果以 JSON 文件落盘在 `<job_dir>/slot_yolo/slot_summary.json`(YOLO 原始)、`<job_dir>/slot_yolo/corrected_slot_summary.json`(用户审核后)、`<job_dir>/slot_yolo/slot_review.json`(决策汇总)。
- 无法 SQL 聚合/跨任务查询/`bbox` 与 `confidence` 无 CHECK 约束。
- 用户决策也以孤立 JSON 落盘,无法按时间窗统计。

### 已完成事项

#### 1. 新建 slot_detections 表(代码已完成,DDL 待用户执行)

- ORM 新增 `backend/app/models/orm.py::SlotDetection`,字段顺序/类型/约束与 SQL 一致。
- DB_SCHEMA(`backend/app/models/database.py`)同步。
- 新增 `backend/app/repositories/slot_detection_repository.py`,提供:
  - `bulk_upsert(session, slots)` —— 用 `INSERT ... ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE` 保证幂等
  - `list_by_job(session, job_id, version=None)` —— 按 `(roi_id, slot_index, version)` 排序读出,可按版本过滤
  - `delete_by_job(session, job_id)` —— 删除某 job 全部仓位
- version 枚举: `raw`(YOLO 原始) / `corrected`(用户审核后) / `decision`(决策汇总)
- decision 字段允许 NULL,仅 `version='decision'` 行非空
- bbox/confidence 在 repository 中归一化,非法值丢弃/置 NULL

#### 2. 应用层改造

- `save_slot_review()`(roi_service.py)在写 `corrected_slot_summary.json` + `slot_review.json` 的同时,把每个 slot 写一行(version=`corrected`)+ 决策汇总行(version=`decision`,`roi_id='__decision__'`,`slot_index=0`)。
- 新增 `_sync_slot_summary_to_db()`(pipeline_service.py):YOLO 跑完后写 `slot_summary.json` 的同时把每 slot 入库(version=`raw`)。
- 新增 `read_slot_detections()`(component_match.py):从 DB 读出并组装为 `roi_results[].records[]` 等价结构。
- `read_slot_summary()` 改为四段优先级:`slot_detections.corrected` → `slot_detections.raw` → `corrected_slot_summary.json` → `slot_summary.json`。
- `get_slot_review_payload()` 改为四段优先级同 `read_slot_summary`,额外把决策汇总到顶层 `decision` 字段。

#### 3. 历史数据回填

- 新增 `scripts/backfill_slot_detections.py`:
  - `--dry-run`:扫描 STORAGE_ROOT_DIR 统计每任务行数,不写入。
  - `--apply`:三份 JSON 平铺批量 `bulk_upsert`,500 行/批。
  - 幂等:`ON CONFLICT (job_id, roi_id, slot_index, version) DO UPDATE`,重复执行无副作用。

#### 4. 文档同步

- `README.md` 数据表结构章节追加 `slot_detections` 表结构与索引;Repository 表格追加 `slot_detection_repository.py`。
- 完整的可执行 DDL 在 `docs/DB_MIGRATION_slot_detections.md`(由用户执行)。

### 待执行(需要具备 cabinet_extra DDL 权限)

见 `docs/DB_MIGRATION_slot_detections.md`,包含:
- `CREATE TABLE cabinet_extra.slot_detections (...)` 含 `UNIQUE (job_id, roi_id, slot_index, version)`
- 4 个 CHECK 约束(version / bbox / confidence / decision)
- FK 到 `jobs(job_id)` ON DELETE CASCADE
- 两个索引(`job_id`、`(job_id, version)`)

### 验证 checklist

- [ ] 用户执行完 DDL
- [ ] 运行 `python scripts/backfill_slot_detections.py --dry-run` 统计每任务应回填行数
- [ ] 运行 `python scripts/backfill_slot_detections.py --apply` 把历史 JSON 全部入库
- [ ] 在 psql 执行 `SELECT version, COUNT(*) FROM cabinet_extra.slot_detections GROUP BY version;` 核对入库分布
- [ ] 测试非法值:`INSERT INTO cabinet_extra.slot_detections(..., version='draft', ...)` 应被 CHECK 拒绝
- [ ] 测试 bbox 非法:`INSERT INTO cabinet_extra.slot_detections(..., bbox_x0=100, bbox_x1=50, ...)` 应被 CHECK 拒绝
- [ ] 测试 confidence 非法:`INSERT INTO cabinet_extra.slot_detections(..., confidence=1.5, ...)` 应被 CHECK 拒绝
- [ ] 测试 ON DELETE CASCADE:`DELETE FROM cabinet_extra.jobs WHERE job_id='xxx';` 后对应 `slot_detections` 行自动删除
- [ ] 前端 `GET /api/jobs/{id}/slot-review` 调用后端读取 `slot_detections` 表返回,与原 JSON 数据一致