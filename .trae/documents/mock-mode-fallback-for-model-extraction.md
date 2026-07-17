# Mock 模式兜底机制 - 模型提取失败后正常进入下一个页面

## Context

当前用户在 `AnnotateView.vue` 点击"模型提取仓位"按钮时，前端调用 `POST /api/jobs/{jobId}/process`，但后端**根本不存在这个端点**——`backend/app/routers/` 下没有 `@router.post("/{job_id}/process")` 路由，因此 API 永远返回 404。`process_job_pipeline` 函数虽然在 `pipeline_service.py:22` 已实现并被导出，但没有任何 router、scheduler 或后台任务调用它（属于死代码）。

结果：用户点击按钮后，前端 `catch` 块显示"模型提取失败"toast，无法进入 `SlotReviewView`。

即使端点补上，mock 模式下如果 `run_mock_pipeline` 中任何一步抛异常（写文件、JSON 序列化等），`process_job_pipeline` 顶层的 `except` (line 38-41) 会将状态设为 `failed`，用户同样被卡住。

**目标**：在 mock 模式下，无论模型提取成功、部分失败、还是完全异常，都要保证用户能进入下一个页面（`SlotReviewView`），并能继续走完流程。真实模式 (real) 沿用现有的 `pending_slot_detection` 兜底逻辑不动。

## Recommended Approach

三处修改：后端加端点 + 后端加 mock 兜底 + 前端加轮询与即时跳转。

### 1. 新增 `/process` 端点

**文件**: `backend/app/routers/jobs.py`

在文件顶部新增 `from fastapi import BackgroundTasks`，并在文件末尾（line 209 之前）新增：

```python
from ..services.pipeline_service import process_job_pipeline

@router.post("/{job_id}/process")
async def process_job(job_id: str, request: Request, background_tasks: BackgroundTasks):
    """触发后台流水线，立即返回 queued 状态。"""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT job_id FROM cabinet_extra.jobs WHERE job_id = %s", (job_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Job not found")
    finally:
        conn.close()
    ctx = request.app.state.ctx
    background_tasks.add_task(process_job_pipeline, ctx, job_id)
    return {"job_id": job_id, "status": "queued"}
```

用 `BackgroundTasks` 而非同步调用——流水线可能耗时数十秒，前端 axios 默认超时 60s (`frontend/src/api/index.js:6`)，后台任务立即返回避免超时。

### 2. 增强 `process_job_pipeline` 的 mock 兜底

**文件**: `backend/app/services/pipeline_service.py`

将 line 38-41 的 `except` 块替换为：

```python
except Exception as exc:
    tb = traceback.format_exc()
    print(tb, flush=True)
    _apply_mock_fallback(ctx, job_id, str(exc), tb)
```

并在 `run_mock_pipeline`（line 44）入口包一层 try/except，转发到同一个兜底函数：

```python
def run_mock_pipeline(ctx, job_row, manifest_path):
    try:
        # ... existing body lines 46-82 不变 ...
    except Exception as exc:
        tb = traceback.format_exc()
        print(tb, flush=True)
        _apply_mock_fallback(ctx, job_row["job_id"], str(exc), tb)
```

新增 `_apply_mock_fallback` 辅助函数（放在 `run_real_pipeline` 上方）：

```python
def _apply_mock_fallback(ctx: AppContext, job_id: str, exc_msg: str, tb: str) -> None:
    """Mock 模式下绝不阻塞用户。生成 demo Excel 并设置 waiting_slot_review 状态。"""
    job_row = get_job(ctx, job_id)
    if job_row is None:
        return
    # 真实模式沿用原 failed 行为
    if (job_row.get("pipeline_mode") or "real") != "mock":
        update_job(ctx, job_id, status="failed", error_message=tb)
        return
    # 如果 manifest 没生成，尝试补一次
    manifest_path_str = job_row.get("manifest_path")
    manifest_path = Path(manifest_path_str) if manifest_path_str else None
    if manifest_path is None or not manifest_path.exists():
        try:
            from ..repositories import export_rois_and_manifest
            manifest_path = export_rois_and_manifest(ctx, job_row)
        except Exception as inner:
            print(f"[mock-fallback] manifest export failed: {inner}", flush=True)
            manifest_path = None
    # 生成 demo Excel（复用 line 338 已有的 helper）
    if manifest_path is not None:
        try:
            generate_demo_excel(ctx, job_row, manifest_path)
        except Exception as inner:
            print(f"[mock-fallback] generate_demo_excel failed: {inner}", flush=True)
    note = f"Mock pipeline failed ({exc_msg}); using demo Excel fallback."
    update_job(
        ctx,
        job_id,
        status="waiting_slot_review",
        error_message=note,
    )
```

**为何用 `waiting_slot_review` 而非 `pending_slot_detection`**：`SlotReviewView.vue:15` 对 `pending_slot_detection` 状态禁用"确认并继续"按钮，会再次卡住用户。`waiting_slot_review` 让按钮保持可用，用户可继续走完流程。

### 3. 前端：立即跳转 + SlotReviewView 轮询状态

**文件 A**: `frontend/src/views/AnnotateView.vue`（line 383-399）

把同步等待改为 fire-and-forget + 立即跳转：

```js
const runModelExtract = async () => {
  if (!hasSaved.value) { ElMessage.warning('请先保存标注后再进行模型提取'); return }
  processing.value = true
  try {
    pipelineApi.extractSlots(jobId).catch(() => { /* 状态在 SlotReview 页面轮询 */ })
    ElMessage.info('模型提取已启动，正在处理中...')
    router.push(`/slot-review/${jobId}`)
  } finally {
    processing.value = false
  }
}
```

**文件 B**: `frontend/src/views/SlotReviewView.vue`

`onMounted(loadJob)` 改为：首次加载后，如果状态在 in-flight 集合里，每 1.5s 轮询 `jobApi.get` 一次直到 status 脱离 in-flight：

```js
import { onUnmounted } from 'vue'
let pollTimer = null
const inFlight = ['uploaded','annotating','queued','processing_export',
                  'processing_slot_yolo','processing_component_yolo',
                  'processing_ocr','processing_excel']
const startPolling = () => {
  if (!inFlight.includes(job.value?.status)) return
  pollTimer = setInterval(async () => {
    await loadJob()
    if (!inFlight.includes(job.value?.status)) clearInterval(pollTimer)
  }, 1500)
}
onMounted(() => loadJob().then(startPolling))
onUnmounted(() => pollTimer && clearInterval(pollTimer))
```

`SlotReviewView.vue:9-15` 已能正确处理 `waiting_slot_review`（按钮可点）和 `pending_slot_detection`（按钮禁用，提示返回标注）——模板无须改。

## Reuse Summary

| 现有组件 | 位置 | 用途 |
|---|---|---|
| `process_job_pipeline` | `pipeline_service.py:22` | 流水线主入口，保留并加兜底 |
| `run_mock_pipeline` | `pipeline_service.py:44` | mock 流水线，包 try/except |
| `generate_demo_excel` | `pipeline_service.py:338` | 复用生成兜底 Excel |
| `export_rois_and_manifest` | `repositories/roi_repository.py:131` | 复用补 manifest |
| `update_job` / `get_job` | `repositories/job_repository.py` | DB 写入 |
| `JOB_STATUS_OPTIONS.waiting_slot_review` | `models/schemas.py:66` | 兜底目标状态 |

## Verification

1. **Mock 模式冒烟**：`.env` 设置 `PIPELINE_MODE=mock`，启动后端；上传一个 job；调用 `POST /api/jobs/{id}/process`，断言返回 `200 {"status":"queued"}`；轮询 `GET /api/jobs/{id}`，验证 status 流转到 `waiting_slot_review` 或 `completed`，且 `data/runtime_data/<emp>/<date>/<job>/excel/result.xlsx` 存在。
2. **Mock 强制失败**：在 `run_mock_pipeline` 临时 monkey-patch `write_json` 抛异常，调用端点，断言 status 为 `waiting_slot_review`（非 `failed`）且 Excel 文件仍生成。
3. **Real 模式回归**：`.env` 设置 `PIPELINE_MODE=real`，强制 `slot_backend_error=True`，确认 status 仍走 `pending_slot_detection` 路径（与本次改动前一致）。
4. **前端 E2E**：浏览器 mock 模式，从 `AnnotateView` 点"模型提取仓位"，确认立即跳转到 `SlotReviewView`，页面短暂显示"加载中"或"仓位审核"，轮询后状态更新为 `waiting_slot_review`，"确认并继续"按钮可点击。
5. **404 行为保留**：对不存在的 `job_id` 调用 `/process` 仍返回 404。

## Critical Files

- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\app\routers\jobs.py`（新增端点）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\app\services\pipeline_service.py`（mock 兜底 + 新增 `_apply_mock_fallback`）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\frontend\src\views\AnnotateView.vue`（fire-and-forget 跳转）
- `c:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\frontend\src\views\SlotReviewView.vue`（轮询状态）
