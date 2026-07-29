# UI ROI Extraction System - Product Requirement Document

## Overview
- **Summary**: 优化电气设备图纸元件识别系统的智能填充逻辑，当元件识别结果无文字信息（纯几何符号）时跳过智能填充调用，同时更新项目文档和版本控制配置，确保敏感文件不被提交到版本库。
- **Purpose**: 节省不必要的 API 调用成本和处理时间，提升系统效率；通过完善 `.gitignore` 和更新 `README.md` 确保项目安全性和可维护性。
- **Target Users**: 电气设备图纸分析系统的开发者和运维人员

## Goals
- 优化智能填充逻辑：无文字信息的元件跳过智能填充调用
- 完善 `.gitignore` 配置，确保敏感文件（如 config.yaml）不被提交
- 更新 `README.md` 文档，记录所有功能变更和改进
- 执行代码审查，确保代码质量符合规范

## Non-Goals (Out of Scope)
- 不修改核心元件识别算法
- 不改变元件映射表结构
- 不重构前后端架构
- 不添加新功能模块

## Background & Context
- 当前系统在元件识别后，会对所有"未匹配到"的元件调用智能填充 API
- 部分元件识别结果为"纯几何符号"（无文字信息），这些元件最终不会在前端展示，却仍然触发了智能填充调用
- `config/config.yaml` 文件包含 API 密钥等敏感信息，但未被 `.gitignore` 忽略，存在安全风险
- 项目 README 需要更新以反映最近的功能变更

## Functional Requirements

### FR-1: 删除智能填充功能
- **FR-1.1**: 删除 `doubao_api_service.py` 中的 `smart_fill_unmatched_components` 方法（约140行）
- **FR-1.2**: 删除 `pipeline_service.py` 中调用智能填充的代码块（约12行）
- **FR-1.3**: 删除 `jobs.py` 中调用智能填充的代码块（约10行）
- **FR-1.4**: 理由：未匹配到的元件不会在前端展示，智能填充无实际意义，且浪费 API 调用成本和时间

### FR-2: .gitignore 完善
- **FR-2.1**: 将 `config/config.yaml` 添加到 `.gitignore`，防止敏感配置文件被提交
- **FR-2.2**: 确认 `.env` 文件已被忽略（已存在）
- **FR-2.3**: 确认 `.venv/` 目录已被忽略（已存在）

### FR-3: README.md 更新
- **FR-3.1**: 在 README.md 末尾添加更新日志章节
- **FR-3.2**: 记录本次及之前会话中所有功能变更，包括：
  - 模糊匹配规则调整（3个字符→2个连续字符）
  - 标注类型下拉框移除
  - 修改坐标按钮移除
  - 代码审查修复（console.log清理、函数合并等）
  - 数据库自增ID修复
  - 智能填充优化
  - 元件审核备注显示原始识别文字
- **FR-3.3**: 每条记录包含变更内容和日期时间

### FR-4: 代码审查
- **FR-4.1**: 审查 `jobs.py` 中智能填充调用逻辑
- **FR-4.2**: 审查 `pipeline_service.py` 中智能填充调用逻辑
- **FR-4.3**: 审查 `doubao_api_service.py` 中 `fill_mapping_details` 和 `smart_fill_unmatched_components` 函数
- **FR-4.4**: 确保所有注释为中文
- **FR-4.5**: 确保无 `console.log` 调试语句残留（前端）
- **FR-4.6**: 确保无硬编码密钥/密码

## Non-Functional Requirements
- **NFR-1 (性能)**: 优化后应减少不必要的 API 调用，降低响应时间和成本
- **NFR-2 (安全)**: 敏感配置文件不得被提交到版本库
- **NFR-3 (可维护性)**: 代码注释清晰，文档完整

## Constraints
- **Technical**: 保持现有 API 接口不变，不得破坏现有功能
- **Business**: 智能填充优化后，对于有文字信息但未匹配到映射表的元件，仍需正常执行智能填充
- **Dependencies**: 依赖豆包 API 服务、PostgreSQL 数据库

## Assumptions
- "无文字信息"指 specification、line_name、id_text 三个字段全部为空
- 用户确认：识别文字未匹配到匹配项的元件，跳过智能填充（不会展示）
- config.yaml 包含敏感配置，不应提交到版本库

## Acceptance Criteria

### AC-1: 智能填充跳过逻辑
- **Given**: 元件识别结果中包含一个"非元件标识"的元件（specification/line_name/id_text 全为空）
- **When**: 系统尝试筛选需要智能填充的元件
- **Then**: 该元件应被过滤掉，不触发智能填充 API 调用
- **Verification**: `programmatic`
- **Notes**: 在 `jobs.py` 和 `pipeline_service.py` 中均需实现

### AC-2: 正常匹配元件不受影响
- **Given**: 元件识别结果中包含一个有文字信息（如 "L.T"）但未匹配到映射表的元件
- **When**: 系统筛选需要智能填充的元件
- **Then**: 该元件应纳入智能填充候选
- **Verification**: `programmatic`

### AC-3: .gitignore 安全性
- **Given**: `.gitignore` 文件
- **When**: 检查配置文件忽略规则
- **Then**: `config/config.yaml` 应在忽略列表中
- **Verification**: `programmatic`

### AC-4: README 更新完整性
- **Given**: 更新后的 README.md
- **When**: 检查更新日志章节
- **Then**: 应包含所有最近的功能变更记录，且每条有日期时间
- **Verification**: `human-judgment`

### AC-5: 代码审查通过
- **Given**: 代码审查完成
- **When**: 检查代码规范
- **Then**: 无阻塞性问题，无硬编码密钥，注释为中文
- **Verification**: `human-judgment`

## Open Questions
- [ ] 是否需要保留 `config.yaml` 的示例版本（如 `config.example.yaml`）？
- [ ] 智能填充调用的超时时间是否需要调整？