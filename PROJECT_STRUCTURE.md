# UI Extract ROI 项目结构说明文档

## 一、项目概述

**UI Extract ROI** 是一个基于前后端分离架构的 PDF 图纸智能识别系统，主要用于从电气柜布局图中提取元件信息。系统采用人工标注 ROI（感兴趣区域）+ AI 模型自动识别的混合模式，实现从 PDF 图纸到结构化 Excel 数据的自动化转换。

### 核心技术栈

- **后端**：FastAPI (Python 3.10+) + PostgreSQL
- **前端**：Vue 3 + Vite + Element Plus + Pinia
- **AI 模型**：YOLOv8 (仓位/元件检测) + MiniMax M3 API (元件识别)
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
│  health.py (健康检查)                                    │
└──────────────────────┬──────────────────────────────────┘
                       │
                       ↓
┌─────────────────────────────────────────────────────────┐
│                 业务逻辑层 (Services)                    │
│  pipeline_service.py (管道处理)                          │
│  roi_service.py (ROI 业务逻辑)                           │
│  minimax_api_service.py (MiniMax API调用)                │
│  mock_data_service.py (模拟数据)                         │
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
│  PostgreSQL (FSLSystem_dev)  |  文件系统 (runtime_data) │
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
│   │   │   ├── fusion_ocr/           # OCR 规则管道模块（已弃用）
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
│   │   │   ├── rois.py               # ROI 相关 API（预览、保存、审核）
│   │   │   └── health.py             # 健康检查 API
│   │   ├── services/                 # 业务逻辑层
│   │   │   ├── pipeline_service.py   # 管道处理逻辑（YOLO + MiniMax）
│   │   │   ├── roi_service.py        # ROI 业务逻辑（渲染、保存）
│   │   │   ├── minimax_api_service.py # MiniMax API 封装
│   │   │   └── mock_data_service.py  # Mock 数据服务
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
│   │   ├── store/                    # Pinia 状态管理
│   │   │   └── jobStore.js           # 任务状态管理
│   │   └── views/                    # 页面组件
│   │       ├── UploadView.vue        # PDF 上传页
│   │       ├── AnnotateView.vue      # ROI 标注页（Canvas 绘制）
│   │       ├── SlotReviewView.vue    # 仓位审核页（支持人工新增仓位）
│   │       ├── ComponentReviewView.vue # 元件审核页
│   │       ├── ResultView.vue        # 结果展示页
│   │       └── HistoryView.vue       # 历史记录页
│   ├── index.html                    # HTML 入口
│   ├── package.json                  # Node.js 依赖
│   ├── vite.config.js                # Vite 配置（代理、别名）
│   └── nginx.conf                    # Nginx 配置（内置于前端容器）
│
├── models/                           # AI 模型文件（git忽略）
│   ├── slot_yolo/                    # 仓位检测模型
│   │   └── best.pt                   # YOLO 权重文件
│   ├── component_yolo/               # 元件检测模型
│   │   └── best.pt                   # YOLO 权重文件
│   └── paddleocr/                    # OCR 模型（已弃用）
│       ├── PP-OCRv4_det_infer/       # 文字检测模型
│       └── PP-OCRv4_rec_infer/       # 文字识别模型
│
├── config/                           # 配置文件
│   ├── config.yaml                   # 主配置文件（real 版本）
│   ├── config.mock.yaml              # Mock 模式配置（测试用）
│   ├── 元件映射表.md                  # 元件名称映射规则（71条）
│   ├── 电子元件映射表.md              # 电子元件映射表
│   └── 电气元件映射表.md              # 电气元件映射表
│
├── data/                             # 运行时数据（git忽略）
│   └── runtime_data/                 # 运行时数据目录
│       └── {employee_id}/            # 按工号组织的任务数据
│           └── {date}/
│               └── {job_id}/
│                   ├── input/        # 原始 PDF
│                   ├── preview/      # PDF 预览图
│                   ├── roi/          # ROI 裁剪图 + manifest
│                   ├── slot_yolo/    # 仓位检测结果
│                   ├── component_yolo/ # 元件检测结果
│                   └── excel/        # 导出 Excel
│
├── .venv/                            # Python 虚拟环境（git忽略）
├── .env.example                      # 环境变量示例
├── .gitignore                        # Git 忽略规则
├── README.md                         # 项目说明
├── PROJECT_STRUCTURE.md              # 项目结构说明
├── DEPLOYMENT.md                     # 部署说明
└── requirements.txt                  # 全局 Python 依赖（已迁移至 backend/requirements.txt）
```

---

## 四、后端架构详解

### 4.1 分层架构

#### 表示层 (Routers)
- **职责**：处理 HTTP 请求/响应，参数验证，路由分发
- **文件**：`jobs.py`, `rois.py`, `health.py`
- **关键 API**：
  ```python
  POST /api/jobs              # 上传 PDF 创建任务
  GET  /api/jobs              # 获取任务列表
  GET  /api/jobs/{job_id}     # 获取任务详情
  POST /api/jobs/{job_id}/process  # 触发管道处理
  GET  /api/jobs/{job_id}/slot-review      # 获取仓位审核数据
  POST /api/jobs/{job_id}/slot-review     # 保存仓位审核结果
  GET  /api/jobs/{job_id}/component-review # 获取元件审核数据
  POST /api/jobs/{job_id}/component-review # 保存元件审核结果
  GET  /api/health            # 健康检查
  ```

#### 业务逻辑层 (Services)
- **职责**：实现核心业务逻辑，协调数据访问和外部服务
- **文件**：`pipeline_service.py`, `roi_service.py`, `minimax_api_service.py`, `mock_data_service.py`
- **核心流程**：
  1. **ROI 导出**：从数据库读取 ROI，裁剪 PDF 生成图片
  2. **仓位检测**：YOLO 模型识别 ROI 中的仓位编号
  3. **元件检测**：调用 MiniMax M3 API 识别元件信息
  4. **规则绑定**：将识别结果与标准元件映射表匹配
  5. **Excel 导出**：生成结构化数据表格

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

**PostgreSQL 数据库**：`FSLSystem_dev`

**jobs 表**（cabinet_extra.jobs）：
```sql
CREATE TABLE cabinet_extra.jobs (
    job_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    source_pdf_name TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    page_count INTEGER NOT NULL,
    project_number TEXT,
    cabinet_name TEXT
);
```

**rois 表**（cabinet_extra.rois）：
```sql
CREATE TABLE cabinet_extra.rois (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    roi_index INTEGER NOT NULL,
    label TEXT NOT NULL,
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
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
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
│ 3. 仓位审核 (Slot Review)               │
│    - 用户审核 YOLO 检测结果              │
│    - 支持人工新增、修改、删除仓位        │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 4. 元件识别 (MiniMax API)               │
│    - 调用 MiniMax M3 API                │
│    - 通过代理服务器访问外部 API          │
│    - 输出：元件信息列表                 │
└──────────────────┬──────────────────────┘
                   ↓
┌─────────────────────────────────────────┐
│ 5. 元件审核 (Component Review)          │
│    - 用户审核元件识别结果                │
│    - 支持手动修正错误识别               │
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
- **Pinia**：状态管理

### 5.2 页面流程

```
UploadView (上传 PDF)
  ↓
AnnotateView (人工标注 ROI)
  ↓
SlotReviewView (仓位审核，支持人工新增)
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
  - **保存控制**："模型提取仓位"按钮在未保存标注时处于禁用状态
  - **标注删除**：点击画布上已标注区域选中，弹出删除按钮
  - **标注列表**：表格展示所有标注，包含序号、类型、坐标和操作按钮
  - **撤销/恢复**：支持 Ctrl+Z 撤销、Ctrl+Y 恢复
  - **键盘快捷键**：Delete/Backspace 删除选中标注

#### SlotReviewView.vue
- **功能**：审核 YOLO 检测的仓位结果，支持人工新增仓位
- **核心技术**：
  - Canvas 绘制（支持图片旋转和坐标转换）
  - 人工绘制新仓位区域
  - 确认添加对话框
- **操作**：
  - 查看每个 ROI 的仓位检测结果
  - 手动修正错误识别
  - 绘制并添加新仓位
  - 确认或重新检测

#### ComponentReviewView.vue
- **功能**：审核 MiniMax API 识别的元件结果
- **操作**：
  - 查看每个仓位的元件识别结果
  - 手动修正错误识别
  - 跳过并查看结果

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

export const reviewApi = {
  getSlotReview: (jobId) => api.get(`/jobs/${jobId}/slot-review`),
  saveSlotReview: (jobId, data) => api.post(`/jobs/${jobId}/slot-review`, data),
  getComponentReview: (jobId) => api.get(`/jobs/${jobId}/component-review`),
  saveComponentReview: (jobId, data) => api.post(`/jobs/${jobId}/component-review`, data)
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
  root_dir: "backend/data/runtime_data"  # 运行时数据根目录

pipeline:
  slot_confidence: 0.25           # 仓位检测置信度阈值
  slot_imgsz: 1280                # 仓位检测输入尺寸

models:
  slot_yolo_model: "models/slot_yolo/best.pt"
  component_yolo_model: "models/component_yolo/best.pt"

minimax:
  api_key: "${MINIMAX_API_KEY}"   # MiniMax API 密钥（环境变量）
  group_id: "${MINIMAX_GROUP_ID}" # MiniMax Group ID（环境变量）
  api_endpoint: "https://api.minimax.chat/v1/text/chatcompletion"
  timeout: 60                     # 请求超时时间（秒）
  retry_max: 3                    # 最大重试次数

proxy:
  http_proxy: "http://58.220.95.32:80"
  https_proxy: "http://58.220.95.32:80"
```

### 6.2 元件映射表

**位置**：`config/元件映射表.md`

**作用**：定义识别结果到标准元件名称的映射规则

---

## 七、数据流转说明

### 7.1 文件存储结构

```
backend/data/runtime_data/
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
            │   └── component_summary.json # 元件识别结果
            └── excel/
                ├── result.xlsx           # 最终导出 Excel
                └── pipeline_result.json  # 管道处理结果
```

---

## 八、部署说明

### 8.1 开发环境

**启动后端**：
```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

**启动前端**：
```bash
cd frontend
npm install
npm run dev
```

**访问地址**：
- 前端：http://localhost:3000
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs

### 8.2 关键配置

**环境变量**：
- `MINIMAX_API_KEY`: MiniMax API 密钥
- `MINIMAX_GROUP_ID`: MiniMax Group ID
- `DB_HOST`: 数据库主机（默认：10.231.52.140）
- `DB_PORT`: 数据库端口（默认：15432）
- `FORCE_CPU`: 强制使用 CPU（默认：1）

---

## 九、常见问题

### Q1: 为什么需要人工标注 ROI？
A: ROI（感兴趣区域）用于告诉系统"看哪里"。不同 PDF 图纸结构不同，人工标注可以灵活指定需要提取的区域，提高识别准确性。

### Q2: 模型检测的是什么？
A: 
- **Slot YOLO**：检测仓位编号（如 01, 02, 03...）
- **MiniMax API**：识别元件详细信息（类型、参数等）

### Q3: 数据持久化在哪里？
A: 
- **数据库**：PostgreSQL (`FSLSystem_dev`)
- **文件**：`backend/data/runtime_data/{employee_id}/{date}/{job_id}/`

### Q4: 如何切换 Mock/Real 模式？
A: 修改 `config/config.yaml` 中的 `app.pipeline_mode`：
- `mock`：使用模拟数据，不加载真实模型
- `real`：使用真实模型进行检测

### Q5: MiniMax API 调用失败怎么办？
A: 检查代理配置是否正确，确保网络可以访问 MiniMax API 服务器。

---

## 十、总结

本项目采用前后端分离架构，后端遵循分层设计（表示层、业务逻辑层、数据访问层），前端使用 Vue 3 组合式 API。核心流程是：人工标注 ROI → YOLO 仓位检测 → 人工审核 → MiniMax 元件识别 → 人工审核 → Excel 导出。系统支持网络代理访问外部 API，具有良好的可扩展性和维护性。