# UI ROI Extraction System

> 基于 YOLO + Doubao 大模型 API 的电气设备 UI 区域提取系统，用于从电气设备图纸中自动识别和提取仓位信息及元件参数。

[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688.svg)](https://fastapi.tiangolo.com/)
[![Vue](https://img.shields.io/badge/Vue-3.x-4FC08D.svg)](https://vuejs.org/)
[![Vite](https://img.shields.io/badge/Vite-5.x-646CFF.svg)](https://vitejs.dev/)
[![License](https://img.shields.io/badge/license-MIT-lightgrey.svg)](#许可证)

---

## 目录

- [项目简介](#项目简介)
- [核心功能](#核心功能)
- [技术栈](#技术栈)
- [架构与目录](#架构与目录)
- [快速开始](#快速开始)
- [API 接口](#api-接口)
- [元件映射表](#元件映射表)
- [状态流转](#状态流转)
- [数据库](#数据库)
- [配置](#配置)
- [开发指南](#开发指南)
- [常见问题](#常见问题)
- [变更记录](#变更记录)
- [许可证](#许可证)

---

## 项目简介

UI ROI Extraction System 是将电气设备图纸分析流程**自动化**的一站式平台。通过 YOLO 目标检测 + 豆包大模型视觉识别 + 元件映射表自动匹配，向工程师提供：

- 在浏览器中上传 PDF 图纸并自动预处理
- YOLO 自动检测仓位区域（Slot Detection）
- 豆包大模型识别仓位内电气元件（断路器、隔离开关、指示灯等）
- 元件映射表自动匹配 line1-line4 参数（支持模糊匹配与电流电压数值替换）
- 人工审核与修正（仓位标注、元件确认）
- Excel 导出完整的元件参数表

**核心目标**：把原本依赖人工逐页识别图纸的流程，迁移到 AI 辅助 + 人工复核的半自动化 Web 平台。

---

## 核心功能

| 模块 | 功能说明 | 关键接口 |
| ---- | -------- | -------- |
| 任务管理 | 创建任务、上传 PDF、查询任务列表与状态 | `POST /api/jobs` / `GET /api/jobs` |
| PDF 处理 | 上传 PDF 后自动转 PNG，逐页预览 | `POST /api/jobs/{job_id}/upload` |
| 仓位检测 | YOLO 模型自动检测电气图纸中的仓位区域（ROI） | `POST /api/jobs/{job_id}/process` |
| 仓位标注 | 手动绘制 ROI 标注框，支持撤销/恢复，快捷键操作 | `POST /api/rois/{job_id}` |
| 仓位审核 | 审核 YOLO 检测结果，支持手动新增/删除仓位 | `GET/POST /api/jobs/{job_id}/slot-review` |
| 元件识别 | 豆包大模型识别仓位内元件，返回 specification/line_name/id_text | `POST /api/jobs/{job_id}/detect-slot` |
| 元件映射 | 根据识别结果自动匹配元件映射表，填充 line1-line4（支持模糊匹配） | — |
| 元件审核 | 人工审核元件识别结果，确认或修正识别信息 | `GET/POST /api/jobs/{job_id}/component-review` |
| Excel 导出 | 将审核完成的元件参数表导出为 Excel | `POST /api/jobs/{job_id}/export` |
| 映射管理 | 在线查看和管理元件映射表（文字信息 → line1-line4） | `GET/POST /api/component-mapping` |
| 网络代理 | 支持配置代理服务器访问外部大模型 API | — |

### 模块完成度

| 模块 | 状态 | 说明 |
| ---- | ---- | ---- |
| 任务管理 | ✅ ready | 创建 / 列表 / 状态查询 |
| PDF 处理 | ✅ ready | 上传 / 转 PNG / 逐页预览 |
| 仓位检测 (YOLO) | ✅ ready | 自动检测 + 人工标注补充 |
| 仓位审核 | ✅ ready | 新增 / 删除 / 确认 |
| 元件识别 (Doubao) | ✅ ready | 豆包 Seed 1.6 视觉模型 |
| 元件映射匹配 | ✅ ready | 精确匹配 + 模糊匹配（2字符连续） |
| 元件审核 | ✅ ready | 确认 / 修正 / 过滤非元件 |
| Excel 导出 | ✅ ready | 按任务导出完整元件参数表 |
| 映射管理 | ✅ ready | 在线增删改查映射条目 |

---

## 技术栈

### 后端

| 组件 | 用途 |
| ---- | ---- |
| **FastAPI** | 高性能异步 Web 框架 |
| **Python 3.10+** | 后端语言 |
| **YOLOv8 (Ultralytics)** | 仓位区域目标检测 |
| **Doubao Seed 1.6 / 2.0 Mini API** | 大模型元件识别 |
| **PostgreSQL + psycopg2** | 数据持久化 |
| **openpyxl** | Excel 生成与导出 |
| **PyMuPDF (fitz)** | PDF 转 PNG 处理 |
| **uvicorn** | ASGI 服务器 |

### 前端

| 组件 | 用途 |
| ---- | ---- |
| **Vue 3** | UI 框架（Composition API） |
| **Vite 5** | 开发与构建工具 |
| **Vue Router 4** | 路由管理 |
| **Pinia** | 状态管理 |
| **Element Plus** | UI 组件库 |
| **Axios** | HTTP 客户端 |

### 数据存储

- **PostgreSQL** — 业务数据持久化（jobs、rois、job_logs、component_mappings 表位于 `cabinet_extra` schema）
- **Redis** — 元件映射表缓存（cache-aside，不可用时自动降级直连 PostgreSQL）
- **本地文件系统** — 上传 PDF、转 PNG 图片、运行时数据（`data/runtime_data/`）
- **YOLO 模型权重** — 本地文件（`models/slot_yolo/`、`models/component_yolo/`）

---

## 架构与目录

### 分层

```
┌──────────────────────────────────────────────────────────┐
│  Vue 3 + Vite  ───── /api/* ──► Vite Proxy ──► :8018    │
└──────────────────────────────────────────────────────────┘
                                │
                                ▼
┌──────────────────────────────────────────────────────────┐
│                    FastAPI (:8018)                       │
│  Router → Service → Repository → PostgreSQL              │
│     │         │                                          │
│     │         ├──► YOLO (仓位检测)                       │
│     │         └──► Doubao API (元件识别)                 │
└──────────────────────────────────────────────────────────┘
                                │
                                ▼
    PostgreSQL (cabinet_extra.jobs / rois / job_logs)
    本地文件系统 (data/runtime_data/)
```

### 目录树

```
ui-extract-roi-3/
├── backend/                              # FastAPI 后端服务（端口 8018）
│   ├── app/
│   │   ├── core/                         # 核心模块
│   │   │   ├── context.py                # 运行时上下文（AppContext + 路径/元数据工具）
│   │   │   ├── db.py                     # 数据库连接管理器
│   │   │   ├── exceptions.py             # 自定义异常类
│   │   │   ├── logger.py                 # 日志配置（SafeTimedRotatingFileHandler）
│   │   │   ├── redis_client.py           # Redis 客户端创建（懒加载降级）
│   │   │   └── response.py               # 统一响应格式（{code, message, data}）
│   │   ├── models/
│   │   │   ├── database.py              # 数据库表定义 + schema 版本常量
│   │   │   └── orm.py                   # SQLAlchemy ORM 模型（jobs/rois/job_logs）
│   │   ├── modules/                      # 业务模块
│   │   │   └── fusion_ocr/               # OCR 融合模块
│   │   │       ├── context_binding.py    # PaddleOCR 上下文绑定
│   │   │       ├── dedup.py              # 仓位检测结果去重
│   │   │       ├── ocr_runner.py         # OCR 执行器
│   │   │       └── router.py             # 模块路由
│   │   ├── repositories/                 # 数据访问层（Session 注入）
│   │   │   ├── job_repository.py         # 任务 CRUD
│   │   │   ├── mapping_repository.py     # 元件映射表 CRUD
│   │   │   └── roi_repository.py         # ROI CRUD
│   │   ├── routers/                      # API 路由层
│   │   │   ├── jobs.py                   # 任务相关接口（含批量检测）
│   │   │   ├── rois.py                   # 标注相关接口
│   │   │   ├── component_mapping.py      # 映射表管理接口
│   │   │   └── health.py                 # 健康检查
│   │   ├── schemas/                      # Pydantic 请求/响应模型
│   │   │   └── mapping_schema.py         # 映射表模型
│   │   ├── services/                     # 业务服务层
│   │   │   ├── component_mapping_service.py # 映射表读写服务
│   │   │   ├── component_match.py        # 公共匹配模块（文本规范化/映射匹配/任务产物读取）
│   │   │   ├── component_review.py       # 元件审核数据组装/保存
│   │   │   ├── doubao_api_service.py     # 豆包 API 调用 + 映射匹配
│   │   │   ├── excel_export.py           # Excel 导出
│   │   │   ├── job_service.py            # 任务核心编排（CRUD/视图组装）
│   │   │   ├── mock_data_service.py      # Mock 数据服务
│   │   │   ├── pipeline_service.py       # 流水线核心编排（状态机/OCR 流程）
│   │   │   ├── roi_service.py            # ROI 标注服务
│   │   │   ├── slot_detection.py         # 仓位检测（单/批量）
│   │   │   └── yolo_runners.py           # YOLO 模型加载与推理
│   │   ├── utils/                        # 工具函数
│   │   │   ├── excel_utils.py            # Excel 写入工具
│   │   │   ├── file_utils.py             # 文件读写工具
│   │   │   ├── string_utils.py           # 字符串工具
│   │   │   └── time_utils.py             # 时间工具
│   │   └── main.py                       # 应用入口 + CORS + 中间件
│   ├── data/runtime_data/                # 运行时数据（git 忽略）
│   ├── models/                           # 模型权重（git 忽略）
│   └── requirements.txt                  # Python 依赖
│
├── frontend/                             # Vue 3 前端（端口 3000）
│   ├── src/
│   │   ├── api/                          # API 请求封装
│   │   │   └── index.js                  # axios 实例 + 所有接口
│   │   ├── composables/                  # 组合式函数
│   │   │   ├── useJobPolling.js          # 任务状态轮询
│   │   │   └── useCanvasAnnotation.js    # 画布标注交互
│   │   ├── router/                       # 路由配置
│   │   ├── store/                        # Pinia 状态管理
│   │   │   └── jobStore.js               # 任务状态
│   │   ├── utils/                        # 工具函数
│   │   │   └── response.js               # 统一响应解包（unwrap）
│   │   ├── views/                        # 页面组件
│   │   │   ├── AnnotateView.vue          # 标注页面
│   │   │   ├── SlotReviewView.vue        # 仓位审核
│   │   │   ├── ComponentReviewView.vue   # 元件审核
│   │   │   ├── HistoryView.vue           # 历史任务
│   │   │   ├── MappingView.vue           # 映射表管理
│   │   │   ├── ResultView.vue            # 结果导出
│   │   │   └── UploadView.vue            # 上传页面
│   │   ├── App.vue                       # 根组件
│   │   └── main.js                       # 入口文件
│   ├── package.json
│   └── vite.config.js                    # Vite 配置（host 0.0.0.0 + 代理）
│
├── config/                               # 配置文件
│   ├── config.yaml                       # 主配置（git 忽略，首次运行需手动创建）
│   └── 元件映射表.md                      # 元件映射表
├── scripts/                              # 运维脚本（模型下载/映射加载/数据迁移）
├── sql/
│   └── component_mappings.sql            # 元件映射表建表与初始化数据（127 条）
├── .env.example                          # 环境变量示例
├── .gitignore                            # Git 忽略规则
└── README.md
```

---

## 快速开始

### 环境要求

| 组件 | 版本 |
| ---- | ---- |
| Python | 3.10+ |
| Node.js | 18+ |
| PostgreSQL | 13+ |

### 1. 克隆

```bash
git clone <repository-url>
cd ui-extract-roi-3
```

### 2. 启动后端

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate          # Windows
# source .venv/bin/activate       # Linux / macOS

pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8018 --reload
```

启动成功后可访问：

| 入口 | URL |
| ---- | --- |
| API 根路径 | <http://127.0.0.1:8018> |
| Swagger UI | <http://127.0.0.1:8018/docs> |
| 健康检查 | <http://127.0.0.1:8018/api/health> |

### 3. 启动前端

另开终端：

```powershell
cd frontend
npm install
npm run dev
```

前端访问：<http://127.0.0.1:3000/>

> **局域网访问**：前端 dev server 已配置 `host: 0.0.0.0`，后端 uvicorn 也使用 `--host 0.0.0.0`，因此同一局域网内的其他设备可通过 `http://<本机IP>:3000` 访问前端、`http://<本机IP>:8018/docs` 访问后端 Swagger。

### 4. 验证

浏览器打开前端地址，看到上传页面即表示系统正常运行。打开 DevTools → Network，所有 `/api/*` 请求应自动代理到后端 `:8018` 上。

---

## API 接口

| 方法 | 路径 | 描述 |
| ---- | ---- | ---- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/jobs` | 获取任务列表 |
| POST | `/api/jobs` | 创建新任务 |
| GET | `/api/jobs/{job_id}` | 获取任务详情 |
| POST | `/api/jobs/{job_id}/upload` | 上传 PDF 文件 |
| POST | `/api/jobs/{job_id}/process` | 执行处理流程（YOLO + 识别） |
| GET | `/api/jobs/{job_id}/pages/{page_index}/preview` | 预览页面图片 |
| GET | `/api/jobs/{job_id}/slot-review` | 获取仓位审核数据 |
| POST | `/api/jobs/{job_id}/slot-review` | 保存仓位审核结果 |
| GET | `/api/jobs/{job_id}/component-review` | 获取元件审核数据 |
| POST | `/api/jobs/{job_id}/component-review` | 保存元件审核结果 |
| POST | `/api/jobs/{job_id}/detect-slot` | 单仓位元件检测 |
| POST | `/api/jobs/{job_id}/export` | 导出 Excel |
| GET | `/api/rois/{job_id}` | 获取标注数据 |
| POST | `/api/rois/{job_id}` | 保存标注数据 |
| GET | `/api/component-mapping` | 获取映射表 |
| POST | `/api/component-mapping` | 更新映射表 |

---

## 元件映射表

元件映射表（已迁入 PostgreSQL `cabinet_extra.component_mappings` 表，共 **127 条**定义，原始数据源为 `config/元件映射表.md`）。映射表格式（`特征` 字段已按需求移除）：

| 字段 | 说明 | 示例 |
| ---- | ---- | ---- |
| text_info | 元件标识 | `800A TPN D.O.T. MCCB` |
| line1 | 英文名称 | `800A TPN D.O.T. MCCB` |
| line2 | 补充英文信息 | `3 POLE` |
| line3 | 中文名称 | `800A TPN D.O.T. MCCB` |
| line4 | 补充中文信息 | — |

建表与初始化数据见 `sql/component_mappings.sql`。

### 匹配流程

匹配由 `fill_mapping_details()` 统一处理（`backend/app/services/doubao_api_service.py`），采用多层回退策略：

| 层级 | 入口 | 说明 |
|------|------|------|
| 1 | `matched_mapping_key` 精确命中 | LLM 返回的键直接在映射表中找到 |
| 2 | 大小写模糊匹配 | 忽略大小写差异再试 |
| 3 | id_text/specification 精确优先 | 当 id_text/spec 是更短更精确的映射键时，替代 LLM 的 matched_key |
| 4 | id_text/specification 回退 | matched_key 不在映射表时，直接用 id_text/spec 查找 |
| 5 | review_reason 正则提取 | 从 `已在元件映射表中找到匹配（文字信息：xxx）` 中提取文字标识查找 |
| 6 | 追加 FOR 回退 | spec 不以 FOR/FROM 结尾时，追加 ` FOR` 再匹配（含去电流匹配） |
| 7 | 前缀匹配 | 短标识符（如 `L1`）匹配完整键（如 `L1（实心圆元件）`） |
| 8 | `_find_mapping_key()` 模糊匹配 | 去电流/电压后按单词级 token 匹配 |

**匹配成功后** `_apply_mapping_entry()` 填充 line1-line4 并自动替换电流/电压数值。

#### 匹配示例

| 识别文本 | 映射键 | 结果 | 原因 |
| -------- | ------ | ---- | ---- |
| `630A MCCB` | `630A MCCB` | ✅ 通过 | 完全匹配 |
| `630A MCCB` | `800A MCCB` | ✅ 通过 | 单词匹配 + 数字匹配（电流兼容） |
| `MCCB 4 POLE` | `MCCB BREAKER` | ✅ 通过 | 单词匹配 + 连续匹配 |
| `NA 02` | `800A TPN SWITCH` | ❌ 拒绝 | 无公共单词、无连续匹配、电流不兼容 |
| `指示灯测试` | `LAMP TEST` | ❌ 拒绝 | 中英文无公共单词、无连续字母匹配 |

#### 电流电压替换规则

当识别文本包含电流/电压数值时，自动替换映射表中的对应值：

```
识别: "630A 4 POLE MCCB"
映射: "800A 4 POLE MCCB" → line1="800A 4 POLE MCCB"
结果: line1="630A 4 POLE MCCB"（630A替换800A）
```



## 状态流转

```
uploaded → processing_slot_yolo → waiting_slot_review
         → processing_component_yolo → waiting_component_review
         → processing_export → completed
```

| 状态 | 说明 |
| ---- | ---- |
| `uploaded` | 文件已上传，等待处理 |
| `processing_slot_yolo` | YOLO 仓位检测中 |
| `waiting_slot_review` | 等待用户审核仓位 |
| `processing_component_yolo` | 元件识别中 |
| `waiting_component_review` | 等待用户审核元件 |
| `processing_export` | Excel 导出中 |
| `completed` | 处理完成 |

---

## 数据库

系统使用 PostgreSQL 数据库，所有业务表位于 `cabinet_extra` schema 下。连接配置通过环境变量传入（见下文"配置"章节）。

> **注意**：`DB_SCHEMA` 使用通用 SQL 语法（TEXT / INTEGER / REAL / SERIAL），以兼容 PostgreSQL 和 SQLite。实际 PostgreSQL 部署时，`init_db()` 会通过 `CREATE TABLE IF NOT EXISTS` 自动建表。

### 连接信息

| 项 | 值 |
| ---- | ---- |
| 主机 | `10.231.52.140` |
| 端口 | `15432` |
| 数据库名 | `FSLSystem_dev` |
| 用户名 | `FSL_user` |
| Schema | `cabinet_extra` |
| 权限 | SELECT / INSERT / UPDATE / DELETE |

### 表结构详解

> **注意**：以下为 PostgreSQL 数据库中的**真实表结构**（查询自 `information_schema`），类型和长度均为实际值。

#### 1. `cabinet_extra.jobs` — 任务表

存储每次图纸处理任务的核心信息，一个任务对应一份 PDF 图纸。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `job_id` | VARCHAR(64) | PRIMARY KEY | 任务 ID，格式 `job_YYYYMMDD_HHMMSS_xxxxxx` |
| `employee_id` | VARCHAR(128) | NOT NULL | 操作员 ID |
| `source_pdf_name` | VARCHAR(256) | NOT NULL | 原始 PDF 文件名 |
| `source_pdf_path` | VARCHAR(256) | NOT NULL | PDF 存储绝对路径 |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 创建时间 |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 更新时间 |
| `status` | VARCHAR(64) | NOT NULL | 任务状态（见"状态流转"） |
| `page_count` | INTEGER | NOT NULL | PDF 页数 |
| `manifest_path` | VARCHAR(256) | | 清单文件路径 |
| `slot_summary_path` | VARCHAR(256) | | 仓位审核摘要 JSON 路径 |
| `component_summary_path` | VARCHAR(256) | | 元件审核摘要 JSON 路径 |
| `ocr_summary_path` | VARCHAR(256) | | OCR 摘要 JSON 路径 |
| `excel_path` | VARCHAR(256) | | 导出 Excel 文件路径 |
| `preview_dpi` | INTEGER | NOT NULL | 预览图 DPI（默认 120） |
| `export_dpi` | INTEGER | NOT NULL | 导出图 DPI（默认 450） |
| `project_number` | VARCHAR(128) | | 项目编号 |
| `cabinet_name` | VARCHAR(128) | | 柜体名称 |

**索引**：`job_id` 主键索引。

**注意**：`pipeline_mode` 和 `error_message` 字段在实际数据库中**不存在**（已核实，表共 17 列）。代码（`orm.py`/`database.py`）已按远程库真实结构对齐，**不包含**这两列；运行时 mock/real 流水线模式由环境变量 `PIPELINE_MODE` / `config/config.yaml` 的 `app.pipeline_mode` 驱动（`ctx.pipeline_mode`），YOLO 模型不可用的降级信息改走日志输出。

#### 2. `cabinet_extra.rois` — ROI 标注表

存储每个任务每页的仓位区域（Region of Interest）标注信息，包括 YOLO 自动检测和人工标注的数据。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | SERIAL | PRIMARY KEY | 自增主键 |
| `job_id` | VARCHAR(64) | NOT NULL | 关联任务 ID |
| `page_index` | INTEGER | NOT NULL | 页码索引（0-based） |
| `roi_index` | INTEGER | NOT NULL | ROI 序号（页内唯一） |
| `label` | VARCHAR(32) | NOT NULL | 标签（如 `仓位1`、`仓位2`） |
| `x0` / `y0` / `x1` / `y1` | INTEGER | NOT NULL | 预览图坐标（像素） |
| `preview_w` / `preview_h` | INTEGER | NOT NULL | 预览图尺寸 |
| `pdf_x0` / `pdf_y0` / `pdf_x1` / `pdf_y1` | DOUBLE PRECISION | NOT NULL | PDF 坐标（双精度浮点） |
| `artifact_path` | VARCHAR(256) | | 仓位裁剪图路径 |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 创建时间 |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 更新时间 |

**唯一约束**：`UNIQUE(job_id, page_index, roi_index)` — 同一任务同一页的 ROI 序号唯一。

**索引**：`job_id` 普通索引。

#### 3. `cabinet_extra.job_logs` — 任务日志表

存储任务处理过程中的日志记录，用于追踪和调试。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | SERIAL | PRIMARY KEY | 自增主键 |
| `job_id` | VARCHAR(64) | NOT NULL | 关联任务 ID |
| `log_level` | VARCHAR(16) | NOT NULL | 日志级别（INFO/WARNING/ERROR） |
| `step_name` | VARCHAR(128) | NOT NULL | 步骤名称（如 `slot_yolo`、`component_detect`） |
| `message` | TEXT | NOT NULL | 日志消息 |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 记录时间 |

**索引**：`job_id` 普通索引（加速按任务查询日志）。

### 数据访问层

数据库访问通过 `backend/app/repositories/` 下的 Repository 模式封装，遵循严格分层：

```
Router（HTTP） → Service（业务逻辑） → Repository（纯数据库访问） → PostgreSQL
```

| Repository | 职责 |
| ---- | ---- |
| `job_repository.py` | 任务记录的创建、查询、更新（纯 CRUD） |
| `mapping_repository.py` | 元件映射表的增删改查与模糊搜索（纯 CRUD） |
| `roi_repository.py` | ROI 记录的查询、批量替换、单条更新（纯 CRUD） |

Repository 层**只负责数据库读写**，不含业务逻辑；PDF 解析、文件读写、坐标映射、状态流转等业务逻辑统一放在 `backend/app/services/` 下的 Service 层。Repository 函数统一接收 SQLAlchemy `Session` 参数（Session 注入），由 Service 层通过 `AppContext.session()` 创建后传入，不直接访问 `ctx`。

**元件映射表**存储在 PostgreSQL `cabinet_extra.component_mappings` 表，通过 `mapping_repository`（Session 注入）与 `component_mapping_service` 读写管理，并配合 Redis 缓存加速（见"Redis 缓存"章节）。

连接管理通过 `AppContext.session()` → SQLAlchemy Session 统一创建，Repository 层使用 SQLAlchemy ORM 访问数据库。

### 统一响应契约

业务端点（`/api/*`）统一返回 `{code, message, data}` 结构：`code` 为业务错误码（`0` 表示成功，非 0 对应 `core/response.py` 中的错误码分段，如 2xxx 参数错误、4xxx 资源错误），`message` 为提示信息，`data` 为业务数据。异常由 `core/exceptions.py` 的自定义异常抛出，前端通过 `src/utils/response.js` 的 unwrap 统一解包。

---

## 配置

### 环境变量

| 变量 | 说明 | 默认值 |
| ---- | ---- | ------ |
| `DB_HOST` | 数据库主机 | `10.231.52.140` |
| `DB_PORT` | 数据库端口 | `15432` |
| `DB_NAME` | 数据库名称 | `FSLSystem_dev` |
| `DB_USER` | 数据库用户名 | `FSL_user` |
| `DB_PASSWORD` | 数据库密码 | （空） |
| `DB_SSLMODE` | SSL 模式 | `disable` |
| `ARK_API_KEY` | 豆包 API 密钥 | （空） |
| `FORCE_CPU` | 强制使用 CPU | `0` |
| `PIPELINE_MODE` | 流水线模式（mock / real） | `real` |
| `REDIS_ENABLED` | 是否启用 Redis 缓存（设 `0`/`false`/`off`/`no` 可禁用） | `true` |
| `REDIS_HOST` | Redis 主机地址 | `127.0.0.1` |
| `REDIS_PORT` | Redis 端口 | `6379` |
| `REDIS_DB` | Redis 数据库编号 | `0` |
| `REDIS_PASSWORD` | Redis 密码（可选，默认无） | （空） |

### Redis 缓存

元件映射表（`cabinet_extra.component_mappings` 表）加载时使用 Redis 缓存加速（cache-aside 模式）。默认无需任何额外配置即可运行——本机存在 Redis 服务（`127.0.0.1:6379`，db0，无密码）即自动启用缓存；Redis 不可用时自动降级直连 PostgreSQL，不影响功能。

**缓存一致性策略**：

- **读缓存**：先读缓存，未命中时查询 PostgreSQL 并回填缓存
- **写后失效**：增/删/改操作在数据库提交成功后立即删除对应缓存键，保证数据一致
- **TTL 兜底**：缓存键 TTL 为 3600 秒，防止缓存长期不刷新导致数据不一致
- **自动降级**：Redis 连接不可用时自动降级为直连 PostgreSQL，功能不受影响

### 配置文件 `config/config.yaml`

```yaml
storage:
  root_dir: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/data/runtime_data"

models:
  slot_yolo: "models/slot_yolo/best.pt"
  component_yolo: "models/component_yolo/best.pt"

app:
  preview_dpi: 120
  export_dpi: 450

doubao:
  api_key: ""
  base_url: "https://ark.cn-beijing.volces.com/api/v3"
  timeout: 60

proxy:
  enabled: true
  http: "http://58.220.95.32:80"
```

**优先级**：环境变量 > YAML 配置。

### 前端代理说明

`frontend/vite.config.js`：

```js
export default defineConfig({
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8018',
        changeOrigin: true,
      },
    },
  },
})
```

所有 `/api/*` 请求经 Vite 代理转发到后端 `:8018`。

---

## 开发指南

### 后端代码规范

- 控制器统一返回 JSON，失败抛 `HTTPException`
- 所有函数 docstring 使用中文
- 数据库连接通过 `AppContext` 管理，不在路由层直接创建连接
- `pipeline_service.py` 的 `process_job_pipeline` 必须按状态分支处理，禁止重复进入已处理状态
- REPOSITORY 层只做数据访问，业务逻辑放 SERVICE 层
- 注释必须使用中文
- 生产环境保留必要的 `print()` 日志输出（使用 `flush=True`）

### 前端代码规范

- 业务 API 调用统一走 `src/api/index.js`，页面组件不直接写 axios
- 响应式数据 key 使用稳定 ID（如 `roi_id`），禁止使用数组索引
- 组件卸载时必须清理定时器（`searchTimeout`），防止内存泄漏
- 表格组件（`el-table`）必须添加 `v-loading` 状态和 empty slot 空状态提示
- 函数定义必须放在循环外部，禁止在 `for` 循环内重复定义函数
- 导入语句必须放在文件顶部
- 生产环境移除所有 `console.log`，仅保留必要的 `console.error`

### 调试技巧

| 场景 | 做法 |
| ---- | ---- |
| 后端日志 | 查看终端输出的 `[Doubao]` / `[detect_single_slot]` 等标签日志 |
| 接口调试 | <http://127.0.0.1:8018/docs> Swagger UI |
| 前端热更新 | Vite 默认 HMR |
| 数据库查询 | 通过 `cabinet_extra.jobs` / `cabinet_extra.rois` 表直接检查 |

---

## 常见问题

### Q1：前端启动后 API 请求 404？

确认 Vite 代理配置正确：`frontend/vite.config.js` 中 `/api` 指向 `http://localhost:8018`，且后端已启动。

### Q2：后端启动时报数据库连接错误？

检查 `.env` 文件中数据库配置是否正确。确保 PostgreSQL 服务已启动且网络可达。

### Q3：豆包 API 调用超时？

- 检查网络代理配置（`config/config.yaml` 中 `proxy` 段）
- 单仓位检测超时已设为 300s（5分钟），如仍超时可检查网络延迟

### Q4：YOLO 模型加载失败？

确认模型权重文件已放置在正确路径：
- `models/slot_yolo/best.pt` — 仓位检测模型
- `models/component_yolo/best.pt` — 元件检测模型

### Q5：Windows 下 import torch 报错？

需要安装 Intel MKL 运行时库：

```powershell
pip install mkl==2021.4.0
```

`backend/app/main.py` 会自动将 `.venv\Library\bin` 添加到 `PATH` 并调用 `os.add_dll_directory()`。

### Q6：保存标注时出现主键冲突？

系统已修复此问题：`replace_page_rois` 改为手动分配 ID（查询 `MAX(id)` 后递增），如果仍出现请重启后端服务。

---

## 变更记录

按日期**倒序**排列。

### 2026-08-05

- **LLM JSON 解析抽工具类**：将原 `doubao_api_service._extract_json_from_response` 的 10 行手写解析逻辑迁移至新模块 `backend/app/utils/llm_json_parser.py`（含 `parse_llm_json` / `try_parse_llm_json` / `LLMJSONParseError`）；补强容错：剥离 Markdown 代码块（` ```json ... ``` ` 与裸 ` ``` ` 两种）、去除 `//` 行注释和 `/* */` 块注释、修复末尾多余逗号、用括号配对定位首个完整 JSON 子串（支持 `{}` 与 `[]`）；`doubao_api_service` 改为委托调用，调用方代码与"失败返回 None"语义保持不变
- **L1/L2/L3 母线标识样式区分规则**：当映射表中同一母线标识存在多个样式变体（如 `L1（实心圆元件）` 与 `L1（空心圆元件）`），新增 Prompt + 后处理双重保证：① Prompt 层 `_build_style_disambiguation_rule` 自动检测映射表中的样式变体并动态追加"按图中样式选择完整键名"规则（单图/多图路径均生效）；② 后处理层 `_post_validate_matches` 新增规则 4 `_resolve_style_variant`，按 `matched_mapping_key` / `review_reason` / `specification` / `id_text` 中的样式关键词（实心/填充/solid/filled 与 空心/描边/hollow/open）挑选最匹配变体，无任何线索时默认首变体并 warning，找不到变体时退回裸键；③ `fill_mapping_details` 多候选前缀匹配改用 `_pick_style_candidate_from_list` 按样式挑选，避免盲目选首候选丢失样式区分
- **修复正则词边界 bug**：`_resolve_style_variant` 最初用 `\b` 匹配母线标识后缀边界，Python `re` 在 ASCII 与中文之间不构成词边界，导致 `L1空心圆` 这类键匹配失败；改用显式 lookahead `(?=[^A-Za-z0-9]|$)` 修复
- **修复 `fill_mapping_details` 多候选匹配回写 bug**：原代码多候选前缀匹配只更新局部变量 `matched_key`，未回写到 `comp["matched_mapping_key"]`，导致字段停留在原始裸键；新增 `comp["matched_mapping_key"] = best_candidate` 同步

### 2026-08-04

- **ORM 对齐远程库真实结构（Task 6 收尾）**：远程库 `cabinet_extra.jobs` 表共 17 列，**无** `pipeline_mode`/`error_message` 列（属主 postgres，应用用户无 DDL 权限）。按"不改数据库、改代码"原则，从 `models/orm.py` 与 `models/database.py` DB_SCHEMA 中**移除**这两列，同步清理 `to_dict()`/`contract_job_meta`/`pipeline_service` 中的对应读取；mock/real 模式改由 `ctx.pipeline_mode`（`PIPELINE_MODE` 环境变量 / config 驱动）判定，YOLO 不可用降级信息改走 `logger.warning`；删除临时探查脚本与 `sql/alter_jobs_add_columns.sql`。验证：`GET /api/jobs` 返回 200（107 条，响应无 pipeline_mode 键），`POST /api/jobs/{id}/process` 正确返回 404 NotFoundError（不再被 UndefinedColumn 500 掩盖）
- **架构重构收尾（Task 5）**：删除 `core/config.py`（约 90% 死代码，`resolve_config_path` 迁至 `app/utils/file_utils.py`）与 `core/utils.py`（纯 re-export shim，函数均已迁至 `app/utils/` 并按职责拆分）；`services/` 新增 `component_match.py`/`yolo_runners.py`/`excel_export.py`/`component_review.py`/`slot_detection.py`，`pipeline_service.py`/`job_service.py` 瘦身为核心编排；`repositories/` 新增 `mapping_repository.py`（Repository 统一 Session 注入）；`services/component_mapping_loader.py` 移至 `scripts/`；删除 4 个含硬编码密码的一次性脚本（check_db_schema/fix_all_paths/migrate_sqlite_to_pg/verify_migration），`scripts/` 现共 7 个脚本；业务端点统一 `{code, message, data}` 响应包装；前端新增 Pinia `jobStore`、`composables/useJobPolling.js`/`useCanvasAnnotation.js`、`utils/response.js`（unwrap）
- **代码清理**：删除死文件（`models/schemas.py`、`models/__init__.py`、`schemas/job_schema.py`、`fusion_ocr/direct_name.py`、`fusion_ocr/excel_writer.py`、`fusion_ocr/hard_case_exporter.py`）；删除 `dedup.py` 中 3 个未使用的元件去重函数（~100 行）；清理 `fusion_ocr/__init__.py`、`schemas/__init__.py` 中的失效导出；删除无引用的 `config.mock.yaml`、`pip_config.ini`、过时的 `PROJECT_STRUCTURE.md`；精简 `scripts/` 目录（保留每类最新版本，删除重复/硬编码密码的一次性脚本）
- **后处理校验**：`doubao_api_service` 新增 `_post_validate_matches`，防止单字符元件（如 `1`）被错误匹配到多字符标签（如 `L1`）；prompt 新增规则 19/20 加强精确匹配约束
- **元件审核索引修复**：`ComponentReviewView` 编辑/删除按钮改用原始数组索引 `_origIdx`，修复过滤后索引错位导致编辑到错误元件的问题
- **未匹配元件剔除**：`save_component_review` 在后端源头剔除 `review_reason` 含"未匹配到"的元件，确保不写入 corrected_component_summary.json 和 Excel

### 2026-08-03

- **18:30** — 代码清理：删除 pipeline_service.py 中 4 个死函数（~260 行），映射匹配逻辑已统一迁移至 `fill_mapping_details`
- **18:00** — 映射匹配逻辑重构：流水线与单仓位后处理对齐（移除 pipeline 中冗余的 `_validate_llm_mapping_match`/`_find_best_mapping_match` 二次匹配，统一由 `fill_mapping_details` 处理）；新增多层回退匹配（id_text/spec 精确优先、review_reason 正则提取、追加 FOR 回退）；`slot_annotation` 字段贯通全链路输出
- **17:00** — 映射匹配诊断日志：`fill_mapping_details` 未匹配分支新增详细日志（输出 matched_mapping_key/spec/id_text/line_name/review_reason）
- **16:30** — 流水线后处理清理：移除 pipeline 中冗余的映射匹配逻辑（`_validate_llm_mapping_match`/`_find_best_mapping_match`），统一由 `fill_mapping_details` 处理
- **16:30** — 修复流水线批量检测（`run_real_component_pipeline`）中 `1`/`2`/`3`/`4`/`T` 等单字符映射键无法填充的问题：`_validate_llm_mapping_match()` 新增"短标识键直接匹配"规则（≤3 字符键在映射表中存在即通过，与 `fill_mapping_details` 一致）；`_find_best_mapping_match()` 支持识别文本整体等于短键时的匹配；同时修复精确字段加分（+8/+6）被错误加给所有映射键的缺陷（改为仅当映射键本身与 id_text/specification 完全一致时加分），避免模糊匹配把普通元件误判为 `1`/`ACB ON`
- **12:30** — 仓号校正规则：`_correct_slot_code()` 修正 LLM 数字/字母混淆（数字位 `I→1`，字母位 `0→O`、`1→I`，自动补 `#`，支持 3/4 字符如 `#3O`、`#12A`）；修复 `fill_mapping_details` 强制清空 `top_right_corner` 导致线路号丢失的问题
- **12:00** — 元件检测上下文规则增强（Doubao/minimax prompt + 后端兜底）：① 仓号优先取元件正下方'#数字+字母'文本，否则用仓位右下角仓号；② 仓位存在"三角形内嵌字母R"符号时，该仓位所有元件审核备注追加'白底红字'（slot 级 `slot_annotation` 字段）；③ specification 精简为[电流][极数][类型][FOR/FROM]，去除 D.O.T./括号/SECTION/SET AT 等描述（`_simplify_specification()`）；④ 线路名（前端原"右上角"）取仓位正上方/正下方中间的字母+数字组合（如 T3GN5、DB-LG-AC-A3、P18N2、E9）。不引入 OCR
- **11:50** — 映射表数据整理：59 条 line2 为空的映射项，将 line3 内容上移至 line2、line3 置空
- **11:45** — 重建 100A/100V 系列映射项 48 条：text_info = `100A DP ACB FOR 100A`（含末尾数值）、line1 同 text_info、line2 = 中文释义（如 `100A 二極空氣斷路器供`），删除旧格式（不带末尾数值）48 条
- **11:15** — 映射表并发丢项修复：create/update/delete 加线程锁 + 跨进程文件锁（msvcrt/fcntl），保存改为原子写入（临时文件 + os.replace），并恢复被并发覆盖丢失的 13 项（630A MCCB、DPA、CDG31、CDG11、6TPFC、RELEASE、BYPASS、1000A TPN D.O.T. ACB 等）
- **09:00** — 重复自动检测修复：`ComponentReviewView` 检测完成后同步 `setComponentData` 缓存，`loadComponentData` 缓存为空时强制从后端刷新，避免从结果页返回时命中空缓存而重复触发元件检测
- **08:50** — 恢复 `backend/app/modules/fusion_ocr` 模块（eab25d1 误删，导致 slot 去重/OCR/mock 服务 `ModuleNotFoundError`），删除误带回的无引用 verify_slots 模块
- **08:40** — 上传 PDF 失败修复：`job_service.create_job` 与 repository 层 `create_job` 同名遮蔽，改为别名 `repo_create_job` 导入
- **08:30** — Doubao 元件检测并发优化：单次 API 调用最多 4 张图（`extract_components_multi_slot`），并行线程 4 个，图片不够按实际数量

---

### 2026-07-31

- **20:00** — 文档完善：README 新增"数据库"章节（jobs/rois/job_logs 三表完整字段说明），目录树补充 core/modules/services 下所有文件
- **19:30** — 局域网访问：`vite.config.js` 添加 `host: '0.0.0.0'`，前端 dev server 支持同 IP 段设备访问
- **19:00** — 短标识符匹配修复：`fill_mapping_details` 新增前缀匹配逻辑，解决 L1/L2/L3 等短标识符元件无法匹配映射表的问题

---

### 2026-07-30

- **19:00** — 代码审查修复：`ComponentReviewView` 修复 `onSlotImageLoad` 宽高计算错误、局部变量遮蔽 ref、`searchTimeout` 内存泄漏、`confirmAndExport` 传参不一致，提取 `BATCH_SIZE` 常量
- **18:30** — 后端并行检测优化：`detect_multiple_slots` 使用 `ThreadPoolExecutor` + `run_in_executor` 实现真正并行（同步 API 调用放入线程池），导入语句移至文件顶部
- **18:00** — 首次自动触发逻辑修复：新增 `hasAnyComponentData()` 检查元件数据是否存在，避免非首次进入时重复触发批量检测
- **17:00** — 批量元件检测：支持全选/多选仓位批量检测，前端逐批请求实时更新 UI，每批 8 个仓位
- **16:00** — 历史任务页面 UI 优化：操作列三按钮并列一行，状态筛选框宽度调整
- **15:00** — 元件审核状态修复：`save_component_review` 接口 UPDATE 语句增加 `status = 'completed'` 更新
- **14:00** — 批次大小配置：`component_batch_size` 从 4 改为 8

---

### 2026-07-29

- **18:30** — 删除智能填充功能：`smart_fill_unmatched_components` 方法及所有调用已完全移除。未匹配映射表的元件不再调用智能填充 API，直接保留原始识别结果（未匹配到的元件不会在前端展示，智能填充无实际意义）
- **18:00** — 非元件标识过滤优化：在 `fill_mapping_details` 中对四个文字字段全空的元件标记为"非元件标识"，前端 `ComponentReviewView` 过滤不展示
- **17:30** — 数据库自增 ID 修复：`replace_page_rois` 改为手动分配 ID（查询 `MAX(id)` + 递增），解决 SERIAL 序列不同步导致的主键冲突（`psycopg2.errors.UniqueViolation`）
- **17:00** — 前端超时修复：`detectSlot` API 接口超时从 60s 延长至 300s（5分钟），解决豆包视觉模型检测耗时导致的 `timeout of 60000ms exceeded` 错误
- **16:00** — 元件审核备注优化：匹配成功时显示原始识别文字和匹配项（格式：`已在元件映射表中找到匹配（识别文字：L.T.，匹配：LAMP TEST）`）
- **15:30** — 模糊匹配规则调整：连续匹配字符数从 3 个改为 2 个（`_has_consecutive_match` 和 `_has_chinese_consecutive` 的默认 `min_len` 改为 2）
- **15:00** — Prompt 优化：新增规则防止被矩形包围的 'A' 和 'V' 被误识别为电流表和电压表
- **14:00** — 标注功能简化：移除标注类型下拉框，所有标注统一使用 `Component` 类型
- **13:00** — 坐标修改按钮移除：删除 `SlotReviewView` 中的"修改坐标"按钮及相关模态框和逻辑
- **12:00** — 代码审查修复：删除所有 `console.log` 调试语句（前端三个主要视图组件），合并重复的 `deleteAnnotation` 函数，移除未使用的导入
- **11:00** — 映射管理入口调整：`App.vue` 中"映射管理"移至顶栏按钮，不再放在下拉菜单中
- **10:00** — UI 优化：`ComponentReviewView` 空状态提示改为"正在调用LLM进行检测，请稍后......"，移除"跳过并查看结果"按钮

---

## 许可证

MIT License
