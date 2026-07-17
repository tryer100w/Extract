# 修复 storage_root 路径错误和流程卡死问题

## Context

用户报告前端元件审核界面卡死，经调查发现两个核心问题：

### 问题 1：存储根目录配置不一致
- `config/config.yaml` 中 `storage.root_dir` 已被用户修改为 `C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3`（项目根目录）
- `main.py` 的 `init_app_context()` **确实会**读取这个配置（已添加 `config_storage_root` 读取逻辑）
- 但**实际文件**存储在两个位置：
  - `C:\...\ui-extract-roi-3\backend\data\runtime_data\44\2026-07-08\job_20260708_092938_37cb5c11\...`（旧后端运行时写入）
  - `C:\...\ui-extract-roi-3\data\runtime_data\44\2026-07-06\job_20260706_121038_5cb9a438\...`（之前 fix_wrong_paths.py 迁移的位置）
- 数据库 `jobs` 表的路径字段是**相对路径**（如 `data\runtime_data\44\...\slot_yolo\slot_summary.json`），不是绝对路径
- `get_slot_review_payload` 中 `ctx.storage_root / job_row["slot_summary_path"]` 拼接会得到 `项目根/data/runtime_data/44/...`，**但实际文件在 `项目根/backend/data/runtime_data/44/...`**

### 问题 2：续跑流程状态守卫错误
- `process_job_pipeline`（pipeline_service.py:41-60）第 47 行在 `get_job` 之前就 `update_job(status="processing_export")`
- 但 `run_real_pipeline`（pipeline_service.py:327-411）需要在 status=`waiting_slot_review` 时才能走恢复分支
- 结果：前端在 `waiting_slot_review` 状态下点"确认并继续"调用 `process` API 后，后端会把 status 改成 `processing_export` 并**重新跑 YOLO**，而不是续跑 component → ocr → excel

### 问题 3：路径读取函数不安全
- `get_slot_review_payload`（roi_service.py:132-133）和 `get_component_review`（jobs.py:258, 274, 283, 292）使用 `ctx.storage_root / job_row[xxx]`，但**没有检查路径是相对还是绝对**
- 旧数据用绝对路径，新数据用相对路径，两种混用导致读取失败

## 实施方案

### 步骤 1：确定唯一的存储根目录

`storage.root_dir` 已经设置为项目根目录 `C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3`。

**但实际文件存在两处**：
- `backend/data/runtime_data/...`（旧数据）
- `data/runtime_data/...`（之前 fix_wrong_paths 脚本迁移的位置，但 fix_wrong_paths 当时把 `backend/data/runtime_data` 的文件移动到了 `data/runtime_data`，并且只更新了 `source_pdf_path` 一个字段）

**统一策略**：将所有数据都迁移到 `data/runtime_data/...`（项目根），因为：
1. 项目根 `data/` 已经存在
2. 这是 `fix_wrong_paths.py` 之前一致选择的目标位置
3. 在 `AppContext.job_root()` 中已经硬编码使用 `storage_root` 作为基础

将 `config/config.yaml` 中 `storage.root_dir` 改为 `C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/data/runtime_data`（**包含** data/runtime_data 段），这样 `ctx.job_root()` 自动产出 `data/runtime_data/<emp>/<date>/<job_id>/...`，与实际目标位置一致。

### 步骤 2：迁移现有数据

创建迁移脚本 `scripts/fix_all_paths.py`，对所有 jobs 表记录：
- `source_pdf_path`
- `slot_summary_path`
- `component_summary_path`
- `ocr_summary_path`
- `manifest_path`
- `excel_path`

将所有 `backend/data/runtime_data/...` 路径下的文件移动到 `data/runtime_data/...`，并更新数据库所有相关字段。

脚本逻辑：
1. 连接 PostgreSQL
2. 扫描所有 jobs
3. 对每个 job：
   - 计算正确路径 `new_root = project_root / "data" / "runtime_data" / emp / date / job_id`
   - 旧路径 `old_root = project_root / "backend" / "data" / "runtime_data" / emp / date / job_id`
   - 如果旧路径存在，递归移动到新路径
   - 更新数据库 6 个路径字段

### 步骤 3：修复 `process_job_pipeline` 状态守卫

修改 `backend/app/services/pipeline_service.py` 第 41-60 行的 `process_job_pipeline`：
- **不要在第 47 行重置 status 为 `processing_export`**
- 而是先 `get_job` 读取当前 status
- 根据当前 status 决定行为：
  - `uploaded`/`annotating`/`failed` → 走完整流程（重置为 `processing_export` → YOLO）
  - `waiting_slot_review` → 直接进入 `run_real_pipeline`，让它在 status 守卫处走恢复分支
  - `processing_*` → 拒绝并发处理（返回）

### 步骤 4：修复路径读取函数

**修改 `backend/app/services/roi_service.py` 第 126-137 行** `get_slot_review_payload`：
- 使用与 `save_slot_review`（第 181-185 行）相同的 `is_absolute()` 检查模式
- 如果 DB 路径是相对路径且以 `data/runtime_data/` 开头 → 直接用
- 如果 DB 路径是绝对路径 → 直接用
- 如果 DB 路径是相对路径但不以 `data/` 开头 → 用 `ctx.storage_root / path`

**修改 `backend/app/routers/jobs.py` 第 258, 274, 283, 292 行** `get_component_review`：
- 同样使用 `is_absolute()` 模式

### 步骤 5：修复 `pipeline_service.py:647` 的错误 config key

将 `ctx.config.get("app", {}).get("root_dir", ".")` 改为 `ctx.config.get("storage", {}).get("root_dir", str(ctx.base_dir / "data" / "runtime_data"))`。

### 步骤 6：验证

1. 运行 `python scripts/fix_all_paths.py` 执行数据迁移
2. 启动后端服务
3. 在前端上传指定 PDF：`C:\Users\sesa849613\Desktop\dataset\v2\FD-004851-104C(L.V. SWITCHBOARD 'LVSB-05N2')(ITEM 4)  已完成.pdf`
4. 完整跑一遍流程：上传 → 标注 ROI → 模型提取仓位（8 个仓位检测）→ 确认并继续 → 元件提取（调用 MiniMax M3 API）→ OCR → 生成 Excel → 下载
5. 后端日志应看到：
   - `GET /api/jobs/.../slot-review` 返回 200 且 rois 数组非空
   - YOLO 检测到 8 个 slot
   - MiniMax API 被调用（带 proxy 和 verify=False）
   - 最终 status 变成 `completed`
   - Excel 文件生成成功

## 关键文件

### 修改
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\config\config.yaml`（已修改 `storage.root_dir`）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\app\services\pipeline_service.py`
  - 第 41-60 行 `process_job_pipeline`（状态守卫）
  - 第 647 行（错误的 config key）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\app\services\roi_service.py`
  - 第 126-137 行 `get_slot_review_payload`（路径读取）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\app\routers\jobs.py`
  - 第 258, 274, 283, 292 行 `get_component_review`（路径读取）

### 新建
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\scripts\fix_all_paths.py`（数据迁移脚本）

## 风险与回滚

- **数据迁移风险**：移动文件可能因权限失败 → 脚本用 try/except 记录失败的 job，不中断整体流程
- **路径修复风险**：修改后旧 job 仍然可能读取失败 → 数据迁移完成后，DB 中所有路径都会一致
- **流程修改风险**：状态守卫可能引入死锁 → 仔细测试两个入口（首次 process 和 resume from waiting_slot_review）

## 执行顺序

1. 先执行 `fix_all_paths.py` 迁移数据
2. 修复 `pipeline_service.py` 状态守卫
3. 修复 `roi_service.py` 和 `jobs.py` 路径读取
4. 修复 `pipeline_service.py:647` 的 config key
5. 重启后端服务
6. 前端完整跑一遍流程验证
