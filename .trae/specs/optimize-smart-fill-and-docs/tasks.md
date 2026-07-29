# UI ROI Extraction System - Implementation Plan

## [x] Task 1: 删除 doubao_api_service.py 中的智能填充方法
- **Priority**: high
- **Depends On**: None
- **Description**: 
  - 删除 `backend/app/services/doubao_api_service.py` 中 `smart_fill_unmatched_components` 方法（第715-855行，约140行代码）
  - 理由：未匹配到的元件不会在前端展示，智能填充无实际意义，且浪费 API 调用成本
- **Acceptance Criteria Addressed**: AC-1, AC-2
- **Test Requirements**:
  - `programmatic` TR-1.1: `grep smart_fill` 在整个 backend 目录中无匹配结果 ✅

## [x] Task 2: 删除 pipeline_service.py 中的智能填充调用
- **Priority**: high
- **Depends On**: Task 1
- **Description**: 
  - 删除 `backend/app/services/pipeline_service.py` 中第557-568行的智能填充调用代码块
- **Acceptance Criteria Addressed**: AC-1
- **Test Requirements**:
  - `programmatic` TR-2.1: `grep smart_fill` 无匹配结果 ✅
  - `programmatic` TR-2.2: `fill_mapping_details` 调用后直接跳到 `results[slot_id] = slot_result` ✅

## [x] Task 3: 删除 jobs.py 中的智能填充调用
- **Priority**: high
- **Depends On**: Task 1
- **Description**: 
  - 删除 `backend/app/routers/jobs.py` 中第764-773行的智能填充调用代码块
- **Acceptance Criteria Addressed**: AC-1
- **Test Requirements**:
  - `programmatic` TR-3.1: `grep smart_fill` 无匹配结果 ✅
  - `programmatic` TR-3.2: `fill_mapping_details` 调用后直接到 `components = slot_result.get("components", [])` ✅

## [x] Task 4: 更新 .gitignore 配置
- **Priority**: high
- **Depends On**: None
- **Description**: 
  - 将 `config/config.yaml` 添加到 `.gitignore`
- **Acceptance Criteria Addressed**: AC-3
- **Test Requirements**:
  - `programmatic` TR-4.1: `config/config.yaml` 在 `.gitignore` 中 ✅

## [x] Task 5: 代码审查与规范修复
- **Priority**: medium
- **Depends On**: Task 1, Task 2, Task 3
- **Description**: 
  - 代码审查通过：无 bare except、无 FIXME/TODO、无 console.log 残留
  - 注释均为中文
  - 密钥从环境变量读取（无硬编码）
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**:
  - `human-judgment` TR-5.1: 无阻塞性问题 ✅
  - `programmatic` TR-5.3: 无 hardcoded 密钥 ✅

## [x] Task 6: 更新 README.md 文档
- **Priority**: medium
- **Depends On**: Task 1, Task 2, Task 3
- **Description**: 
  - README.md 末尾已添加"更新日志"章节，包含所有关键变更记录
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `human-judgment` TR-6.1: 更新日志包含所有关键变更 ✅

## [x] Task 7: 验证所有变更
- **Priority**: high
- **Depends On**: All tasks
- **Description**: 
  - 所有检查已通过
- **Acceptance Criteria Addressed**: All
- **Test Requirements**:
  - `programmatic` TR-7.1: grep smart_fill 无匹配 ✅
  - `programmatic` TR-7.2: 无 console.log 残留 ✅
  - `human-judgment` TR-7.3: 人工检查通过 ✅