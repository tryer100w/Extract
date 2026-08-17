# Services 层重构计划（待执行）

> **状态**：计划文档，未执行
> **生成日期**：2026-08-14
> **适用版本**：当前 main 分支（已通过若干轮清理：删 mock / OCR / fusion_ocr / dedup.component 等）
> **目标**：把 `app/services/` 从"junk drawer 临界点"重构为"按业务子领域分组的清晰子包"

---

## 1. 现状盘点

### 1.1 文件大小（重构前）

| 文件 | 行数 | 评估 |
|------|------|------|
| `services/doubao_api_service.py` | **1618** | 🔴 上帝类，需拆分 |
| `services/slot_detection.py` | 1236 | 🟡 职责混合（读取历史 + 执行检测）|
| `services/component_review.py` | 814 | 🟡 可监控 |
| `services/component_match.py` | 730 | 🟡 承担太多职责 |
| `services/roi_service.py` | 719 | 🟡 5 类功能混在一起 |
| `services/mq_consumer.py` | 530 | 🟢 合理 |
| `services/job_service.py` | 520 | 🟢 合理 |
| `services/pipeline_service.py` | 382 | � 合理（清完 mock/OCR 后）|
| `services/yolo_runners.py` | 373 | 🟢 合理 |
| `services/excel_export.py` | 230 | 🟢 合理 |
| `services/component_mapping_service.py` | 224 | 🟢 合理 |
| `services/mq_producer.py` | 165 | 🟢 合理 |
| `services/slot_dedup.py` | 115 | 🟢 合理（刚移过来）|
| `services/job_log.py` | 114 | 🟢 合理 |
| `services/slot_common_code_cache.py` | 94 | 🟢 合理 |
| `services/__init__.py` | 21 | 🟢 合理 |

**总计**：7885 行 / 16 文件

### 1.2 真正的结构性问题（不是"文件大"）

1. **`doubao_api_service.py` 职责越界**：包含约 400 行属于 component matching 域的代码（`fill_mapping_details` 等），与豆包 API 服务无关
2. **`slot_detection.py` 职责混合**：3 个检测入口（sync/async/MQ）+ 2 个历史任务读取函数，毫无关联
3. **`roi_service.py` 5 类功能**：query / save / preview / export 全混在一个文件
4. **`services/` 命名空间混乱**：`component_match` 与 `component_mapping_service` 前缀相同易混淆

---

## 2. 目标结构

```
app/services/
├── __init__.py                        # 顶层 re-export（保持向后兼容）
├── doubao/                            # 豆包 API 客户端（拆分）
│   ├── __init__.py
│   ├── client.py                      # DoubaoAPIService + sync/async 双 client
│   ├── prompts.py                     # 所有 _build_prompt_* + _build_slot_annotation_rule
│   ├── post_process.py                # _post_validate_matches + _resolve_style_variant + _pick_style_candidate_from_list
│   └── service.py                     # 公开 API（extract_components_*） + create_doubao_service
├── detection/                         # 仓位 + 元件检测
│   ├── __init__.py
│   ├── single_slot.py                 # detect_single_slot + detect_one_slot
│   ├── batch_async.py                 # detect_multiple_slots (async)
│   └── pipeline.py                    # run_real_component_pipeline + 结果读取函数
├── component/                         # 元件相关
│   ├── __init__.py
│   ├── match.py                       # 文本规范化 + 映射匹配 + 样式（吸收 doubao 越界的 400 行）
│   ├── review.py                      # component_review（保留）
│   ├── mapping_service.py             # 映射表 CRUD（重命名自 component_mapping_service）
│   └── excel_export.py                # 保留
├── roi/                               # ROI 服务
│   ├── __init__.py
│   ├── query.py                       # get_page_rois / get_slot_review_payload / get_job_result
│   ├── save.py                        # save_page_rois / save_slot_review
│   ├── preview.py                     # render_preview_for_page
│   └── export.py                      # export_rois_and_manifest
├── jobs/                              # 任务相关
│   ├── __init__.py
│   ├── service.py                     # job_service（核心编排）
│   ├── log.py                         # job_log
│   └── pipeline.py                    # pipeline_service
├── mq/                                # 消息队列
│   ├── __init__.py
│   ├── consumer.py                    # mq_consumer
│   └── producer.py                    # mq_producer
├── yolo_runners.py                    # 保留（与 detection/ 紧耦合但本身已聚焦）
└── shared/                            # 跨子包共享
    ├── __init__.py
    ├── slot_dedup.py
    └── slot_common_code_cache.py
```

### 2.1 顶层 `__init__.py` 策略

**不**做全量 re-export（会鼓励"业务代码乱 import"）。只暴露**少数关键入口**作为兼容层：

```python
"""Service layer - business logic.

子包结构（2026-08 重构）：
- doubao/:     豆包 API 客户端
- detection/:  仓位 + 元件检测
- component/:  元件相关
- roi/:        ROI 服务
- jobs/:       任务相关
- mq/:         消息队列
- shared/:     跨子包共享

新代码请直接 import 子包；这里仅保留少量顶层 re-export 以兼容旧路径。
"""
from .pipeline import process_job_pipeline, run_real_pipeline
from .roi import get_job_result, get_page_rois, get_slot_review_payload, save_page_rois, save_slot_review
```

**所有旧路径必须显式迁移**到子包——不要在 `services/__init__.py` 里 re-export 全部符号。

---

## 3. 实施步骤（按风险递增，每步独立可校验）

### Step 1：拆 `doubao_api_service.py`（1618 行）— **最高优先**

#### 1.1 文件映射

| 原方法 | 原行号（大致） | 新位置 |
|--------|---------------|--------|
| `_filter_chinese_chars` | 23-38 | `doubao/client.py` |
| `DoubaoAPIError` | 41-43 | `doubao/client.py` |
| `DoubaoAPIService.__init__` | 49-88 | `doubao/client.py` |
| `_build_prompt_with_keys_only` | 90-102 | `doubao/prompts.py` |
| `_build_style_disambiguation_rule` | 104-145 | `doubao/prompts.py` |
| `_build_prompt_full` | 146-176 | `doubao/prompts.py` |
| `_normalize_match_key` | 181-188 | `doubao/prompts.py` |
| `_build_slot_annotation_rule` | 484-503 | `doubao/prompts.py` |
| `_post_validate_matches` | 190-317 | `doubao/post_process.py` |
| `_extract_style_keywords` | 318-334 | `doubao/post_process.py` |
| `_resolve_style_variant` | 336-437 | `doubao/post_process.py` |
| `_pick_style_candidate_from_list` | 439-482 | `doubao/post_process.py` |
| `extract_components_from_image` | 505-528 | `doubao/service.py` |
| `extract_components_from_image_async` | 530-555 | `doubao/service.py` |
| `_extract_components_from_image_impl` | 558-724 | `doubao/service.py` |
| `_extract_components_from_image_impl_async` | 726-893 | `doubao/service.py` |
| `extract_components_batch` | 896-940 | `doubao/service.py` |
| `extract_components_multi_slot` | 943-965 | `doubao/service.py` |
| `extract_components_multi_slot_async` | 968-1018 | `doubao/service.py` |
| `_extract_components_multi_slot_impl` | 1021-1208 | `doubao/service.py` |
| `create_doubao_service` | 1604-1618 | `doubao/service.py` |

#### 1.2 修正职责越界（同步进行）

把以下方法从 `DoubaoAPIService` 类剥离成 `component_match.py` 的**模块函数**：

| 方法 | 原行号 | 新位置 |
|------|--------|--------|
| `fill_mapping_details` | 1210-1427 | `component/match.py` |
| `_find_mapping_key` | 1429-1553 | `component/match.py` |
| `_apply_mapping_entry` | 1555-1602 | `component/match.py` |

#### 1.3 调用方式调整

- `DoubaoAPIService._post_validate_matches(parsed)` → `prompts/post_process.py::post_validate_matches(parsed)` （模块函数，**不依赖 self**）
- `DoubaoAPIService._build_prompt_*()` → `prompts.py::build_prompt_*()` （模块函数）
- `DoubaoAPIService.fill_mapping_details(results, ...)` → `from app.services.component.match import fill_mapping_details`

#### 1.4 向后兼容 shim

**保留** `services/doubao_api_service.py`，作为兼容层：

```python
"""向后兼容 shim. 新代码请直接 import app.services.doubao.X."""
from app.services.doubao import (
    DoubaoAPIService,
    create_doubao_service,
    fill_mapping_details,  # 仍可从这里 import, 但实际定义在 component.match
)
__all__ = ["DoubaoAPIService", "create_doubao_service", "fill_mapping_details"]
```

#### 1.5 验证步骤

```bash
# 1) 语法
python -m py_compile app/services/doubao/*.py

# 2) 导入兼容
python -c "
from app.services.doubao_api_service import DoubaoAPIService, create_doubao_service
from app.services.doubao import client, prompts, post_process, service
print('imports OK')
"

# 3) 启动校验
python -c "from app.main import app; print('routes:', len(app.routes))"

# 4) 单元级 smoke（无 API key 时）
python -c "
from app.services.doubao import create_doubao_service
from app.services.component_match import fill_mapping_details
print('functions exist')
"
```

---

### Step 2：拆 `slot_detection.py`（1236 行）

#### 2.1 文件映射

| 原方法/函数 | 原行号 | 新位置 |
|------------|--------|--------|
| `get_slot_result_data` | 51 | `detection/pipeline.py` |
| `get_component_result_data` | 63 | `detection/pipeline.py` |
| `detect_single_slot` | 75-322 | `detection/single_slot.py` |
| `detect_one_slot` | 323-380 | `detection/single_slot.py` |
| `detect_multiple_slots` (async) | 381-826 | `detection/batch_async.py` |
| `run_real_component_pipeline` | 827-1236 | `detection/pipeline.py` |

#### 2.2 验证步骤

```bash
python -m py_compile app/services/detection/*.py
python -c "from app.main import app; print('routes:', len(app.routes))"
```

#### 2.3 兼容 shim

```python
# services/slot_detection.py
"""向后兼容 shim."""
from app.services.detection.single_slot import detect_single_slot, detect_one_slot
from app.services.detection.batch_async import detect_multiple_slots
from app.services.detection.pipeline import run_real_component_pipeline, get_slot_result_data, get_component_result_data
__all__ = [
    "detect_single_slot", "detect_one_slot", "detect_multiple_slots",
    "run_real_component_pipeline", "get_slot_result_data", "get_component_result_data",
]
```

---

### Step 3：拆 `component_match.py`（730 行 + 接收 doubao 越界的 400 行）

| 原模块 | 新位置 |
|--------|--------|
| `normalize_component_text` | `component/match.py` |
| `simplify_specification` | `component/match.py` |
| `correct_slot_code` | `component/match.py` |
| `_STYLE_VALUES` / `_normalize_jobs_style` / `_resolve_final_style` / `_style_matches_base` | `component/match.py` |
| `read_component_summary` / `read_slot_summary` / `read_component_detections` / `read_slot_detections` / `resolve_job_dir` / `resolve_job_dir_by_id` | `component/match.py`（保持不变）|
| `fill_mapping_details` / `_find_mapping_key` / `_apply_mapping_entry`（**从 doubao 搬过来**）| `component/match.py` |
| `_get_component_api_service` | `component/match.py` |

> ⚠️ 这一步会让 `component/match.py` 变成 ~1100 行。**预期效果**：豆包包只 ~700 行（4 文件），component 包 ~1500 行（4 文件）——总行数不变，但职责分组清晰。

---

### Step 4：拆 `roi_service.py`（719 行）

| 原函数 | 新位置 |
|--------|--------|
| `get_page_rois` | `roi/query.py` |
| `get_slot_review_payload` | `roi/query.py` |
| `get_job_result` | `roi/query.py` |
| `save_page_rois` | `roi/save.py` |
| `save_slot_review` | `roi/save.py` |
| `render_preview_for_page` | `roi/preview.py` |
| `export_rois_and_manifest` | `roi/export.py` |

---

### Step 5：拆 `mq_*.py` 与 `job_*.py` + `pipeline_service.py`

`mq_consumer.py` / `mq_producer.py` → `mq/` 子包
`job_service.py` / `job_log.py` / `pipeline_service.py` → `jobs/` 子包

这些文件**当前行数都不大**（165 / 520 / 114 / 382），拆分子包主要是**命名空间组织**，不是解决臃肿。

---

## 4. 验证矩阵（每步必跑）

| 检查项 | 命令 |
|--------|------|
| 语法 | `python -m py_compile app/services/<sub>/<file>.py` |
| 旧路径仍可 import | `python -c "from app.services.doubao_api_service import ..."` |
| 新路径可 import | `python -c "from app.services.doubao import ..."` |
| FastAPI 启动 | `python -c "from app.main import app; print(len(app.routes))"` |
| 路由数 = 10 | （重构前/后必须一致）|
| 函数签名不变 | （用 git diff 或简单 `inspect.signature` 对比）|

---

## 5. 风险点

### 5.1 循环 import 风险

- `component/match.py` 需要 `fill_mapping_details` 调到 `service.py` 的 prompt 结果吗？**不需要**——`fill_mapping_details` 只接收 LLM 已返回的 dict，不调 API
- 但 `_get_component_api_service` 在 `match.py` 里延迟 import `create_doubao_service`——拆完后延迟 import 路径需保留

### 5.2 `pipeline_service` 的 re-export

README 里 `from app.services.pipeline_service import xxx` 是公开 API。**必须在 `services/__init__.py` 里保留 re-export** 直到下游全部迁移。

### 5.3 `from app.services.X` vs `from ..services.X` 混用

- `component_review.py:26` 用 `from app.services.component_match import ...`（绝对路径）
- `pipeline_service.py:89` 用 `from ..services.roi_service import ...`（相对路径）
- 重构后**统一用绝对路径**（`from app.services.component.match import ...`），并删除所有 `from ..services` 风格

### 5.4 未跑真实业务流的风险

本环境无 PG/Redis/RabbitMQ/豆包 API key，**仅能验证 import + 启动 + 语法**。真实业务回归需要在测试环境跑：
- 1 个完整 pipeline（PDF → Excel）
- 1 个 MQ 元件检测任务
- 1 个 ROI 标注 → 审核 → 保存全流程

---

## 6. 执行检查清单

- [ ] Step 1: 拆 doubao_api_service.py
  - [ ] 1.1 创建 `doubao/` 子包目录
  - [ ] 1.2 创建 `client.py`
  - [ ] 1.3 创建 `prompts.py`
  - [ ] 1.4 创建 `post_process.py`
  - [ ] 1.5 创建 `service.py`
  - [ ] 1.6 移动 `fill_mapping_details` 等到 `component_match.py`
  - [ ] 1.7 创建兼容 shim `services/doubao_api_service.py`
  - [ ] 1.8 运行验证矩阵

- [ ] Step 2: 拆 slot_detection.py
  - [ ] 2.1 创建 `detection/` 子包
  - [ ] 2.2 移动函数到对应文件
  - [ ] 2.3 创建兼容 shim
  - [ ] 2.4 运行验证矩阵

- [ ] Step 3: 拆 component_match.py（接收 doubao 越界代码）
  - [ ] 3.1 创建 `component/` 子包
  - [ ] 3.2 整合 `component_match.py` + `component_review.py` + `component_mapping_service.py` + `excel_export.py`
  - [ ] 3.3 创建兼容 shim
  - [ ] 3.4 运行验证矩阵

- [ ] Step 4: 拆 roi_service.py
  - [ ] 4.1 创建 `roi/` 子包
  - [ ] 4.2 按 query/save/preview/export 拆分
  - [ ] 4.3 创建兼容 shim
  - [ ] 4.4 运行验证矩阵

- [ ] Step 5: 拆 mq / jobs 子包（命名空间组织）
  - [ ] 5.1 创建 `mq/` 子包
  - [ ] 5.2 创建 `jobs/` 子包
  - [ ] 5.3 创建兼容 shim
  - [ ] 5.4 运行验证矩阵

- [ ] Step 6: 全局清理
  - [ ] 6.1 移除所有 `from ..services` 风格的 import
  - [ ] 6.2 更新 README 目录树
  - [ ] 6.3 移除 `services/__init__.py` 中的旧 re-export
  - [ ] 6.4 最终验证：所有 router 仍能加载

---

## 7. 预期收益

| 维度 | 重构前 | 重构后 |
|------|--------|--------|
| `services/` 最大文件 | 1618 行 | ~400 行（doubao/service.py）|
| 单文件平均行数 | 493 行 | ~300 行 |
| 命名空间清晰度 | � 16 个扁平文件 | 🟢 7 个语义子包 |
| 职责越界 | 🔴 fill_mapping_details 错放在 doubao | 🟢 全部归位到 component/match |
| 单元测试可行性 | 🔴 1618 行类无法测 | � 每个子模块独立测 |

---

## 8. 不在本次重构范围内的事项

- 单元测试补齐（需要后续专项 PR）
- 前端架构调整
- README 完整重写（仅在 Step 6 同步更新目录树）
- 部署脚本 / Docker 调整
