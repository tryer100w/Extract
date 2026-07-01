# UI Extract ROI 项目结构说明文档

## 一、项目概述

**UI Extract ROI** 是一个基于前后端分离架构的 PDF 图纸智能识别系统，主要用于从电气柜布局图中提取元件信息。系统采用人工标注 ROI（感兴趣区域）+ AI 模型自动识别的混合模式，实现从 PDF 图纸到结构化 Excel 数据的自动化转换。

### 核心技术栈

- **后端**：FastAPI (Python 3.10+) + SQLite
- **前端**：Vue 3 + Vite + Element Plus
- **AI 模型**：YOLO (仓位/元件检测) + PaddleOCR (文字识别)
- **PDF 处理**：PyMuPDF
- **部署**：Docker + Nginx

---

## 二、整体架构图

```
┌─────────────────────────────────────────────────────────┐
│                      前端层 (Vue 3)                      │
│  UploadView → AnnotateView → SlotReviewView →           │
│  ComponentReviewView → ResultView → HistoryView         │
└──────────────────────┬──────────────────────────────────┘
                       │ HTTP/REST API
                       ↓
┌─────────────────────────────────────────────────────────┐
│                   表示层 (Routers)                       │
│  jobs.py (任务管理)  |  rois.py (ROI 管理)               │
└──────────────────────┬──────────────────────────────────┘
                       │
                       ↓
┌─────────────────────────────────────────────────────────┐
│                 业务逻辑层 (Services)                    │
│  pipeline_service.py (管道处理)                          │
│  roi_service.py (ROI 业务逻辑)                           │
└──────────────────────┬──────────────────────────────────┘
                       │
                       ↓
┌─────────────────────────────────────────────────────────┐
│                 数据访问层 (Repositories)                │
│  job_repository.py (任务数据)                            │
│  roi_repository.py (ROI 数据)                            │
└──────────────────────┬──────────────────────────────────┘
                       │
                       ↓
┌─────────────────────────────────────────────────────────┐
│                   数据存储层                             │
│  SQLite (ui_extract_roi.db)  |  文件系统 (runtime_data) │
└─────────────────────────────────────────────────────────┘
```

---

## 三、目录结构详解

```
ui-extract-roi-3/
│
├── backend/                          # 后端服务（FastAPI）
│   ├── app/
│   │   ├── main.py                   # 应用入口，创建 FastAPI 实例
│   │   ├── core/                     # 核心模块
│   │   │   ├── config.py             # 配置加载和管理
│   │   │   └── utils.py              # 工具函数（时间、JSON、文件操作）
│   │   ├── models/                   # 数据模型层
│   │   │   └── schemas.py            # 数据模型定义（AppContext, Job, ROI）
│   │   ├── modules/                  # 业务模块
│   │   │   ├── fusion_ocr/           # OCR 规则管道模块
│   │   │   │   ├── __init__.py
│   │   │   │   ├── router.py         # 路由分发
│   │   │   │   ├── ocr_runner.py     # OCR 执行器
│   │   │   │   ├── context_binding.py # 上下文绑定
│   │   │   │   ├── component_name.py # 元件名称处理
│   │   │   │   ├── direct_name.py    # 直接名称映射
│   │   │   │   ├── dedup.py          # 去重逻辑
│   │   │   │   ├── excel_writer.py   # Excel 写入
│   │   │   │   └── hard_case_exporter.py # 困难案例导出
│   │   │   └── verify_slots/         # 仓位验证模块
│   │   │       ├── __init__.py
│   │   │       └── verify_slots.py   # 仓位识别验证逻辑
│   │   ├── routers/                  # 表示层（API 路由）
│   │   │   ├── jobs.py               # 任务相关 API（上传、列表、详情）
│   │   │   └── rois.py               # ROI 相关 API（预览、保存、审核）
│   │   ├── services/                 # 业务逻辑层
│   │   │   ├── pipeline_service.py   # 管道处理逻辑（YOLO + OCR）
│   │   │   └── roi_service.py        # ROI 业务逻辑（渲染、保存）
│   │   └── repositories/             # 数据访问层
│   │       ├── job_repository.py     # 任务数据 CRUD
│   │       └── roi_repository.py     # ROI 数据 CRUD + 导出
│   └── requirements.txt              # Python 依赖
│
├── frontend/                         # 前端服务（Vue 3）
│   ├── src/
│   │   ├── main.js                   # Vue 应用入口
│   │   ├── App.vue                   # 根组件
│   │   ├── router/                   # 路由配置
│   │   │   └── index.js              # 页面路由定义
│   │   ├── api/                      # API 封装
│   │   │   └── index.js              # Axios 实例和 API 方法
│   │   └── views/                    # 页面组件
│   │       ├── UploadView.vue        # PDF 上传页
│   │       ├── AnnotateView.vue      # ROI 标注页（Canvas 绘制）
│   │       ├── SlotReviewView.vue    # 仓位审核页
│   │       ├── ComponentReviewView.vue # 元件审核页
│   │       ├── ResultView.vue        # 结果展示页
│   │       └── HistoryView.vue       # 历史记录页
│   ├── index.html                    # HTML 入口
│   ├── package.json                  # Node.js 依赖
│   ├── vite.config.js                # Vite 配置（代理、别名）
│   └── nginx.conf                    # Nginx 配置（内置于前端容器）
│
├── models/                           # AI 模型文件
│   ├── slot_yolo/                    # 仓位检测模型
│   │   └── best.pt                   # YOLO 权重文件
│   ├── component_yolo/               # 元件检测模型
│   │   └── best.pt                   # YOLO 权重文件
│   └── paddleocr/                    # OCR 模型
│       ├── PP-OCRv5_server_det/      # 文字检测模型
│       └── PP-OCRv5_server_rec/      # 文字识别模型
│
├── config/                           # 配置文件
│   ├── config.yaml                   # 主配置文件（real 版本）
│   └── 标准元件映射表.md              # 元件名称映射规则
│
├── data/                             # 运行时数据
│   └── runtime_data/                 # 运行时数据目录
│       ├── ui_extract_roi.db         # SQLite 数据库
│       └── {employee_id}/            # 按工号组织的任务数据
│           └── {date}/
│               └── {job_id}/
│                   ├── input/        # 原始 PDF
│                   ├── preview/      # PDF 预览图
│                   ├── roi/          # ROI 裁剪图 + manifest
│                   ├── slot_yolo/    # 仓位检测结果
│                   ├── component_yolo/ # 元件检测结果
│                   ├── ocr/          # OCR 识别结果
│                   └── excel/        # 导出 Excel
│
├── .venv/                            # Python 虚拟环境（包含所有后端依赖）
│   ├── Lib/site-packages/            # 第三方依赖包（fastapi, uvicorn, pymupdf, opencv-python 等）
│   └── Scripts/                      # 虚拟环境脚本（python.exe, pip.exe, uvicorn.exe 等）

├── config.mock.yaml                  # Mock 模式配置（测试用）
├── docker-compose.yml                # Docker Compose 编排
├── Dockerfile                        # 后端 Docker 镜像
├── Dockerfile.frontend               # 前端 Docker 镜像
└── .env.example                      # 环境变量示例
```

---

## 四、后端架构详解

### 4.1 分层架构

#### 表示层 (Routers)
- **职责**：处理 HTTP 请求/响应，参数验证，路由分发
- **文件**：`jobs.py`, `rois.py`
- **关键 API**：
  ```python
  POST /api/jobs              # 上传 PDF 创建任务
  GET  /api/jobs              # 获取任务列表
  GET  /api/jobs/{job_id}     # 获取任务详情
  GET  /api/jobs/{job_id}/pages/{page_index}/preview  # 获取 PDF 预览
  POST /api/jobs/{job_id}/pages/{page_index}/rois     # 保存 ROI
  POST /api/jobs/{job_id}/process                     # 触发管道处理
  ```

#### 业务逻辑层 (Services)
- **职责**：实现核心业务逻辑，协调数据访问和外部服务
- **文件**：`pipeline_service.py`, `roi_service.py`
- **核心流程**：
  1. **ROI 导出**：从数据库读取 ROI，裁剪 PDF 生成图片
  2. **仓位检测**：YOLO 模型识别 ROI 中的仓位编号
  3. **元件检测**：YOLO 模型识别 ROI 中的元件类型
  4. **OCR 识别**：PaddleOCR 识别文字内容
  5. **规则绑定**：将 OCR 结果与标准元件映射表匹配
  6. **Excel 导出**：生成结构化数据表格

#### 数据访问层 (Repositories)
- **职责**：封装数据库操作，提供数据持久化接口
- **文件**：`job_repository.py`, `roi_repository.py`
- **主要方法**：
  ```python
  create_job_from_upload()    # 创建任务
  get_job()                   # 查询任务
  list_jobs()                 # 任务列表
  replace_page_rois()         # 保存 ROI
  export_rois_and_manifest()  # 导出 ROI 和清单
  ```

#### 数据模型层 (Models)
- **职责**：定义数据结构和业务对象
- **文件**：`schemas.py`
- **核心模型**：
  ```python
  AppContext      # 应用上下文（配置、路径、数据库连接）
  Job             # 任务对象（ID、状态、路径等）
  ROI             # ROI 对象（坐标、标签、页面索引）
  ```

### 4.2 数据库设计

**SQLite 数据库**：`data/runtime_data/ui_extract_roi.db`

**jobs 表**：
```sql
CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    source_pdf_name TEXT NOT NULL,
    source_pdf_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,           -- uploaded/annotating/queued/processing_export/processing_slot_yolo/pending_slot_detection/waiting_slot_review/processing_component_yolo/processing_ocr/waiting_component_review/processing_excel/completed/failed
    page_count INTEGER NOT NULL,
    pipeline_mode TEXT NOT NULL,    -- mock/real
    manifest_path TEXT,
    slot_summary_path TEXT,
    component_summary_path TEXT,
    ocr_summary_path TEXT,
    excel_path TEXT,
    error_message TEXT,
    preview_dpi INTEGER NOT NULL,
    export_dpi INTEGER NOT NULL,
    project_number TEXT,
    cabinet_name TEXT
);
```

**rois 表**：
```sql
CREATE TABLE rois (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    roi_index INTEGER NOT NULL,
    label TEXT NOT NULL,            -- ID/LineName/ACB/MCCB/Component
    x0 INTEGER NOT NULL,
    y0 INTEGER NOT NULL,
    x1 INTEGER NOT NULL,
    y1 INTEGER NOT NULL,
    preview_w INTEGER NOT NULL,
    preview_h INTEGER NOT NULL,
    pdf_x0 REAL NOT NULL,
    pdf_y0 REAL NOT NULL,
    pdf_x1 REAL NOT NULL,
    pdf_y1 REAL NOT NULL,
    artifact_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, page_index, roi_index)
);
```

### 4.3 管道处理流程

```
上传 PDF
  ↓
人工标注 ROI（Canvas 绘制矩形区域）
  ↓
保存 ROI 到数据库
  ↓
触发管道处理 (POST /api/jobs/{job_id}/process)
  ↓
┌─────────────────────────────────────────┐
│ 1. 导出 ROI 和 Manifest                 │
│    - 从数据库读取 ROI 坐标              │
│    - 用 PyMuPDF 裁剪 PDF 生成 PNG      │
│    - 生成 manifest.json（ROI 清单）     │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 2. 仓位检测 (Slot YOLO)                 │
│    - 加载 slot_yolo/best.pt 模型        │
│    - 对每个 ROI 图片进行推理            │
│    - 输出：仓位编号列表                 │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 3. 元件检测 (Component YOLO)            │
│    - 加载 component_yolo/best.pt 模型   │
│    - 对每个 ROI 图片进行推理            │
│    - 输出：元件类型列表                 │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 4. OCR 文字识别 (PaddleOCR)             │
│    - 加载 PP-OCRv5_server_det/rec       │
│    - 对每个 ROI 图片进行文字识别        │
│    - 输出：文字内容列表                 │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 5. 规则绑定 (Context Binding)           │
│    - 将 OCR 结果与标准元件映射表匹配    │
│    - 去重和冲突解决                     │
│    - 输出：结构化数据                   │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 6. Excel 导出                           │
│    - 生成 result.xlsx                   │
│    - 包含：仓位、元件、文字、坐标等     │
└─────────────────────────────────────────┘
```

---

## 五、前端架构详解

### 5.1 技术栈

- **Vue 3**：组合式 API (Composition API)
- **Vite**：构建工具，开发服务器
- **Element Plus**：UI 组件库
- **Axios**：HTTP 客户端
- **Vue Router**：路由管理

### 5.2 页面流程

```
UploadView (上传 PDF)
  ↓
AnnotateView (人工标注 ROI)
  ↓
SlotReviewView (仓位审核)
  ↓
ComponentReviewView (元件审核)
  ↓
ResultView (查看结果)
  ↓
HistoryView (历史记录)
```

### 5.3 核心页面说明

#### UploadView.vue
- **功能**：上传 PDF 文件，填写项目信息
- **表单字段**：
  - 工号 (employee_id) - 必填
  - 项目编号 (project_number) - 可选
  - 柜体名称 (cabinet_name) - 可选
  - PDF 文件 (pdf_file) - 必填

#### AnnotateView.vue
- **功能**：在 PDF 预览上绘制 ROI 矩形框，支持标注管理和撤销恢复
- **核心技术**：
  - Canvas 绘制（鼠标事件：mousedown/mousemove/mouseup）
  - 坐标转换（屏幕坐标 ↔ PDF 坐标）
  - 标注持久化（保存到数据库）
  - 历史记录管理（撤销/恢复）
- **标注类型**：ID, LineName, ACB, MCCB, Component
- **交互功能**：
  - **保存控制**："模型提取仓位"按钮在未保存标注时处于禁用状态，必须先保存才能触发模型提取
  - **标注删除**：点击画布上已标注区域选中，弹出删除按钮；或在标注列表中点击删除按钮
  - **标注列表**：表格展示所有标注，包含序号、类型、坐标和操作按钮
  - **撤销/恢复**：支持 Ctrl+Z 撤销、Ctrl+Y 恢复，保留操作历史记录
  - **键盘快捷键**：Delete/Backspace 删除选中标注；Ctrl+Z 撤销；Ctrl+Y 恢复

#### SlotReviewView.vue
- **功能**：审核 YOLO 检测的仓位结果
- **操作**：
  - 查看每个 ROI 的仓位检测结果
  - 手动修正错误识别
  - 确认或重新检测

#### ComponentReviewView.vue
- **功能**：审核 YOLO 检测的元件结果
- **操作**：
  - 查看每个 ROI 的元件检测结果
  - 手动修正错误识别
  - 确认或重新检测

#### ResultView.vue
- **功能**：展示最终处理结果
- **内容**：
  - 结构化数据表格
  - 下载 Excel 按钮
  - 查看原始 PDF

#### HistoryView.vue
- **功能**：查看所有历史任务
- **筛选条件**：工号、状态
- **操作**：跳转到对应页面继续处理

### 5.4 API 封装

```javascript
// frontend/src/api/index.js
export const jobApi = {
  create: (formData) => api.post('/jobs', formData),
  list: (params) => api.get('/jobs', { params }),
  get: (jobId) => api.get(`/jobs/${jobId}`),
  process: (jobId) => api.post(`/jobs/${jobId}/process`)
}

export const pdfApi = {
  getPreview: (jobId, pageIndex) =>
    api.get(`/jobs/${jobId}/pages/${pageIndex}/preview`, { responseType: 'blob' })
}

export const roiApi = {
  list: (jobId, pageIndex) =>
    api.get(`/jobs/${jobId}/pages/${pageIndex}/rois`),
  save: (jobId, pageIndex, rois) =>
    api.post(`/jobs/${jobId}/pages/${pageIndex}/rois`, { rois })
}

export const pipelineApi = {
  run: (jobId) => api.post(`/jobs/${jobId}/process`),
  extractSlots: (jobId) => api.post(`/jobs/${jobId}/process`)
}
```

---

## 六、配置文件说明

### 6.1 config.yaml

**位置**：`config/config.yaml`

**主要配置项**：

```yaml
app:
  pipeline_mode: "real"           # mock（测试）或 real（生产）
  preview_dpi: 120                # PDF 预览分辨率
  export_dpi: 450                 # ROI 导出分辨率

storage:
  root_dir: "data/runtime_data"        # 运行时数据根目录
  database_path: "data/runtime_data/ui_extract_roi.db"

pipeline:
  slot_confidence: 0.25           # 仓位检测置信度阈值
  slot_imgsz: 1280                # 仓位检测输入尺寸
  component_confidence: 0.15      # 元件检测置信度阈值
  component_imgsz: 960            # 元件检测输入尺寸
  enable_ocr_rule_binding: true   # 启用 OCR 规则绑定

models:
  slot_yolo_model: "/models/slot_yolo/best.pt"
  component_yolo_model: "/models/component_yolo/best.pt"
  ocr_backend: "paddleocr_context_binding"
  ocr_det_model: "/models/paddleocr/PP-OCRv5_server_det"
  ocr_rec_model: "/models/paddleocr/PP-OCRv5_server_rec"

dedup:
  slot:
    enabled: true
    iou_threshold: 0.60           # 仓位去重 IOU 阈值
  component:
    enabled: true
    iou_threshold: 0.50           # 元件去重 IOU 阈值
```

### 6.2 标准元件映射表

**位置**：`config/标准元件映射表.md`

**作用**：定义 OCR 识别结果到标准元件名称的映射规则

**示例**：
```markdown
| OCR 识别结果 | 标准元件名称 |
|-------------|-------------|
| ACB         | ACB         |
| MCCB        | MCCB        |
| B_B_C       | B_B_C       |
| 30V_DC      | 30V_DC      |
```

---

## 七、数据流转说明

### 7.1 文件存储结构

```
data/runtime_data/
└── {employee_id}/                # 按工号组织
    └── {date}/                   # 按日期组织
        └── {job_id}/             # 任务目录
            ├── input/
            │   └── source.pdf    # 原始 PDF
            ├── preview/
            │   ├── page_001.png  # PDF 预览图
            │   └── page_001.json # 预览元数据
            ├── roi/
            │   ├── manifest.json # ROI 清单
            │   ├── page_001_roi_001.png  # ROI 裁剪图
            │   └── page_001_roi_002.png
            ├── slot_yolo/
            │   ├── slot_summary.json     # 仓位检测结果
            │   ├── slot_review.json      # 审核结果
            │   └── corrected_slot_summary.json
            ├── component_yolo/
            │   └── component_summary.json # 元件检测结果
            ├── ocr/
            │   └── ocr_summary.json      # OCR 识别结果
            └── excel/
                ├── result.xlsx           # 最终导出 Excel
                └── pipeline_result.json  # 管道处理结果
```

### 7.2 关键数据文件

#### manifest.json
```json
{
  "schema_version": "ui_extract_roi_pipeline_v1",
  "artifact_type": "roi_manifest",
  "job": {
    "job_id": "job_20260629_155623_3342e4",
    "employee_id": "849613",
    "page_count": 1
  },
  "rois": [
    {
      "roi_id": "1",
      "page_number": 1,
      "roi_index": 1,
      "label": "Component",
      "roi_png_path": "roi/page_001_roi_001.png",
      "bbox": [100, 200, 300, 400]
    }
  ]
}
```

#### slot_summary.json
```json
{
  "schema_version": "ui_extract_roi_pipeline_v1",
  "artifact_type": "slot_summary",
  "stage": "slot_yolo",
  "summary": {
    "roi_count": 5,
    "slot_count_total": 20,
    "recognized_count": 18,
    "review_count": 2
  },
  "roi_results": [
    {
      "roi_id": "1",
      "page_number": 1,
      "slot_results": [
        {
          "slot_id": "1",
          "slot_code": "01",
          "confidence": 0.95,
          "bbox": [10, 20, 50, 60]
        }
      ]
    }
  ]
}
```

---

## 八、部署说明

### 8.1 开发环境

**启动后端**：
```bash
cd backend
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8018 --reload --app-dir backend
```

**启动前端**：
```bash
cd frontend
npm install
npm run dev
```

**访问地址**：
- 前端：http://localhost:3000
- 后端 API：http://localhost:8018
- API 文档：http://localhost:8018/docs

### 8.2 Docker 部署（推荐）

#### 8.2.1 环境准备

**服务器要求**：
- Linux (Ubuntu 20.04+ / CentOS 7+)
- Docker 20.10+
- Docker Compose 2.0+
- NVIDIA GPU + NVIDIA Container Toolkit（用于 YOLO/OCR 推理）

**安装 NVIDIA Container Toolkit**：
```bash
# 添加 NVIDIA 仓库
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/libnvidia-container/gpgkey | sudo apt-key add -
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.repo | sudo tee /etc/yum.repos.d/nvidia-container-toolkit.repo

# 安装
sudo yum install -y nvidia-container-toolkit
sudo systemctl restart docker
```

#### 8.2.2 打包流程

**步骤1：准备项目文件**
```bash
# 确保以下目录存在
ls -la
# backend/          - 后端代码
# frontend/         - 前端代码
# models/           - AI 模型文件
# config/           - 配置文件
# data/             - 运行时数据目录
# requirements.txt  - Python 依赖
# docker-compose.yml
# Dockerfile
# Dockerfile.frontend
```

**步骤2：配置环境变量**
```bash
# 复制环境变量模板
cp .env.example .env

# 编辑 .env 文件，配置实际路径
vim .env
```

**.env 示例配置**：
```bash
# 应用配置
APP_HOST=0.0.0.0
APP_PORT=8018
CONFIG_PATH=/app/config/config.yaml

# 流水线模式: mock 或 real
PIPELINE_MODE=real

# 模型路径（容器内路径）
SLOT_YOLO_MODEL=/models/slot_yolo/best.pt
COMPONENT_YOLO_MODEL=/models/component_yolo/best.pt
OCR_DET_MODEL=/models/paddleocr/PP-OCRv5_server_det
OCR_REC_MODEL=/models/paddleocr/PP-OCRv5_server_rec

# 存储路径（容器内路径）
STORAGE_ROOT_DIR=data/runtime_data
DATABASE_PATH=data/runtime_data/ui_extract_roi.db

# Nginx 端口
NGINX_PORT=80
```

**步骤3：构建 Docker 镜像**
```bash
# 构建所有服务镜像
docker-compose build

# 或单独构建
docker-compose build ui-extract-roi      # 后端
docker-compose build frontend            # 前端
```

**构建时间参考**：
- 后端镜像：约 15-30 分钟（需下载 CUDA、PyTorch、PaddleOCR 等）
- 前端镜像：约 2-5 分钟

**步骤4：启动服务**
```bash
# 启动所有服务（后台运行）
docker-compose up -d

# 查看服务状态
docker-compose ps

# 查看日志
docker-compose logs -f
```

#### 8.2.3 验证部署

**检查服务状态**：
```bash
# 查看容器状态
docker-compose ps

# 应看到：
# ui-extract-roi           Up (healthy)
# ui-extract-roi-frontend  Up (healthy)
```

**测试 API 接口**：
```bash
# 健康检查
curl http://localhost/api/health

# 应返回：
# {"status":"ok","pipeline_mode":"real"}
```

**访问前端页面**：
```
浏览器打开：http://<服务器IP>
```

#### 8.2.4 数据持久化

**运行时数据位置**：
```bash
# 数据库和运行时数据存储在 Docker Volume 中
docker volume ls
# ui-extract-roi-3_runtime_data

# 查看数据
docker run --rm -v ui-extract-roi-3_runtime_data:/data alpine ls -la /data
```

**备份数据**：
```bash
# 备份数据库
docker run --rm -v ui-extract-roi-3_runtime_data:/data -v $(pwd):/backup alpine tar czf /backup/runtime_data_backup.tar.gz /data

# 恢复数据
docker run --rm -v ui-extract-roi-3_runtime_data:/data -v $(pwd):/backup alpine tar xzf /backup/runtime_data_backup.tar.gz -C /
```

#### 8.2.5 常见问题

**Q1: GPU 不可用**
```bash
# 检查 NVIDIA 驱动
nvidia-smi

# 检查 Docker GPU 支持
docker run --rm --gpus all nvidia/cuda:12.3.2-base-ubuntu22.04 nvidia-smi
```

**Q2: 模型加载失败**
```bash
# 检查模型文件挂载
docker-compose exec ui-extract-roi ls -la /models

# 确保模型文件存在
ls -la models/slot_yolo/best.pt
ls -la models/component_yolo/best.pt
```

**Q3: 端口冲突**
```bash
# 修改 .env 中的 NGINX_PORT
NGINX_PORT=8080  # 改为其他端口

# 重启服务
docker-compose restart
```

### 8.3 手动部署（非 Docker）

#### 8.3.1 后端部署

**步骤1：安装 Python 3.10+**
```bash
# Ubuntu
sudo apt install python3.10 python3.10-venv python3-pip

# CentOS
sudo yum install python3 python3-pip
```

**步骤2：创建虚拟环境**
```bash
cd /opt/ui-extract-roi
python3 -m venv .venv
source .venv/bin/activate
```

**步骤3：安装依赖**
```bash
pip install -r requirements.txt
```

**步骤4：配置环境变量**
```bash
export CONFIG_PATH=/opt/ui-extract-roi/config/config.yaml
export STORAGE_ROOT_DIR=/opt/ui-extract-roi/data/runtime_data
export DATABASE_PATH=/opt/ui-extract-roi/data/runtime_data/ui_extract_roi.db
```

**步骤5：启动服务**
```bash
# 使用 systemd 管理
sudo vim /etc/systemd/system/ui-extract-roi.service
```

**systemd 服务配置**：
```ini
[Unit]
Description=UI Extract ROI Backend API
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/ui-extract-roi
Environment="PATH=/opt/ui-extract-roi/.venv/bin"
Environment="CONFIG_PATH=/opt/ui-extract-roi/config/config.yaml"
ExecStart=/opt/ui-extract-roi/.venv/bin/python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8018
Restart=always

[Install]
WantedBy=multi-user.target
```

**启动服务**：
```bash
sudo systemctl daemon-reload
sudo systemctl enable ui-extract-roi
sudo systemctl start ui-extract-roi
sudo systemctl status ui-extract-roi
```

#### 8.3.2 前端部署

**步骤1：安装 Node.js 20+**
```bash
# Ubuntu
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs

# CentOS
curl -fsSL https://rpm.nodesource.com/setup_20.x | sudo bash -
sudo yum install -y nodejs
```

**步骤2：构建前端**
```bash
cd /opt/ui-extract-roi/frontend
npm install
npm run build
```

**步骤3：配置 Nginx**
```bash
# 复制构建产物
sudo mkdir -p /usr/share/nginx/html
sudo cp -r dist/* /usr/share/nginx/html/

# 配置 Nginx
sudo vim /etc/nginx/conf.d/ui-extract-roi.conf
```

**Nginx 配置**：
```nginx
server {
    listen 80;
    server_name localhost;

    root /usr/share/nginx/html;
    index index.html;

    gzip on;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml;

    # 前端路由 - SPA支持
    location / {
        try_files $uri $uri/ /index.html;
    }

    # API反向代理到后端服务
    location /api/ {
        proxy_pass http://localhost:8018/api/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        client_max_body_size 100M;
        proxy_connect_timeout 60s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;
    }

    # 静态资源缓存
    location ~* \.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2|ttf|eot)$ {
        expires 1y;
        add_header Cache-Control "public, immutable";
    }
}
```

**启动 Nginx**：
```bash
sudo nginx -t
sudo systemctl restart nginx
sudo systemctl enable nginx
```

---

## 九、常见问题

### Q1: 为什么需要人工标注 ROI？
A: ROI（感兴趣区域）用于告诉系统"看哪里"。不同 PDF 图纸结构不同，人工标注可以灵活指定需要提取的区域，提高识别准确性。

### Q2: 模型检测的是什么？
A: 
- **Slot YOLO**：检测仓位编号（如 01, 02, 03...）
- **Component YOLO**：检测元件类型（如 ACB, MCCB, B_B_C...）
- **PaddleOCR**：识别文字内容（如 ID, LineName...）

### Q3: 数据持久化在哪里？
A: 
- **数据库**：`data/runtime_data/ui_extract_roi.db`（SQLite）
- **文件**：`data/runtime_data/{employee_id}/{date}/{job_id}/`

### Q4: 如何切换 Mock/Real 模式？
A: 修改 `config/config.yaml` 中的 `app.pipeline_mode`：
- `mock`：使用模拟数据，不加载真实模型
- `real`：使用真实模型进行检测

---

## 十、总结

本项目采用前后端分离架构，后端遵循分层设计（表示层、业务逻辑层、数据访问层），前端使用 Vue 3 组合式 API。核心流程是：人工标注 ROI → AI 模型检测 → 规则绑定 → Excel 导出。系统支持 Docker 部署，具有良好的可扩展性和维护性。
