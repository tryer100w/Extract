# DB 迁移：jobs.style + component_detections.style 枚举扩展

> 适用版本：2026-08-07 起。
>
> 变更内容：
> 1. `cabinet_extra.jobs` 表新增 `style` 列（用户上传时选择的基色）
> 2. `cabinet_extra.component_detections.style` 的 CHECK 约束从 3 个枚举扩展为 4 个枚举
> 3. 旧 jobs 记录 style 兜底为 `'白底黑字'`
>
> 落库 style 枚举统一为：`白底红字` / `白底黑字` / `红底白字` / `黑底白字`（删除 `白底橘字`）。

## 1. 备份建议

```sql
-- 视情况执行,生产环境务必先备份
CREATE TABLE cabinet_extra.jobs_bak_20260807 AS SELECT * FROM cabinet_extra.jobs;
CREATE TABLE cabinet_extra.component_detections_bak_20260807 AS SELECT * FROM cabinet_extra.component_detections;
```

## 2. ALTER jobs 增加 style 列

```sql
ALTER TABLE cabinet_extra.jobs
    ADD COLUMN IF NOT EXISTS style VARCHAR(16) NOT NULL DEFAULT '白底黑字';
```

> `IF NOT EXISTS` 兼容 Postgres 9.6+,若老库已有 style 列(理论上不存在)会跳过。
> NOT NULL DEFAULT 在 ADD COLUMN 时对存量行直接填充默认值,无需单独 UPDATE。

## 3. 给 jobs.style 加 CHECK 约束

```sql
ALTER TABLE cabinet_extra.jobs
    DROP CONSTRAINT IF EXISTS jobs_style_check;
ALTER TABLE cabinet_extra.jobs
    ADD CONSTRAINT jobs_style_check
    CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字'));
```

## 4. 替换 component_detections.style CHECK 约束

```sql
ALTER TABLE cabinet_extra.component_detections
    DROP CONSTRAINT IF EXISTS component_detections_style_check;
ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT component_detections_style_check
    CHECK (style IN ('白底红字', '白底黑字', '红底白字', '黑底白字'));
```

## 5. 老数据兜底（迁移前 style 为 NULL 或 '白底橘字'）

```sql
-- 迁移前老 jobs 没有 style 列,但 ADD COLUMN DEFAULT 已自动填充,本步冗余兜底
UPDATE cabinet_extra.jobs
SET style = '白底黑字'
WHERE style IS NULL OR style NOT IN ('白底红字', '白底黑字', '红底白字', '黑底白字');

-- component_detections 老数据里有 '白底橘字'(旧 LLM 输出),统一收敛到 '白底黑字'
UPDATE cabinet_extra.component_detections
SET style = '白底黑字'
WHERE style = '白底橘字';
```

> ⚠️ 已在 2026-08-07 通过仓库根目录临时脚本 `DB_style.md` 实际执行了 §2 §3 §4 三段。
> §5 老数据兜底**未在临时脚本中执行**,生产环境若 `component_detections` 仍含历史 `白底橘字`,
> 新 CHECK 约束生效后写入会失败 — 务必补跑 §5。

## 6. 验证

```sql
-- jobs
SELECT style, COUNT(*) FROM cabinet_extra.jobs GROUP BY style;

-- component_detections
SELECT style, COUNT(*) FROM cabinet_extra.component_detections GROUP BY style;
-- 预期: 白底红字 / 白底黑字 / 红底白字 / 黑底白字 四个枚举,无 '白底橘字'
```

## 7. 回滚

```sql
ALTER TABLE cabinet_extra.jobs DROP CONSTRAINT IF EXISTS jobs_style_check;
ALTER TABLE cabinet_extra.jobs DROP COLUMN IF EXISTS style;
ALTER TABLE cabinet_extra.component_detections DROP CONSTRAINT IF EXISTS component_detections_style_check;
ALTER TABLE cabinet_extra.component_detections
    ADD CONSTRAINT component_detections_style_check
    CHECK (style IN ('白底红字', '白底橘字', '白底黑字'));
```