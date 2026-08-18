# UI ROI Extraction System

> 基于 YOLO + Doubao Seed 2.0 Mini 视觉模型的电气设备 UI 区域提取系统，用于从电气设备图纸中自动识别和提取仓位信息及元件参数。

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

UI ROI Extraction System 是把电气设备图纸人工识图流程迁移到 Web 的一站式平台。通过 FastAPI 后端 + Vue 3 前端，向工程师提供：

- 在浏览器中上传 PDF 图纸并自动预处理（转 PNG / 逐页预览）
- YOLO 自动检测仓位区域（Slot Detection），支持人工标注补充
- 豆包 Seed 2.0 Mini 视觉模型识别仓位内电气元件（断路器、隔离开关、指示灯等）
- 元件映射表自动匹配 line1-line4 参数（精确匹配 + 模糊匹配 + 电流/电压数值替换）
- 人工审核与修正（仓位标注、元件确认、风格标注）
- Excel 导出完整的元件参数表
- 顶部消息中心实时跟踪上传 / 检测 / 导出任务的处理状态（含 MQ 异步元件检测轮询）

**核心目标**：围绕电气图纸仓位与元件的全生命周期管理，提供自动化的仓位识别、元件参数提取、人工复核与 Excel 导出能力，帮助工程师高效完成图纸元件参数表的整理，降低人工识图成本与识别错误率。

---

## 核心功能

| 模块 | 功能说明 | 关键接口 |
| ---- | -------- | -------- |
| 任务管理 | 创建任务、上传 PDF、查询任务列表与状态 | `POST /api/jobs` / `GET /api/jobs` |
| PDF 处理 | 上传 PDF 后自动转 PNG，逐页预览 | `POST /api/jobs/{job_id}/upload` |
| 仓位检测 | YOLO 模型自动检测电气图纸中的仓位区域（ROI） | `POST /api/jobs/{job_id}/process` |
| 仓位标注 | 手动绘制 ROI 标注框，支持撤销/恢复、快捷键操作 | `POST /api/jobs/{job_id}/pages/{page_index}/rois` |
| 仓位审核 | 审核 YOLO 检测结果，支持手动新增/删除仓位 | `GET/POST /api/jobs/{job_id}/slot-review` |
| 元件识别 | 豆包视觉模型识别仓位内元件，返回 specification/line_name/id_text/style。**单仓位检测固定走同步路径，不经 MQ**；批量检测在 MQ 启用时走异步路径 | `POST /api/jobs/{job_id}/detect-slot` |
| 元件映射 | 根据识别结果自动匹配元件映射表，填充 line1-line4（支持模糊匹配） | — |
| 元件审核 | 人工审核元件识别结果，确认或修正识别信息 | `GET/POST /api/jobs/{job_id}/component-review` |
| Excel 导出 | 将审核完成的元件参数表导出为 Excel | `POST /api/jobs/{job_id}/process`（导出阶段） |
| 映射管理 | 在线查看和管理元件映射表（文字信息 → line1-line4） | `GET/POST/PUT/DELETE /api/component-mapping` |
| 批次元件检测 | 批量并行检测（线程池），大幅缩短大图纸耗时 | `POST /api/jobs/{job_id}/detect-slots` |
| MQ 异步元件检测 | HTTP 入队 + 独立 consumer 进程消费，长任务不阻塞 HTTP，支持水平扩展（可选） | `GET /api/jobs/{job_id}/detect-tasks/{task_id}` |
| 持久化聚合 | 元件/仓位/检测任务入库 PostgreSQL，支持跨任务 SQL 聚合 | `cabinet_extra.component_detections` / `slot_detections` / `component_detection_tasks` |

### 模块完成度

| 模块 | 状态 | 说明 |
| ---- | ---- | ---- |
| 任务管理 | ✅ ready | 创建 / 列表 / 状态查询 |
| PDF 处理 | ✅ ready | 上传 / 转 PNG / 逐页预览 |
| 仓位检测 (YOLO) | ✅ ready | 自动检测 + 人工标注补充 |
| 仓位审核 | ✅ ready | 新增 / 删除 / 确认 / 决策落库 |
| 元件识别 (Doubao) | ✅ ready | 豆包 Seed 2.0 Mini 视觉模型 |
| 元件映射匹配 | ✅ ready | 精确匹配 + 模糊匹配 + 样式变体区分 |
| 元件审核 | ✅ ready | 确认 / 修正 / 过滤非元件 / 风格标注 |
| Excel 导出 | ✅ ready | 按任务导出完整元件参数表 |
| 映射管理 | ✅ ready | 在线增删改查映射条目 |
| 明细持久化 | ✅ ready | 元件/仓位/检测任务入库 PostgreSQL（2026-08-06 迁库 + MQ 异步化） |
| MQ 异步检测 | ✅ ready（可选，仅批次） | `MQ_ENABLED=true` 启用，单仓位检测仍走同步路径 |

---

## 技术栈

### 后端

| 组件 | 用途 |
| ---- | ---- |
| **FastAPI** | 高性能异步 Web 框架 |
| **Python 3.10+** | 后端语言 |
| **YOLOv8 (Ultralytics)** | 仓位区域目标检测 |
| **Doubao Seed 2.0 Mini (`doubao-seed-2-0-mini-260215`)** | 大模型元件识别（OpenAI 兼容接口） |
| **PaddleOCR** | 仓位内文字识别（融合 OCR 模块） |
| **PostgreSQL + SQLAlchemy 2.x** | 数据持久化 |
| **psycopg2** | 原生 SQL 操作（repository 层 ON CONFLICT 幂等） |
| **openpyxl** | Excel 生成与导出 |
| **PyMuPDF (fitz)** | PDF 转 PNG 处理 |
| **Redis (cache-aside)** | 元件映射表缓存 |
| **uvicorn** | ASGI 服务器 |
| **httpx + OpenAI SDK** | 豆包 API 调用（含代理与 300s 超时） |

### 前端

| 组件 | 用途 |
| ---- | ---- |
| **Vue 3** | UI 框架（Composition API） |
| **Vite 5** | 开发与构建工具 |
| **Vue Router 4** | 路由管理（7 个视图） |
| **Pinia** | 状态管理（jobStore） |
| **Element Plus** | UI 组件库 |
| **Axios** | HTTP 客户端 |

### 数据存储

- **PostgreSQL** — 业务数据持久化（`cabinet_extra` schema 下 6 张表：jobs、rois、job_logs、component_mappings、component_detections、slot_detections）
- **Redis** — 元件映射表缓存（cache-aside，不可用时自动降级直连 PostgreSQL）
- **本地文件系统** — 上传 PDF、转 PNG 图片、运行时数据（`data/runtime_data/` 或自定义 `STORAGE_ROOT_DIR`）
- **YOLO 模型权重** — 本地文件（`models/slot_yolo/`、`models/component_yolo/`）

---

## 架构与目录

### 分层

```
                              Browser
                                 │  /api/*
                                 ▼
              ┌───────────────────────────────────────┐
              │  Vite Dev (开发)  /  Nginx (生产)     │
              │  反向代理 + 负载均衡器                 │
              │  upstream: :8018 / :8019 / :8020     │
              │  Vite: 自定义中间件多端口轮询         │
              │  Nginx: max_fails=3 fail_timeout=10s  │
              └───────────────────────────────────────┘
                                 │
                                 ▼
        ┌──────────────┬──────────────┬──────────────┐
        │  uvicorn     │  uvicorn     │  uvicorn     │
        │  FastAPI     │  FastAPI     │  FastAPI     │
        │   :8018      │   :8019      │   :8020      │
        │  (Router → Service → Repository)            │
        │     │         │                             │
        │     │         ├──► YOLO (仓位检测)          │
        │     │         ├──► Doubao API (元件识别)    │
        │     │         └──► PaddleOCR (仓位 OCR)     │
        └──────────────┴──────────────┴──────────────┘
                                 │
                                 ▼
   PostgreSQL (cabinet_extra.{jobs,rois,job_logs,
               component_mappings,component_detections,slot_detections})
   本地文件系统 (data/runtime_data/)
```

### 目录树

```
ui-extract-roi-3/
├── backend/                              # FastAPI 后端服务（端口 8018）
│   ├── app/
│   │   ├── core/                         # 核心模块
│   │   │   ├── context.py                # 运行时上下文（AppContext + 路径/元数据工具）
│   │   │   ├── db.py                     # 数据库连接管理器（SQLAlchemy + psycopg2）
│   │   │   ├── exceptions.py             # 自定义异常类
│   │   │   ├── logger.py                 # 日志配置（SafeTimedRotatingFileHandler）
│   │   │   ├── redis_client.py           # Redis 客户端创建（懒加载降级）
│   │   │   └── response.py               # 统一响应格式（{code, message, data}）
│   │   ├── models/
│   │   │   ├── database.py              # 数据库表定义 DDL + schema 版本常量
│   │   │   └── orm.py                   # SQLAlchemy ORM 模型（6 张表）
│   │   ├── modules/                      # 业务模块
│   │   │   └── fusion_ocr/               # OCR 融合模块
│   │   │       ├── component_name.py    # 元件命名辅助
│   │   │       ├── context_binding.py    # PaddleOCR 上下文绑定
│   │   │       ├── dedup.py              # 仓位检测结果去重
│   │   │       ├── ocr_runner.py         # OCR 执行器
│   │   │       └── router.py             # 模块路由
│   │   ├── repositories/                 # 数据访问层（Session 注入，纯 CRUD）
│   │   │   ├── job_repository.py         # 任务 CRUD
│   │   │   ├── mapping_repository.py     # 元件映射表 CRUD
│   │   │   ├── roi_repository.py         # ROI CRUD
│   │   │   ├── component_detection_repository.py  # 元件检测明细 CRUD
│   │   │   └── slot_detection_repository.py       # 仓位检测明细 CRUD
│   │   ├── routers/                      # API 路由层
│   │   │   ├── jobs.py                   # 任务/审核/检测/导出接口
│   │   │   ├── rois.py                   # 标注/预览/产物接口
│   │   │   ├── component_mapping.py      # 映射表管理接口
│   │   │   └── health.py                 # 健康检查
│   │   ├── schemas/                      # Pydantic 请求/响应模型
│   │   │   └── mapping_schema.py         # 映射表模型
│   │   ├── services/                     # 业务服务层
│   │   │   ├── pipeline_service.py       # 流水线核心编排（状态机/OCR 流程）
│   │   │   ├── slot_detection.py         # 仓位检测 + 元件识别（run_real_component_pipeline）
│   │   │   ├── job_service.py            # 任务核心编排（CRUD/视图组装）
│   │   │   ├── roi_service.py            # ROI 标注 + 仓位审核
│   │   │   ├── component_match.py        # 公共匹配模块（文本规范化/映射匹配/任务产物读取）
│   │   │   ├── component_review.py       # 元件审核数据组装/保存
│   │   │   ├── component_mapping_service.py # 映射表读写服务
│   │   │   ├── doubao_api_service.py     # 豆包 API 调用 + 映射匹配
│   │   │   ├── excel_export.py           # Excel 导出
│   │   │   ├── yolo_runners.py           # YOLO 模型加载与推理
│   │   │   └── mock_data_service.py      # Mock 数据服务
│   │   ├── utils/                        # 工具函数
│   │   │   ├── excel_utils.py            # Excel 写入工具
│   │   │   ├── file_utils.py             # 文件读写工具
│   │   │   ├── llm_json_parser.py        # LLM 文本响应 JSON 解析（容错）
│   │   │   ├── string_utils.py           # 字符串工具
│   │   │   └── time_utils.py             # 时间工具
│   │   └── main.py                       # 应用入口 + Swagger + CORS + 中间件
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
│   └── 元件映射表.md                      # 元件映射表（已迁入 PostgreSQL）
├── docs/                                 # 数据库迁移与流程文档
│   ├── DB_MIGRATION_component_detections.md
│   ├── DB_MIGRATION_slot_detections.md
│   └── 识别与填充流程说明.md
├── scripts/                              # 运维脚本
│   └── backfill_component_detections.py   # 从 JSON 回填 DB（修复 detection_id 跨 job 冲突）
├── sql/
│   └── component_mappings.sql            # 元件映射表建表与初始化数据（127 条）
├── .env.example                          # 环境变量示例
├── .gitignore                            # Git 忽略规则
├── Dockerfile                            # 后端镜像
├── Dockerfile.frontend                   # 前端镜像（含 Nginx 反代）
├── docker-compose.yml                    # 完整编排（backend + frontend + redis）
├── restart_services.bat                  # Windows 一键启动（backend + consumer + frontend）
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

### 2. 准备配置文件

复制环境变量示例并按需修改：

```powershell
Copy-Item .env.example .env
```

按需修改 `.env` 中的数据库连接、Redis、存储路径等。`config/config.yaml` 中需配置豆包 API Key 与模型路径（参见"配置"章节）。

### 3. 启动后端

**推荐方式（一键启动 3 个后端 + MQ consumer + 前端）**：

```powershell
# Windows（推荐）
.\restart_services.bat
```

脚本会启动 `:8018` / `:8019` / `:8020` 三个 uvicorn 实例，由前端 Vite 中间件做负载均衡（含失败冷却），并独立启动 MQ consumer 进程（若启用）。详见「前端代理与负载均衡」章节。

**手动启动单个后端**：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate          # Windows
# source .venv/bin/activate       # Linux / macOS

pip install -r requirements.txt

# ⚠️ 不要加 --reload：reload 模式下 uvicorn watchdog 会监控 backend/app/ 下的文件改动，
# 一旦代码变更会自动重启进程树,会连带把独立运行的 MQ consumer 进程误杀,
# 导致 RabbitMQ 队列里的元件检测任务只进不出、一直堆积。
# 开发时改完代码请手动重启 uvicorn(见"开发指南"小节)。
uvicorn app.main:app --host 0.0.0.0 --port 8018
```

启动成功后可访问：

| 入口 | URL |
| ---- | --- |
| API 根路径 | <http://127.0.0.1:8018> |
| Swagger UI | <http://127.0.0.1:8018/docs> |
| 健康检查 | <http://127.0.0.1:8018/api/health> |

### 4. 启动前端

另开终端：

```powershell
cd frontend
npm install
npm run dev
```

前端访问：<http://127.0.0.1:3000/>

> **局域网访问**：前端 dev server 已配置 `host: 0.0.0.0`，后端 uvicorn 也使用 `--host 0.0.0.0`，因此同一局域网内的其他设备可通过 `http://<本机IP>:3000` 访问前端、`http://<本机IP>:8018/docs` 访问后端 Swagger。

### 5. 验证

浏览器打开前端地址，看到上传页面即表示系统正常运行。打开 DevTools → Network，所有 `/api/*` 请求应自动代理到后端 `:8018` 上。

---

## API 接口

### 任务与处理

| 方法 | 路径 | 描述 |
| ---- | ---- | ---- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/jobs` | 获取任务列表（支持 employee_id / status / start_date / end_date 过滤） |
| POST | `/api/jobs` | 创建新任务（multipart：`employee_id`、`project_number`、`cabinet_name`、`pdf_file`） |
| GET | `/api/jobs/{job_id}` | 获取任务详情 |
| POST | `/api/jobs/{job_id}/upload` | 上传 PDF 文件 |
| POST | `/api/jobs/{job_id}/process` | 启动处理流水线（YOLO + 元件识别 + Excel 导出） |

### 预览与标注

| 方法 | 路径 | 描述 |
| ---- | ---- | ---- |
| GET | `/api/jobs/{job_id}/pages/{page_index}/preview` | 获取页面预览图 |
| GET | `/api/jobs/{job_id}/pages/{page_index}/rois` | 获取页面 ROI 列表 |
| POST | `/api/jobs/{job_id}/pages/{page_index}/rois` | 保存页面 ROI 列表 |
| GET | `/api/jobs/{job_id}/rotation` | 获取标注旋转角度（0-3） |
| PUT | `/api/jobs/{job_id}/rotation` | 保存标注旋转角度 |

### 审核与检测

| 方法 | 路径 | 描述 |
| ---- | ---- | ---- |
| GET | `/api/jobs/{job_id}/slot-review` | 获取仓位审核数据（含决策） |
| POST | `/api/jobs/{job_id}/slot-review` | 保存仓位审核结果（含决策汇总） |
| GET | `/api/jobs/{job_id}/slot-result` | 获取仓位检测历史数据 |
| GET | `/api/jobs/{job_id}/component-review` | 获取元件审核数据 |
| POST | `/api/jobs/{job_id}/component-review` | 保存元件审核结果（DB + JSON 双写） |
| GET | `/api/jobs/{job_id}/component-result` | 获取元件检测历史数据 |
| POST | `/api/jobs/{job_id}/detect-slot` | 单仓位元件检测（固定走同步路径，**不走 MQ**，直接返回检测结果） |
| POST | `/api/jobs/{job_id}/detect-slots` | 批次元件检测（MQ 启用时返回 `task_id` 数组，否则返回同步结果） |
| GET | `/api/jobs/{job_id}/detect-tasks/{task_id}` | 查询 MQ 元件检测任务状态（轮询使用） |
| POST | `/api/jobs/{job_id}/detect-tasks/{task_id}/cancel` | 取消 MQ 元件检测任务（已进入 succeeded/failed 则直接返回当前状态） |
| GET | `/api/jobs/{job_id}/result` | 获取任务结果（所有产物） |

### 产物与映射

| 方法 | 路径 | 描述 |
| ---- | ---- | ---- |
| GET | `/api/jobs/{job_id}/artifacts/{artifact_type}/{filename}` | 获取产物文件（按类型/文件名） |
| GET | `/api/jobs/{job_id}/artifacts/{artifact_path:path}` | 获取产物文件（按路径） |
| GET | `/api/component-mapping` | 获取映射表列表（支持 keyword 搜索） |
| POST | `/api/component-mapping` | 新增映射项 |
| PUT | `/api/component-mapping/{item_id}` | 更新映射项 |
| DELETE | `/api/component-mapping/{item_id}` | 删除映射项 |

### 自文档化入口

| 路径 | 说明 | 可用性 |
| ---- | ---- | ---- |
| `/docs` | Swagger UI（交互式 API 调试） | `APP_ENV=development` 默认开启；`production` 默认关闭，需 `SWAGGER_ENABLED=true` 开启 |
| `/redoc` | ReDoc（只读 API 文档） | 同 `/docs` |
| `/openapi.json` | OpenAPI Schema JSON | 始终可用（用于代码生成/外部探测） |

---

## 环境区分

应用通过 `APP_ENV` 环境变量区分运行环境，影响 CORS、日志、Swagger 暴露等行为。

| 取值 | 行为 |
| ---- | ---- |
| `development`（默认） | Swagger UI 暴露（`/docs`、`/redoc`）；CORS 放行 `*`；日志可设 `LOG_LEVEL=DEBUG`；启动打印完整配置 |
| `production` | Swagger 默认关闭；CORS 使用 `CORS_ALLOWED_ORIGINS` 白名单；`LOG_LEVEL=DEBUG` 自动降级为 INFO 并 warning；启动不打印密码等敏感信息 |

配置示例见 `.env.example`。

---

## 元件映射表

元件映射表（已迁入 PostgreSQL `cabinet_extra.component_mappings` 表，共 **127 条**定义，原始数据源为 `config/元件映射表.md`）。映射表格式（`特征` 字段已按需求移除）：

| 字段 | 类型 | 说明 | 示例 |
| ---- | ---- | ---- | ---- |
| `id` | INTEGER | 主键 | — |
| `text_info` | VARCHAR(256) UNIQUE | 元件标识 | `800A TPN D.O.T. MCCB` |
| `line1` | VARCHAR(256) | 英文名称 | `800A TPN D.O.T. MCCB` |
| `line2` | VARCHAR(256) | 补充英文信息 | `3 POLE` |
| `line3` | VARCHAR(256) | 中文名称 | `800A TPN D.O.T. MCCB` |
| `line4` | VARCHAR(256) | 补充中文信息 | — |
| `created_at` | TIMESTAMPTZ | 创建时间 | — |
| `updated_at` | TIMESTAMPTZ | 更新时间 | — |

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

#### 样式变体区分（L1/L2/L3 母线标识等）

当映射表中同一母线标识存在多个样式变体（如 `L1（实心圆元件）` 与 `L1（空心圆元件）`），新增 Prompt + 后处理双重保证：

- **Prompt 层** `_build_style_disambiguation_rule` 自动检测映射表中的样式变体并动态追加"按图中样式选择完整键名"规则（单图/多图路径均生效）
- **后处理层** `_post_validate_matches` 新增规则 4 `_resolve_style_variant`，按 `matched_mapping_key` / `review_reason` / `specification` / `id_text` 中的样式关键词（实心/填充/solid/filled 与 空心/描边/hollow/open）挑选最匹配变体，无任何线索时默认首变体并 warning，找不到变体时退回裸键
- **`fill_mapping_details` 多候选前缀匹配**改用 `_pick_style_candidate_from_list` 按样式挑选，避免盲目选首候选丢失样式区分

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

---

## 状态流转

```
uploaded → processing_slot_yolo → waiting_slot_review
         → processing_component_yolo → waiting_component_review
         → processing_export → completed
```

可选中间状态（来自 `JOB_STATUS_OPTIONS`）：`annotating`、`queued`、`pending_slot_detection`、`processing_ocr`、`detect_queued`（MQ 路径下入队后）、`processing_excel`、`failed`。

| 状态 | 说明 |
| ---- | ---- |
| `uploaded` | 文件已上传，等待处理 |
| `processing_slot_yolo` | YOLO 仓位检测中 |
| `waiting_slot_review` | 等待用户审核仓位 |
| `processing_component_yolo` | 元件识别中 |
| `waiting_component_review` | 等待用户审核元件 |
| `processing_export` | Excel 导出中 |
| `completed` | 处理完成 |
| `failed` | 处理失败 |

---

## MQ 异步元件检测（可选）

元件检测（单仓 `POST /api/jobs/{id}/detect-slot` 与批次 `POST /api/jobs/{id}/detect-slots`）默认走同步路径（`ThreadPoolExecutor` 直接调豆包 API）。当启用 RabbitMQ 后，HTTP 只负责入队并立即返回 `task_id`，由独立的 worker 进程消费消息执行元件检测，实现：

- HTTP 请求不再被豆包 5 分钟 API 调用阻塞
- worker 进程可水平扩展（MQ 自带 round-robin 分配）
- 任务状态/结果/错误持久化到 `cabinet_extra.component_detection_tasks` 表

### 架构

```
HTTP /api/jobs/{id}/detect-slot(s)
  └─► 写 DB component_detection_tasks (status='queued')
        └─► publish 到 component.detect.queue
              └─► ComponentDetectConsumer(consumer_main.py)
                    ├─► mark_running
                    ├─► detect_one_slot → 调豆包 API
                    ├─► 写 component_detections(bulk_upsert 幂等)
                    └─► mark_succeeded / mark_failed
```

### 配置（`.env`）

| 变量 | 默认值 | 说明 |
| ---- | ------ | ---- |
| `MQ_ENABLED` | `false` | 开关。`false` 走同步路径；`true` 走异步路径 |
| `MQ_HOST` / `MQ_PORT` | `127.0.0.1` / `5672` | RabbitMQ 地址 |
| `MQ_USER` / `MQ_PASSWORD` / `MQ_VHOST` | `guest` / `guest` / `/` | 凭证 |
| `MQ_QUEUE_COMPONENT_DETECT` | `component.detect.queue` | 元件检测队列 |
| `MQ_PREFETCH_COUNT` | `4` | 单 consumer 预取消息数 |
| `MQ_RECONNECT_MAX_ATTEMPTS` / `MQ_RECONNECT_INTERVAL_SEC` | `5` / `5` | 断连重连策略 |

### 启动 consumer

启用 RabbitMQ 后需要单独跑 consumer 进程（与 uvicorn 主进程独立）。

**推荐：一键脚本（同时启动 backend + consumer + frontend）**

```powershell
# Windows（推荐）
.\restart_services.bat
```

**手动启动（仅 consumer）**

```powershell
# Windows / Linux / macOS
cd backend
python -m app.consumer_main
```

### 任务状态机

`component_detection_tasks.status` 取值：`queued` → `running` → `succeeded` / `failed` / `cancelled`。

- 前端拿到 `task_id` 后，按 `useJobPolling` 节奏（默认 1.8s）轮询 `GET /api/jobs/{id}/detect-tasks/{task_id}`
- 所有任务结束后调用 `GET /api/jobs/{id}/component-review` 拉取最新数据

### 幂等与重试

MQ 元件检测链路共三层幂等保障：

| 层级 | 机制 | 失效后果 |
|---|---|---|
| 任务表 `component_detection_tasks` | `INSERT ... ON CONFLICT (task_id) DO NOTHING` | producer 重复 publish 同 task_id → DB 吸收 |
| 明细表 `component_detections` | `INSERT ... ON CONFLICT (detection_id) DO UPDATE` | consumer redelivery 同 task_id → 业务幂等 |
| broker | queue durable + message persistent + publisher_confirms | RabbitMQ 重启不丢消息 |

**Redelivery 短路**：`mq_consumer._handle_one` 在收到消息时先查 DB，若 `status` 已是 `succeeded/failed`，直接 ACK 返回，不再调豆包 API（杜绝因 ack 丢失引发的"已 succeeded 还重跑 detect"）。

**Producer 重试**：`mq_producer._publish_with_retry` 用指数退避（1s/4s/16s）重试 publish，最多 3 次，连续失败后抛 `RuntimeError` 走 HTTP 同步回退。

**失败消息 → DLQ**：consumer 处理失败时改为 `message.nack(requeue=False)`，RabbitMQ 自动路由到 `component.detect.queue.dlq`，运维可人工 requeue 或丢弃（同时 DB 状态写 `failed` 保留审计）。

**补偿 Worker**：`scripts/compensation_worker.py` 独立进程，周期性扫描 `status='queued'` 且 `queued_at < now - 600s` 的任务，重新 publish。`replay_count >= 3` 时改 `failed` 并 error_message 追加 `replay exhausted`，避免无限重发。

**detection_id 后端确定性生成**：`build_detection_id(slot_id, idx, job_id)` 统一输出 `{job_id}_{slot_id}_det_{idx:03d}`，不再消费 LLM 返回的 detection_id（LLM 输出不稳定会破坏幂等）。**job_id 必须传入**：`component_detections.detection_id` 列有 UNIQUE 约束，若只拼 `slot_id + idx`，不同 job 处理同一张图纸时 slot_id 相同 → detection_id 相同 → `ON CONFLICT DO UPDATE` 会把前一个 job 的行覆盖成后一个 job 的（job_id 也被改写），导致前一个 job"几个小时后部分仓位数据消失"。历史遗留的旧格式行（无 job_id 前缀）可通过 `scripts/backfill_component_detections.py` 回填升级。

### 运维迁移

启用 DLX 前**必须**先清理旧队列，否则 RabbitMQ 会因 `x-dead-letter-exchange` 参数不匹配报 `PRECONDITION_FAILED`：

```bash
# 1. 停 consumer
systemctl stop ui-extract-roi-consumer

# 2. 确认无活跃消息（如有需手动处理）
rabbitmqctl list_queues name messages | grep component.detect.queue

# 3. 删除旧队列
rabbitmqctl delete_queue component.detect.queue

# 4. 启动新 consumer（自动声明 v2 + DLX）
systemctl start ui-extract-roi-consumer
```

或保留旧队列名：**生产侧发消息时改为 v2 名**（`MQ_QUEUE_V2`），旧队列保留作为历史数据。

### 重放人工

DLQ 中的消息可用两种方式恢复：

1. **RabbitMQ Management UI**：手动 move message from DLQ → 主队列 v2。
2. **重放脚本**：参考 `scripts/requeue_to_main.py`（如不存在则按需实现：循环从 DLQ basic_get 然后 basic_publish 到 v2 队列）。

### 兼容与回退

- `MQ_ENABLED=false`（推荐现有用户保持）：完全保留旧行为，HTTP 同步返回检测结果
- MQ 连接失败时：HTTP 自动回退到同步路径并打印 `[detect-slot] MQ 入队失败, 回退同步路径` warning
- 取消能力：`POST /api/jobs/{id}/detect-tasks/{task_id}/cancel`（已进入 succeeded/failed 的任务直接返回当前状态）

---

## 数据库

系统使用 PostgreSQL 数据库，所有业务表位于 `cabinet_extra` schema 下。连接配置通过环境变量传入（见下文"配置"章节）。

> **注意**：`DB_SCHEMA` 使用通用 SQL 语法（TEXT / INTEGER / REAL / SERIAL），以兼容 PostgreSQL 和 SQLite。实际 PostgreSQL 部署时，`init_db()` 会通过 `CREATE TABLE IF NOT EXISTS` 自动建表（`jobs` / `rois` / `component_mappings` / `component_detections` / `slot_detections`）；`job_logs` 等历史表由运维脚本创建。

## MQ 路径排错

启用 RabbitMQ 异步元件检测（`MQ_ENABLED=true`）后，若前端 `ComponentReviewView` 显示 **"已选 0 个仓位"** 但日志显示任务已 succeeded，按下述 5 步自查：

### 1. 查任务状态表 `component_detection_tasks`

```sql
SELECT task_id, job_id, status, queued_at, started_at, finished_at, error_message
FROM cabinet_extra.component_detection_tasks
WHERE job_id = :job_id
ORDER BY queued_at DESC LIMIT 10;
```

预期：`status='succeeded'`，`finished_at` 非空，`error_message` 为空。

### 2. 查明细表 `component_detections`

```sql
SELECT count(*) FROM cabinet_extra.component_detections WHERE job_id = :job_id;
SELECT * FROM cabinet_extra.component_detections WHERE job_id = :job_id ORDER BY id DESC LIMIT 5;
```

预期：行数 > 0，最新行包含 `line1/line2/...` 等字段。

### 3. 查 consumer 日志关键字

```bash
grep -E "mq_consumer.*(写库|完成|异常)" consumer.err.log
```

预期看到：`[mq_consumer] task_id=... 准备写库 rows=N` 后接 `[mq_consumer] task_id=... 写库完成 affected=N`，且 `N` 相同。

若看到 `[mq_consumer] task_id=... 写库异常 rows=N affected=0`：说明 `bulk_upsert` 被 `_filter_existing_job_ids` 过滤掉，job_id 在 `jobs` 表中不存在。

### 4. 单测验证 `bulk_upsert`

在 `backend/data/` 下写临时脚本：

```python
from app.repositories import bulk_upsert
from app.core.context import init_app_context
ctx = init_app_context()
with ctx.session() as s:
    n = bulk_upsert(s, [{
        "job_id": "your_job_id",
        "slot_id": "page_001_roi_001_slot_001",
        "detection_id": "diag_test_xxx",
        "score": 0.95, "id_text": "D1",
        "specification": "spec", "line1": "L1", "line2": "L2",
        "line3": "", "line4": "", "top_left_corner": "",
        "top_right_corner": "", "review_reason": "",
        "style": "白底黑字",
    }])
    print("affected:", n)  # 预期 1
```

返回 1 说明路径正常；返回 0 说明被 job_id 过滤掉了，需确认该 job_id 确实在 `cabinet_extra.jobs` 表中。

### 5. 查 `component_detections.slot_id` 命名空间

`component-review` 接口通过 `slot_id` 解析出的 `roi_id + slot_index` 去 join `slot_summary` 的 bbox_map（key 形如 `page_001_roi_001_2`）。**slot_id 必须是全格式**（`page_001_roi_001_slot_002`）；若 consumer 写入的是短格式 `roi_1_slot_2`，解析出的 `roi_1_2` 永远匹配不上 bbox_map，导致 slots 为空。

```sql
SELECT slot_id, count(*) FROM cabinet_extra.component_detections
WHERE job_id = :job_id GROUP BY slot_id;
```

- 预期：所有 slot_id 均为全格式 `page_001_roi_001_slot_00N`。
- 若出现短格式 `roi_N_slot_N`：说明 consumer 运行的是旧代码，需重启 consumer（`python -m app.consumer_main`）并回填历史数据（用 `slot_summary` 的 `roi_index → roi_id` 映射 UPDATE 为全格式）。修复后 `detect_single_slot`/`detect_one_slot` 会自动按 slot_summary 的真实 `roi_id` 生成全格式 slot_id。

### 连接信息

| 项 | 值 |
| ---- | ---- |
| 主机 | `10.231.52.140` |
| 端口 | `15432` |
| 数据库名 | `FSLSystem_dev` |
| 用户名 | `FSL_user` |
| Schema | `cabinet_extra` |
| 权限 | SELECT / INSERT / UPDATE / DELETE（应用用户无 DDL 权限，新增表 DDL 由运维执行） |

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
| `excel_path` | VARCHAR(256) | | 导出 Excel 文件路径 |
| `preview_dpi` | INTEGER | NOT NULL | 预览图 DPI（默认 120） |
| `export_dpi` | INTEGER | NOT NULL | 导出图 DPI（默认 450） |
| `project_number` | VARCHAR(128) | | 项目编号 |
| `cabinet_name` | VARCHAR(128) | | 柜体名称 |

**索引**：`job_id` 主键索引。

**注意（2026-08-06 迁库方案 A）**：

- `slot_summary_path` / `component_summary_path` / `ocr_summary_path` 三列已从 ORM、PipelineService、RoiService、ComponentReview 中清除引用，实际产物路径由 `ctx.artifact_dir(job_row, '<sub>') / <summary_filename>` 推导（DDL 删除三列待运维执行，见 `docs/DB_MIGRATION_component_detections.md`）。
- 真实数据库中**不存在** `pipeline_mode` / `error_message` 列（属主 postgres，应用用户无 DDL 权限）。代码（`orm.py`/`database.py`）已按远程库真实结构对齐，**不包含**这两列；运行时 mock/real 流水线模式由环境变量 `PIPELINE_MODE` / `config/config.yaml` 的 `app.pipeline_mode` 驱动（`ctx.pipeline_mode`），YOLO 模型不可用的降级信息改走日志输出。
- `init_db()` 在启动时会检查并 `ALTER TABLE` 增加 `project_number` / `cabinet_name` 两列（若缺失）。

#### 2. `cabinet_extra.rois` — ROI 标注表

存储每个任务每页的仓位区域（Region of Interest）标注信息，包括 YOLO 自动检测和人工标注的数据。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | SERIAL | PRIMARY KEY | 自增主键 |
| `job_id` | VARCHAR(64) | NOT NULL, INDEX | 关联任务 ID |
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
| `job_id` | VARCHAR(64) | NOT NULL, INDEX | 关联任务 ID |
| `log_level` | VARCHAR(16) | NOT NULL | 日志级别（INFO/WARNING/ERROR） |
| `step_name` | VARCHAR(128) | NOT NULL | 步骤名称（如 `slot_yolo`、`component_detect`） |
| `message` | TEXT | NOT NULL | 日志消息 |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 记录时间 |

**索引**：`job_id` 普通索引（加速按任务查询日志）。

**写入入口**：`backend/app/services/job_log.py::add_job_log(ctx, job_id, step_name, message, log_level)`，内部走 `repositories.job_log_repository.insert_log`，**仅写库，不暴露 HTTP API**。

**写入粒度**：阶段级。`Step` 常量集中登记（避免拼写漂移）：
- pipeline：`pipeline_start` / `slot_yolo_start` / `slot_yolo_done` / `slot_yolo_failed` / `waiting_slot_review` / `component_yolo_start` / `component_yolo_done` / `excel_start` / `pipeline_completed` / `pipeline_failed` / `pipeline_skipped_inflight`
- mq_consumer：`mq_task_received` / `mq_task_running` / `mq_task_done` / `mq_task_failed` / `mq_task_cancelled` / `mq_task_short_circuit`
- 单仓检测：`detect_slot_start` / `detect_slot_done` / `detect_slot_failed`
- 审核：`review_save_start` / `review_save_done` / `review_save_failed` / `slot_review_save_start` / `slot_review_save_done` / `slot_review_save_failed`

**降级策略**：写入失败仅 `logger.warning`，绝不抛错，不阻塞主流程（与 component_detections / slot_detections 一致）。

#### 4. `cabinet_extra.component_mappings` — 元件映射表

存储元件文字标识到 4 行展示内容的映射。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | INTEGER | PRIMARY KEY, DEFAULT nextval | 自增主键 |
| `text_info` | VARCHAR(32) | NOT NULL, UNIQUE | 元件文字标识 |
| `line1` | VARCHAR(32) | NOT NULL, DEFAULT '' | 英文名称 |
| `line2` | VARCHAR(32) | NOT NULL, DEFAULT '' | 补充英文信息 |
| `line3` | VARCHAR(32) | NOT NULL, DEFAULT '' | 中文名称 |
| `line4` | VARCHAR(32) | NOT NULL, DEFAULT '' | 补充中文信息 |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 创建时间 |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | 更新时间 |

**约束与索引**：`text_info` UNIQUE。

**说明**：表中所有可变长字段宽度为 32 字符（非 256）。当前数据实测最大长度 `text_info=30 / line1=23 / line2=17 / line3=16`，仍在限内；若新增映射时 `text_info / line1-4` 超过 32 字符，PG 会按 `value too long for type character varying(32)` 抛错。

#### 5. `cabinet_extra.component_detections` — 元件检测明细表（2026-08-06 新增）

由 `corrected_component_summary.json` 平铺而来，每个检测元件一行。供 SQL 聚合、跨任务查询与 `style` 字段约束。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | INTEGER | PRIMARY KEY, DEFAULT nextval | 自增主键（同 `component_mappings`） |
| `job_id` | VARCHAR(64) | NOT NULL, INDEX | 关联任务 ID |
| `slot_id` | VARCHAR(128) | NOT NULL | 仓位 ID（如 `roi_1_slot_002`） |
| `detection_id` | VARCHAR(64) | NOT NULL, UNIQUE | 元件 ID |
| `score` | DOUBLE PRECISION | | 识别置信度 |
| `id_text` | VARCHAR(64) | NOT NULL, DEFAULT '' | 仓号文本 |
| `specification` | VARCHAR(64) | NOT NULL, DEFAULT '' | 规格型号 |
| `line1` / `line2` / `line3` / `line4` | VARCHAR(64) | NOT NULL, DEFAULT '' | 元件行内容 |
| `top_left_corner` | VARCHAR(32) | NOT NULL, DEFAULT '' | 左上角（如仓号 `#1H`） |
| `top_right_corner` | VARCHAR(32) | NOT NULL, DEFAULT '' | 右上角（如 `T1F01`） |
| `review_reason` | VARCHAR(64) | NOT NULL, DEFAULT '' | 审核备注（不含 `白底红字`/`白底黑字`/`红底白字`/`黑底白字` 字样） |
| `style` | VARCHAR(16) | NOT NULL, DEFAULT `'白底黑字'`, CHECK (`style IN ('白底红字','白底黑字','红底白字','黑底白字')`) | 元件风格标记（由 jobs.style 基色 + slot_annotation 的'有/无三角R'标志映射） |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT CURRENT_TIMESTAMP | 更新时间 |

**约束与索引**：
- UNIQUE: `detection_id`
- CHECK: `style` 取值限定
- 索引：`job_id`、`(job_id, slot_id)`

**DDL 与回填**：见 `docs/DB_MIGRATION_component_detections.md` 与 `scripts/backfill_component_detections.py`。

#### 6. `cabinet_extra.slot_detections` — 仓位检测明细表（2026-08-06 新增）

由 `slot_summary.json`（YOLO 原始）、`corrected_slot_summary.json`（用户审核后）、`slot_review.json`（决策汇总）平铺而来。仓位 + 版本二维区分，使用 `version` 字段在同一表内支持多版本共存。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | INTEGER | PRIMARY KEY, DEFAULT nextval | 自增主键（同 `component_detections`） |
| `job_id` | VARCHAR(64) | NOT NULL, INDEX | 关联任务 ID |
| `roi_id` | VARCHAR(128) | NOT NULL | ROI ID（如 `roi_1`） |
| `slot_index` | INTEGER | NOT NULL | 仓位序号（ROI 内唯一） |
| `version` | VARCHAR(16) | NOT NULL, DEFAULT `'raw'`, CHECK (`version IN ('raw','corrected','decision')`) | 版本：`raw`/`corrected`/`decision` |
| `bbox_x0` / `bbox_y0` / `bbox_x1` / `bbox_y1` | INTEGER | NOT NULL, CHECK (`bbox_x1>bbox_x0 AND bbox_y1>bbox_y0`) | 预览图坐标（像素） |
| `confidence` | DOUBLE PRECISION | CHECK (`0<=confidence<=1 OR confidence IS NULL`) | YOLO 置信度 |
| `source_label` | VARCHAR(64) | | 来源标签（如 `slot_review`） |
| `slot_crop_path` | VARCHAR(256) | | 仓位裁剪图路径 |
| `decision` | VARCHAR(16) | CHECK (`decision IS NULL OR decision IN ('approved','rejected','modified')`) | 决策值（仅 `version='decision'` 行非空） |
| `page_index` / `page_number` | INTEGER | | 页码索引（0-based）/ 页码（1-based） |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT CURRENT_TIMESTAMP | 创建时间 |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT CURRENT_TIMESTAMP | 更新时间 |

**约束与索引**：
- UNIQUE: `(job_id, roi_id, slot_index, version)`
- CHECK: `version` / `bbox_*` / `confidence` / `decision` 取值限定
- 索引：`job_id`、`(job_id, version)`

**约定**：`version='decision'` 行使用 `roi_id='__decision__'` 与 `slot_index=0` 标记，一个 job 仅一行，承载整体决策（`approved`/`rejected`/`modified`）。

**DDL 与回填**：见 `docs/DB_MIGRATION_slot_detections.md` 与 `scripts/backfill_slot_detections.py`。

#### 7. `cabinet_extra.component_detection_tasks` — 元件检测任务表（MQ 异步化新增）

承载 MQ 路径下的每个元件检测任务状态/结果/错误，由 producer 写入（status='queued'），consumer 流转（running → succeeded / failed / cancelled）。

| 字段 | 类型 | 约束 | 说明 |
| ---- | ---- | ---- | ---- |
| `id` | SERIAL | PRIMARY KEY | 自增主键 |
| `task_id` | VARCHAR(64) | NOT NULL, UNIQUE | UUID4 hex |
| `job_id` | VARCHAR(64) | NOT NULL, INDEX | 关联任务 ID |
| `roi_index` | INTEGER | NOT NULL | ROI 序号 |
| `slot_index` | INTEGER | NOT NULL | 仓位序号 |
| `status` | VARCHAR(16) | NOT NULL, DEFAULT `'queued'`, CHECK (`status IN ('queued','running','succeeded','failed','cancelled')`) | 任务状态 |
| `payload` | JSONB | | 入队时的请求快照 |
| `result_summary` | JSONB | | 成功后的 `{detection_count, elapsed_sec, slot_id}` |
| `error_message` | TEXT | | 失败摘要（截断到 1000 字符） |
| `queued_at` | TIMESTAMPTZ | NOT NULL, DEFAULT CURRENT_TIMESTAMP | 入队时间 |
| `started_at` | TIMESTAMPTZ | | consumer 开始处理时间 |
| `finished_at` | TIMESTAMPTZ | | consumer 完成时间 |

**索引**：`task_id` UNIQUE、`job_id` 普通索引、`status` 普通索引。

**回退**：MQ 路径未启用（`MQ_ENABLED=false`）时此表为空，不影响功能。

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
| `component_detection_repository.py` | 元件检测明细表的批量 upsert、按 job 查询、按 job 删除（纯 CRUD，使用 `INSERT ... ON CONFLICT` 保证幂等） |
| `slot_detection_repository.py` | 仓位检测明细表的批量 upsert、按 job 查询（可选 version 过滤）、按 job 删除（纯 CRUD，使用 `INSERT ... ON CONFLICT` 保证幂等，支持 raw/corrected/decision 三版本） |
| `component_detection_task_repository.py` | 元件检测任务表（MQ 异步化）：insert / mark_running / mark_succeeded / mark_failed / mark_cancelled / get_by_task_id / list_by_job（纯 CRUD，幂等） |

Repository 层**只负责数据库读写**，不含业务逻辑；PDF 解析、文件读写、坐标映射、状态流转等业务逻辑统一放在 `backend/app/services/` 下的 Service 层。Repository 函数统一接收 SQLAlchemy `Session` 参数（Session 注入），由 Service 层通过 `AppContext.session()` 创建后传入，不直接访问 `ctx`。

**元件映射表**存储在 PostgreSQL `cabinet_extra.component_mappings` 表，通过 `mapping_repository`（Session 注入）与 `component_mapping_service` 读写管理，并配合 Redis 缓存加速（见"Redis 缓存"章节）。

连接管理通过 `AppContext.session()` → SQLAlchemy Session 统一创建，Repository 层使用 SQLAlchemy ORM 访问数据库。

### 统一响应契约

业务端点（`/api/*`）统一返回 `{code, message, data}` 结构：`code` 为业务错误码（`0` 表示成功，非 0 对应 `core/response.py` 中的错误码分段，如 2xxx 参数错误、4xxx 资源错误），`message` 为提示信息，`data` 为业务数据。异常由 `core/exceptions.py` 的自定义异常抛出，前端通过 `src/utils/response.js` 的 unwrap 统一解包。

---

## 配置

### 环境变量（`.env`）

| 变量 | 说明 | 默认值 |
| ---- | ---- | ------ |
| `APP_HOST` | 应用监听地址 | `0.0.0.0` |
| `APP_PORT` | 应用监听端口 | `8018` |
| `CONFIG_PATH` | YAML 配置文件路径 | `config/config.yaml` |
| `APP_ENV` | 运行环境（`development` / `production`） | `development` |
| `SWAGGER_ENABLED` | 是否暴露 Swagger UI（`true` / `false`）。production 默认 false，其他默认 true | 随 `APP_ENV` 自动判定 |
| `CORS_ALLOWED_ORIGINS` | 生产环境 CORS 白名单（逗号分隔）。仅 `APP_ENV=production` 生效 | 未配置时回落为 `*` 并 warning |
| `STORAGE_ROOT_DIR` | 运行时数据根目录 | `<USERPROFILE>/ui_extract_roi_data` |
| `PREVIEW_DPI` | 预览图 DPI | `120` |
| `EXPORT_DPI` | 导出图 DPI | `450` |
| `POLL_INTERVAL_MS` | 前端轮询任务状态间隔（毫秒） | `1000` |
| `PIPELINE_MODE` | 流水线模式（mock / real） | `real` |
| `DB_HOST` | 数据库主机 | `10.231.52.140` |
| `DB_PORT` | 数据库端口 | `15432` |
| `DB_NAME` | 数据库名称 | `FSLSystem_dev` |
| `DB_USER` | 数据库用户名 | `FSL_user` |
| `DB_PASSWORD` | 数据库密码 | （空） |
| `DB_SSLMODE` | SSL 模式 | `disable` |
| `FORCE_CPU` | 强制使用 CPU（`1`/`true` 启用） | `0` |
| `REDIS_ENABLED` | 是否启用 Redis 缓存（设 `0`/`false`/`off`/`no` 可禁用） | `true` |
| `REDIS_HOST` | Redis 主机地址 | `127.0.0.1` |
| `REDIS_PORT` | Redis 端口 | `6379` |
| `REDIS_DB` | Redis 数据库编号 | `0` |
| `REDIS_PASSWORD` | Redis 密码（可选，默认无） | （空） |
| `LOG_LEVEL` | 日志级别。`APP_ENV=production` 时 `DEBUG` 会被自动降级为 `INFO` | `INFO` |
| `MINIMAX_API_KEY` | （示例占位项，未被代码使用，豆包 API Key 在 `config.yaml` 中配置） | （空） |
| `MQ_ENABLED` | 是否启用 RabbitMQ 异步元件检测（`true`/`false`） | `false` |
| `MQ_HOST` | RabbitMQ 主机 | `127.0.0.1` |
| `MQ_PORT` | RabbitMQ 端口 | `5672` |
| `MQ_USER` / `MQ_PASSWORD` / `MQ_VHOST` | RabbitMQ 凭证 | `guest` / `guest` / `/` |
| `MQ_QUEUE_COMPONENT_DETECT` | 元件检测队列名 | `component.detect.queue` |
| `MQ_PREFETCH_COUNT` | consumer 预取数 | `4` |
| `MQ_RECONNECT_MAX_ATTEMPTS` / `MQ_RECONNECT_INTERVAL_SEC` | consumer 重连策略 | `5` / `5` |

> `.env.example` 中的 `MINIMAX_API_KEY` 为占位变量，实际豆包 API Key 统一通过 `config/config.yaml` 的 `doubao.api_key` 字段读取。`MINIMAX_GROUP_ID`、`embedding_model` / `rerank_model`、`hard_case_export.root_dir`、`review.training_data_root` 等字段代码暂未读取，已从 `.env.example` 清理（YAML 字段保留作为预留）。

### Redis 缓存

元件映射表（`cabinet_extra.component_mappings` 表）加载时使用 Redis 缓存加速（cache-aside 模式）。默认无需任何额外配置即可运行——本机存在 Redis 服务（`127.0.0.1:6379`，db0，无密码）即自动启用缓存；Redis 不可用时自动降级直连 PostgreSQL，不影响功能。

**缓存一致性策略**：

- **读缓存**：先读缓存，未命中时查询 PostgreSQL 并回填缓存
- **写后失效**：增/删/改操作在数据库提交成功后立即删除对应缓存键，保证数据一致
- **TTL 兜底**：缓存键 TTL 为 3600 秒，防止缓存长期不刷新导致数据不一致
- **自动降级**：Redis 连接不可用时自动降级为直连 PostgreSQL，功能不受影响

### 配置文件 `config/config.yaml`

**部署路径必须使用绝对路径**（便于容器/任意 cwd 部署），示例：

```yaml
storage:
  root_dir: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/data/runtime_data"

pipeline:
  component_mapping_path: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/config/元件映射表.md"

models:
  slot_yolo_model: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/models/slot_yolo/best.pt"
  slot_yolo_runner_script: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/app/modules/verify_slots/verify_slots.py"
  component_yolo_model: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/models/component_yolo/best.pt"
  ocr_det_model: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/models/paddleocr/PP-OCRv4_det_infer"
  ocr_rec_model: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/models/paddleocr/PP-OCRv4_rec_infer"
  direct_name_mapping_path: "C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/config/标准元件映射表.md"

doubao:
  api_key: ""                                # 豆包 OpenAI 兼容 API Key（必填）
  base_url: "https://ark.cn-beijing.volces.com/api/v3"

minimax:
  api_key: ""                                # minimax API Key（旧 provider，已弃用，配置保留作为兜底）
  base_url: "https://api.minimax.chat/v1/chat/completions"
  model: "minimax-m3"
```

**豆包调用约定**：模型固定为 `doubao-seed-2-0-mini-260215`，HTTP 客户端内置代理 `http://58.220.95.32:80`，超时 300s（read），HTTPS 校验关闭。

**优先级**：环境变量 > YAML 配置。

### 前端代理与负载均衡

开发环境由 `frontend/vite.config.js` 内置的自定义 Vite 中间件做 `/api/*` 代理：

- **多后端轮询**：默认连接 `:8018` / `:8019` / `:8020` 三个 uvicorn 实例（与 `restart_services.bat` 的 `BACKEND_COUNT=3` 保持一致）。`BACKEND_PORTS` 常量维护端口列表，加减实例时同步修改
- **健康探测**：每 1 秒向每个实例发一次 `GET /api/health`（1.5s 超时），失败的实例移出健康池，状态变化时才打印日志
- **失败冷却**：当请求级连接失败时（如实例被同步检测阻塞事件循环），立即把该实例移出分发池并进入 5 秒冷却，冷却期内不再向它分发新请求，避免把历史任务等无关请求也分给繁忙实例
- **回退兜底**：全部实例处于冷却时回退到全端口轮询，保证至少有一个请求路径
- **日志示例**：`[proxy-lb] probe -> 8018:ok 8019:DOWN 8020:ok`（被同步检测阻塞的实例会在 1~2 秒内显示 DOWN）

生产环境由前端容器内的 Nginx 做 upstream 负载均衡（详见 `frontend/nginx.conf`，`max_fails=3 fail_timeout=10s`）。

---

## 开发指南

### 后端代码规范

- 控制器统一返回 JSON，失败抛 `HTTPException` 或自定义 `AppException`
- 所有函数 docstring 使用中文
- 数据库连接通过 `AppContext` 管理，不在路由层直接创建连接
- `pipeline_service.py` 的 `process_job_pipeline` 必须按状态分支处理，禁止重复进入已处理状态
- REPOSITORY 层只做数据访问，业务逻辑放 SERVICE 层
- 注释必须使用中文
- 生产环境保留必要的 `print()` 日志输出（使用 `flush=True`）
- LLM JSON 解析统一走 `backend/app/utils/llm_json_parser.py`，禁止散落重复实现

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
| 数据库查询 | 通过 `cabinet_extra.jobs` / `rois` / `component_detections` / `slot_detections` 表直接检查 |
| 历史回填 | `python scripts/backfill_component_detections.py --dry-run` / `--apply`；`backfill_slot_detections.py` 同理 |
| OCR 模型下载 | `python scripts/download_ocr_model.py` 或 `download_modelscope_v6_fixed.py` / `download_ocr_model_v6_direct.py` / `download_paddleocr_model.py` |
| MQ 队列积压 | 看"MQ 异步元件检测"章节排错步骤；快速查看 `RabbitMQ Management UI` <http://127.0.0.1:15672> → Queues → `component.detect.queue.v2`，`Consumers` 应为 ≥1 |
| 代码改动后重启 uvicorn | **不要用 `--reload`**（会误杀 consumer）。手动重启：找到 uvicorn 的 PID，`Stop-Process -Id <pid>` 后重新执行启动命令。consumer 是独立进程，无需重启 |

### MQ 进程管理（重要）

MQ consumer 与 uvicorn **是两个独立进程**，互不影响。生产环境请按以下顺序：

1. **先启 uvicorn**（HTTP 服务，监听 8018）
2. **再启 consumer**（`python -m app.consumer_main`，监听 RabbitMQ 队列）
3. 改代码后**只重启 uvicorn**，consumer 长驻

**不要**：用 `uvicorn --reload` 启动 uvicorn。reload 模式下 watchdog 进程会监控 `backend/app/` 下所有 `.py` 文件改动并重启进程树，consumer 进程会被牵连误杀（表现为 RabbitMQ 队列 `consumers=0`、`ready` 一直涨）。如确实需要热重载，请用单独端口的临时实例（如 `--port 8019`），主端口 8018 保持普通模式。

**快速检查脚本**（复制粘贴到 PowerShell）：

```powershell
# RabbitMQ 队列状态
curl.exe -s -u guest:guest "http://127.0.0.1:15672/api/queues/%2F/component.detect.queue.v2" -o $env:TEMP\q.json
python -c "import json; d=json.load(open(r'$env:TEMP\q.json',encoding='utf-8')); print('consumers=',d['consumers'],' ready=',d['messages_ready'],' unacked=',d['messages_unacknowledged'])"

# 当前 Python 进程
Get-Process python | Select-Object Id, StartTime | Format-Table -AutoSize
```

---

## 常见问题

### Q1：前端启动后 API 请求 404？

确认 Vite 代理配置正确：`frontend/vite.config.js` 中 `/api` 指向 `http://localhost:8018`，且后端已启动。

### Q2：后端启动时报数据库连接错误？

检查 `.env` 文件中数据库配置是否正确。确保 PostgreSQL 服务已启动且网络可达。

### Q3：豆包 API 调用超时？

- 检查网络代理配置（`config/config.yaml` 中 `proxy` 段，或 `doubao_api_service.py` 内置代理 `http://58.220.95.32:80`）
- 单仓位检测超时已设为 300s（5分钟），如仍超时可检查网络延迟
- 在 `config/config.yaml` 的 `doubao.api_key` 处确认 Key 已正确填写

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

### Q7：明细表 DDL 报错（远程库应用用户无 DDL 权限）？

`component_detections` 与 `slot_detections` 表的 CREATE DDL 由具备 `cabinet_extra` DDL 权限的运维人员执行，详见：
- `docs/DB_MIGRATION_component_detections.md`
- `docs/DB_MIGRATION_slot_detections.md`

### Q9：MQ 队列一直涨、`consumers=0`？

- 检查 uvicorn 是否用 `--reload` 启动（**会误杀 consumer**，必须去掉）
- 检查 consumer 进程是否在线：`Get-Process python`，正常有 2 个进程（uvicorn 一个 + consumer 一个）
- 查看 RabbitMQ Management UI <http://127.0.0.1:15672> → Queues → `component.detect.queue.v2`，`Consumers` 应 ≥1
- 重启 consumer：`cd backend; python -m app.consumer_main`（后台运行，日志写到 `data/consumer.log`）
- 详细排错见"MQ 路径排错"章节

### Q8：如何回填历史数据到明细表？

```powershell
# 1. 预演（不写入）
python scripts/backfill_component_detections.py --dry-run
python scripts/backfill_component_detections.py --dry-run

# 2. 实际回填（幂等：ON CONFLICT DO UPDATE；写入前自动备份到 scripts/_backfill_backup/）
python scripts/backfill_component_detections.py --apply --backup
```

回填脚本会自动跳过找不到 job 目录的 job，500 行/批，使用 `INSERT ... ON CONFLICT` 保证幂等。
写入前的 CSV 备份在 `scripts/_backfill_backup/`，**已在 `.gitignore` 中忽略**，仅本地保留供核查。

### Q10：如何修复 detection_id 跨 job 冲突导致的历史数据丢失？

现象：MQ 检测全部 succeeded，但几个小时后查看时部分仓位在 `component_detections` 表中消失。根因是旧版本 `build_detection_id(slot_id, idx)` 不含 `job_id`，不同 job 处理同一 slot_id 时 `ON CONFLICT (detection_id) DO UPDATE` 会把前一个 job 的行覆盖成后一个 job 的（job_id 也被改写）。

修复：
- 代码已修复（`build_detection_id(slot_id, idx, job_id)` 拼入 job_id 前缀），重启后新数据正常
- 历史已丢失的 job 用 `scripts/backfill_component_detections.py` 从 `corrected_component_summary.json` 重建

---

## 变更记录

按日期**倒序**排列。

### 2026-08-18 (config.yaml 绝对路径化 + .env 清理 + dev/prod 隔离校验)

为便于部署（容器/任意 cwd 启动、跨机器迁移），将 `config/config.yaml` 中所有部署相关路径改为绝对路径，并清理 `.env` 中代码未读取的变量；运行时校验 `development` / `production` 行为隔离。

- **`config/config.yaml` 路径绝对化**：
  - `storage.root_dir` 维持绝对路径写法（部署时多实例需共享同一绝对路径）
  - `pipeline.component_mapping_path`、`models.direct_name_mapping_path` 改为项目根下的绝对路径
  - `models.{slot_yolo_model, slot_yolo_runner_script, component_yolo_model, ocr_det_model, ocr_rec_model}` 全部改为绝对路径，避免容器/不同 cwd 启动时找不到模型
  - 保持不变的：`storage.dirs.*`（运行时按 `storage_root` 拼装的子目录名）、`pipeline.*_filename`（文件名）
- **`.env` / `.env.example` 清理**：删除代码未读取的 `MINIMAX_GROUP_ID`；在 `.env.example` MQ 段前新增注释，标注 `embedding_model` / `rerank_model` / `hard_case_export.root_dir` / `review.training_data_root` 暂不在 .env 暴露（YAML 字段保留作为预留）。`MINIMAX_API_KEY` 占位保留（用于部署时填写）
- **dev/prod 隔离运行时校验**（实测）：
  - `development`：Swagger 默认开启、CORS 放行 `*`、打印 OCR 模型路径
  - `production`：Swagger 默认关闭（除非 `SWAGGER_ENABLED=true`）、CORS 使用 `CORS_ALLOWED_ORIGINS` 白名单（空时打印 warning 并回落 `['*']`）、启动日志 DB/Redis/MQ 密码全部 `***` 遮蔽、不打印 OCR 模型路径
  - `LOG_LEVEL=DEBUG` 在 `production` 自动降级为 `INFO` 并 warning
- **README 同步**：`.env` 表删除 `MINIMAX_GROUP_ID` 行；`config/config.yaml` 示例代码块改为绝对路径风格并补充 `minimax` 段；版本日志新增本节

### 2026-08-14-2 (恢复 JobLog 写入)

`cabinet_extra.job_logs` 是一张历史表（README §1.1 说明"由运维脚本创建"），曾用于业务运行期 step-level 日志记录；2026-08 前后被结构化明细表（`component_detections` / `slot_detections`）+ 文件日志（`logs/app.log`）取代后，写入路径断流，导致 `MAX(created_at)` 长期停在 7.28。本次恢复阶段级写入：
- **新增 `backend/app/repositories/job_log_repository.py`**：纯入库层，封装 `insert_log` / `list_by_job`，log_level 归一为 `INFO/WARNING/ERROR/DEBUG/CRITICAL`，message 截断 4000 字符，step_name 截断 128 字符
- **新增 `backend/app/services/job_log.py`**：service 层 `add_job_log(ctx, job_id, step_name, message, log_level)`，统一封装 `ctx.session()` + try/except 降级（**写入失败只 `logger.warning`，绝不抛错，不阻塞主流程**），`Step` 常量集中登记所有 step_name 避免拼写漂移
- **写入点接入（阶段级粒度，不刷屏）**：
  - `pipeline_service.process_job_pipeline`：`pipeline_start` / `pipeline_skipped_inflight` / `pipeline_failed`
  - `pipeline_service.run_real_pipeline`：`slot_yolo_start` / `slot_yolo_done` / `slot_yolo_failed` / `waiting_slot_review` / `component_yolo_start` / `component_yolo_done` / `excel_start` / `pipeline_completed`
  - `mq_consumer._handle_one`：`mq_task_received` / `mq_task_cancelled` / `mq_task_short_circuit` / `mq_task_running` / `mq_task_done` / `mq_task_failed`
  - `slot_detection.detect_single_slot`：`detect_slot_start` / `detect_slot_done` / `detect_slot_failed`（用 result_holder + finally 统一收集早退路径，避免破坏原 return 契约）
  - `component_review.save_component_review`：`review_save_start` / `review_save_done` / `review_save_failed`
  - `roi_service.save_slot_review`：`slot_review_save_start` / `slot_review_save_done` / `slot_review_save_failed`
- **按用户决策**：仅写库，**不暴露 HTTP API**；运维可直接 `SELECT * FROM cabinet_extra.job_logs WHERE job_id='xxx' ORDER BY id DESC` 排错
- **同步函数本体一行不动**：同步 service 仍由 mq_consumer / pipeline_service / BackgroundTasks 回调直接调用，零回归；`from app.main import app` 加载通过，10 router 全部注册
- **静态校验**：`python -m py_compile backend/app/**/*.py` 全部通过；`app.routes=10` 验证成功

### 2026-08-14 (异步化端到端收尾 + 噪声日志过滤 + 深拷贝 Proxy 兼容)

- **后端：豆包 async 路径真实接入**
  - `backend/app/services/slot_detection.py::detect_multiple_slots` 整体 `async def`，内部 `def detect_one_sync` + `loop.run_in_executor` 改为 `async def detect_one_async` + `await asyncio.gather` + `asyncio.Semaphore(batch_size)`，调 `api_service.extract_components_from_image_async`（AsyncOpenAI + httpx.AsyncClient）
  - 重试路径 `def retry_one_sync` 改为 `async def retry_one_async`，同步 `detect_single_slot` 用 `await asyncio.to_thread` 包装
  - 非 doubao provider 走 `await asyncio.to_thread(api_service.extract_components_from_image, ...)` 让出 loop
  - `_get_component_api_service` 增加 `use_async=True` 形参；`detect_multiple_slots` 内启用 async 客户端，`detect_single_slot` / `run_real_component_pipeline`（后台调用方）保持同步客户端
- **后端：日志噪声过滤**
  - `backend/app/core/logger.py` 新增 `_AccessPathFilter` 过滤 `uvicorn.access` 与 root logger 中所有 handler 上的 `/api/health` 路径（前端 Vite 1 秒健康探针 + LB 健康检查每条都打 INFO 会刷屏）
  - 其它访问日志（`GET /api/jobs`、`POST /api/jobs/.../detect-slot` 等）不受影响
- **前端：深拷贝 Proxy 兼容**
  - 新增 `frontend/src/utils/clone.js`：`deepClone(value)` 用 `toRaw()` 剥离 Vue3 / Pinia 的 reactive Proxy，再 `structuredClone()`；遇到 Function / 循环引用时回退到 `JSON.parse(JSON.stringify(...))`，最后兜底返回原值
  - **根因**：直接 `structuredClone()` Vue/Pinia reactive 对象会抛 `DataCloneError: [object Object] could not be cloned`，导致 `AnnotationsView` 等页面在 finally 块把空数组覆盖 Pinia 缓存
  - `AnnotateView.vue`（9）/ `ComponentReviewView.vue`（6）/ `SlotReviewView.vue`（5）共 22 处 `structuredClone(...)` 全部替换为 `deepClone(...)`
- **同步 service 签名保持不变**：mq_consumer / pipeline_service / BackgroundTasks 回调继续调用同步版本，零回归
- **静态校验**：`python -m py_compile` 全部通过；`from app.main import app` 应用加载 OK，10 router / 30+ endpoint 全部注册

### 2026-08-13-5 (后端豆包 API + 高频路由 + service 异步化)

- **`backend/app/services/doubao_api_service.py`** (`DoubaoAPIService`)：
  - `__init__` 新增 `use_async: bool = False` 开关，按需额外构造 `AsyncOpenAI` + `httpx.AsyncClient`，**复用** proxy / timeout / verify 配置
  - `extract_components_from_image` 拆为同步分发壳 + 共享 `_extract_components_from_image_impl` + 新增 `extract_components_from_image_async`（用 `await client.responses.create`，retry 中 `await asyncio.sleep` 让出事件循环）
  - `extract_components_multi_slot` 拆为同步分发壳 + `_extract_components_multi_slot_impl` + 新增 `extract_components_multi_slot_async`（内部用 `asyncio.gather` 并发调用单图 async 入口）
  - `create_doubao_service(config, use_async=False)` 默认行为不变；HTTP 路由层传入 `use_async=True` 时同时持有 sync/async 两个 client
- **`backend/app/services/{job_service,roi_service,component_review,component_mapping_service}.py`**：
  - 给所有"被 HTTP 路由直接调用"的同步 service 函数新增 `*_async` 包装：`async def xxx_async(...): return await asyncio.to_thread(xxx, ...)`
  - **后台调用方**（`pipeline_service` / `mq_consumer` / `BackgroundTasks` 回调）保持同步 `def` 不动，避免重复改造
- **`backend/app/routers/{jobs,rois,component_mapping}.py`**：
  - 所有路由原本已是 `async def`，现统一改为 `await service_fn_async(...)`，消除同步 DB / 文件 IO / PyMuPDF 渲染阻塞事件循环的风险
  - `process_job` 把 `ensure_job_exists` 同步 DB 查询也包到 `asyncio.to_thread`，后台 pipeline 调度仍走 `BackgroundTasks`
  - `detect-slots` 中 `_is_mq_enabled` 同步属性读取改为 `await asyncio.to_thread`
- **效果**：报告里 P0 的 27 处阻塞点（HTTP 路由层）全部用 `asyncio.to_thread` 让出事件循环；豆包 API 新增 async 客户端为后续 P1 改造（`detect_single_slot` async 化等）铺好基础。同步函数本体一行不动，回归风险最小
- **测试**：`python -c "from app.main import app"` 启动校验 import 通过；`DoubaoAPIService(use_async=True)` 实例化成功，`async_client` 为 `AsyncOpenAI`，`extract_components_from_image_async / extract_components_multi_slot_async` 均为 `async def`

### 2026-08-13-4 (单仓位检测路由改异步非阻塞)

- **`backend/app/routers/jobs.py::detect_single_slot`**：路由改为 `async def`，同步 `job_service.detect_single_slot` 调用通过 `asyncio.to_thread` 丢到默认 `ThreadPoolExecutor` 执行
- **解决什么问题**：同步 service 内部走 `httpx.Client` 同步客户端 + OpenAI 同步 SDK 调豆包 API，最长 5 分钟 read 超时 + 仓号无效最多 3 次重试，单 worker 单事件循环下 HTTP 请求会卡住 worker 线程，导致同一 worker 内的其它请求（如 `GET /api/jobs` 历史任务）被阻塞
- **为什么最小改动**：MQ / pipeline / review 等其它调用点都跑在 `BackgroundTasks` 或 `ThreadPoolExecutor` 中，本就不占事件循环，不动；只改 HTTP 路由这一处
- **并发上限**：依赖 `asyncio.to_thread` 默认线程池（`min(32, os.cpu_count()+4)`），DB 连接池 `pool_size=3+max_overflow=2=5/进程` 不受影响
- **多 worker 仍推荐**：跨进程负载均衡依旧有效，本改动只解决"单 worker 内 HTTP 不互阻塞"，跨 worker 仍依赖多实例 + Nginx/Vite 反代

### 2026-08-13-3 (元件审核页"边检测边显示"体验)

- **`frontend/src/views/ComponentReviewView.vue`**：
  - **删除** `componentData.rois.length === 0` 早退分支。进入页面后只要后端返回任何 ROI 骨架就直接渲染仓位图，无元件的仓位显示"该仓位未识别到元件"占位，**不再被"所有仓位检测完成才显示"的全屏 loading 挡住**。极端无数据情况保留"正在加载仓位信息..."提示
  - 新增 `mergeComponentDataFromServer(serverData)`：按 `slot_id` 维度把服务端最新 `components / ocr_text / ocr_confidence / bbox_px` 合并到本地，**保留本地仓位图骨架**，避免整个 `rois` 重写导致的图片闪烁
  - `loadComponentData`：首次加载用服务端数据填充骨架，后续调用走 `mergeComponentDataFromServer` 增量合并
  - **单仓同步检测** (`detectSlot`)：检测完成后直接写入 `slot.components`，原地刷新该仓位
  - **批量同步检测** (`batchDetectRequest`)：每批结束后仅更新该批 slot 的 `components`，按批渲染
  - **批量 MQ 路径**：轮询期间**每发现一个 task 结束就立即合并一次**（按 `slot_id` 粒度），不再等所有 task 跑完才一次性拉取，实现"边检测边显示"
- **后端无需改动**：`get_component_review_data` 已有完整降级链路（`component_summary` 为空时按 `slot_summary.records` 占位返回带 `slot_image_url` 的空 slot 骨架）

### 2026-08-13-2 (单仓位检测改走同步 + 分层图更新)

- **`backend/app/routers/jobs.py::detect_single_slot`**：移除 MQ 分支，**单仓位元件检测固定走同步路径**，不再调用 `enqueue_component_detect_single`，直接调用 `detect_single_slot` 并返回同步结果。批量接口 `detect_multiple_slots` 仍保留 MQ 路径与回退逻辑
- **`README.md`**：
  - "核心功能"表 "元件识别" 行补充"**单仓位检测固定走同步路径，不经 MQ**；批量检测在 MQ 启用时走异步路径"
  - "模块完成度" 表 MQ 行说明改为"**仅批次**"
  - API 接口表 `POST /api/jobs/{job_id}/detect-slot` 行同步为"固定走同步路径，**不走 MQ**"
  - "架构与目录 → 分层"图重画：浏览器请求先经"反向代理 + 负载均衡器"（开发 Vite 自定义中间件 / 生产 Nginx），再分发给 `:8018` / `:8019` / `:8020` 三个 uvicorn 实例；图中文案与 Nginx `max_fails=3 fail_timeout=10s` 配置对齐

### 2026-08-13 (负载均衡改进 + 文档同步)

- **`frontend/vite.config.js`**：自定义 `/api` 代理中间件加强负载均衡：
  - 健康探针周期从 5 秒缩短到 1 秒，被同步检测阻塞事件循环的实例可在 1~2 秒内被剔除分发池
  - 新增 `BACKEND_FAIL_COOLDOWN_MS=5000` 失败冷却机制：请求级连接错误时立即移出健康池并进入冷却，冷却期内不再向该实例分发新请求，避免把历史任务等无关请求也分给繁忙实例
  - 全部实例处于冷却时回退到全端口轮询，保证至少有一条请求路径
  - 探针日志改为状态变化时打印，避免 1 秒周期下刷屏
- **`README.md`**：将过时的「前端代理说明」小节（单端口 `:8018` 配置示例）替换为「前端代理与负载均衡」，记录多后端轮询 / 健康探测 / 失败冷却 / 回退兜底机制与生产 Nginx upstream 配置
- **清理**：从 git 跟踪中移除 5 个误跟踪的 Trae IDE 内部 spec 文档（`.trae/documents/*` 2 份 + `.trae/specs/optimize-smart-fill-and-docs/*` 3 份；目录已在 `.gitignore` 中忽略）

### 2026-08-12 (修复 detection_id 跨 job 冲突 + 文档清理)

- **严重 Bug 修复**：元件检测完后"几个小时后部分仓位数据消失"的根因——`build_detection_id(slot_id, idx)` 不含 `job_id`，不同 job 处理同一张图纸时 slot_id 相同 → detection_id 相同 → `ON CONFLICT (detection_id) DO UPDATE` 会把前一个 job 的行整体改写成后一个 job 的（连 `job_id` 也被改写），导致前一个 job 的部分仓位数据"消失"。
- **`detection_id_generator.py`**：`build_detection_id(slot_id, idx, job_id="")` 加入 job_id 前缀，输出 `{job_id}_{slot_id}_det_{idx:03d}`（≤60 字符 < VARCHAR(64)），保证跨 job 唯一。
- **调用点统一传入 job_id**：
  - `mq_consumer.py` MQ 路径
  - `slot_detection.py` `detect_single_slot` / `run_real_component_pipeline`
  - `component_review.py` `save_component_review`
- **新增回填脚本 `scripts/backfill_component_detections.py`**：从 `corrected_component_summary.json` 重建 `component_detections` 表的行（按新格式 detection_id），支持 dry-run / apply / 备份 / 单 job 指定。备份目录 `scripts/_backfill_backup/` 已在 `.gitignore` 中忽略。
- **文档清理**：删除 `frontend/README.md`（与主 README 重复）、`DEPLOYMENT.md`、`DB_SCHEMA_CHANGES.md`、`docs/DB_SCHEMA_FULL.md`（已被主 README 完整覆盖）。`.gitignore` 新增 `diag_*.py` 与 `scripts/_backfill_backup/` 忽略项。
- **FAQ 补 Q10**：detection_id 冲突现象、根因、修复步骤。

### 2026-08-11-3 (清理无用文件 + 启动脚本)

- **删除残留调试文件**：
  - `frontend_log.txt`（前端闪退排查时 npm 输出捕获，事后未清理）
  - `test_step8.bat`（调试 `start /D ... cmd /k` 路径用，无业务价值）
- **删除弃用的 consumer 启动脚本**：`scripts/run_consumer.sh` / `scripts/run_consumer.ps1`
  - 这两个脚本已被 `restart_services.bat` Step 7 取代（bat 会同步启动 consumer）
  - 保留 `backend/app/consumer_main.py` 作为手动单进程入口（README "启动 consumer" 节中保留调用方式）
- **`.gitignore` 调整**：
  - 删除 `restart_services.bat` / `restart_services.ps1` 忽略项 → 已纳入代码库跟踪，作为推荐的一键启动入口
  - 删除 `frontend_log.txt` / `test_*.bat` 等残留调试产物在仓库内外的生成（依靠 `*.log` 通用规则自动屏蔽）
- **README 同步**：
  - "启动 consumer" 节改为推荐 `.\restart_services.bat`，再保留手动 `python -m app.consumer_main` 兜底
- **git 历史**：未触及后端代码，纯文件删除 + 文档更新

### 2026-08-11-2 (MQ 消费者 8 路并行 + slot_id 全格式兜底)

- **MQ 消费者并发度从 1 提升到 8（按用户反馈选 8 worker）**：`backend/app/services/mq_consumer.py` 内置 `ThreadPoolExecutor(max_workers=8, thread_name_prefix="mq-detect")`，`_handle_one` 把阻塞式 `detect_one_slot` 丢进线程池，单 consumer 进程内 8 路豆包 API 并发；与同步路径 `detect_multiple_slots(batch_size=4)` 相比翻倍吞吐。环境变量 `MQ_DETECT_WORKERS` 可覆盖默认值
- **优雅停机**：`_shutdown_executor()` 在 `start()` 退出前的 `finally` 块里 (1) `asyncio.gather(*self._inflight, return_exceptions=True)` 等所有 in-flight task 收尾；(2) `executor.shutdown(wait=True)` 等待已提交任务结束，避免 in-flight LLM 请求被强制取消丢失
- **inflight task 追踪**：`self._inflight: set[asyncio.Task]` + `task.add_done_callback(self._inflight.discard)`，停机时准确等待
- **slot_id 兜底**：`mq_consumer._handle_one` 在 `result.get("slot_id")` 为空时，调 `_resolve_full_slot_id(job_id, roi_index, slot_index)` 从 `slot_summary` 反查全格式 `page_NNN_roi_NNN_slot_NNN`，避免退化到短格式 `roi_N_slot_N`（无法与 `bbox_map` join，导致前端 slots 为空）
- **`.env.example`** 新增 `MQ_DETECT_WORKERS=8` 配置项

### 2026-08-11 (MQ 路径与单仓位检测行为对齐 + 代码清理)

- **`spec.md`（`.trae/specs/align-mq-with-single-slot/`）落地**：
  - `backend/app/services/mq_consumer.py::_handle_one` 在 `bulk_upsert` 写库后追加两段持久化：① Redis 哈希 `slot_common_codes:{job_id}` 写入 `slot_common_code`（30 天 TTL），供 DB 路径审核读取时合并；② `component_yolo/component_summary.json` 按 `slot_id` 单 slot 增量更新（同 slot 重复检测幂等覆盖）
  - **`backend/app/services/slot_common_code_cache.py` 新增**：Redis 读写公共仓号（`put_slot_common_code` / `put_slot_common_code_bulk` / `get_slot_common_code` / `get_all_slot_common_codes`），Redis 不可用时静默降级
  - **`backend/app/services/component_match.py::read_component_summary`** 新增 `_merge_slot_common_codes`：DB 路径下补齐 `slot_common_code` 字段，优先级 Redis > JSON，缺失则留空（审核端走兜底推断）
  - **`backend/app/services/slot_detection.py::detect_single_slot` / `detect_one_slot`** 输出补齐 `slot_annotation` / `slot_common_code`；`run_real_component_pipeline` 落 json 时同步写 slot_common_code + 写 Redis
  - **`backend/app/services/component_review.py`**：`_process_detected_components` / `save_component_review` DPA/MPA/CVM/DPM 元件过滤改用类型字段(id_text/matched_mapping_key)而非描述文本，避免 'CVM' 等字样误判非 meter 元件；公共仓号归一化按 `_correct_slot_code` 处理（如 `#13g` ↔ `#13O`）；`save_component_review` 末尾同步 Redis 缓存
- **代码审查清理（38 处 `[DEBUG ...]` 日志、生产前移除）**：
  - `mq_consumer.py`：移除函数内 4 处 `import` 语句（`detect_one_slot` / `list_component_detections_by_job` / `put_slot_common_code` / `resolve_job_dir_by_id` / `write_json`），全部上移到文件顶部；删除 DB 反查调试块（`[DEBUG mq:db-verify]`）和 LLM 检测返回调试块（`[DEBUG mq:detect-return]`、`[DEBUG mq:db-prepare]`、`[DEBUG mq:redis-put]`、`[DEBUG mq:json-write]`）
  - `doubao_api_service.py`：删除单图/批量两条路径的 LLM 原始响应 dump 日志（`[DEBUG llm-response/llm-raw-content/llm-parsed-json]`、每次 dump 8000 字符）
  - `component_review.py`：删除 per-detection 调试日志（`[DEBUG meter-det/meter-filter:detect/meter-filter:review/meter-filter:save]`），改保留必要 INFO；删除路由层 `routers/jobs.py::get_component_review` 中的 slot summary 全量 dump
  - `slot_detection.py`：删除 version 探针（`[DEBUG meter-filter:probe] version=2026-08-10-v2 ...`，文件物理位置自查痕迹），删除 batch 检测中的 per-slot/per-det 调试日志
  - `slot_common_code_cache.py`：删除 Redis 命中/不可用诊断日志，保留必要的 exception 警告
  - `job_service.py`：删除每次轮询打印的任务状态 dump（`[DEBUG mq:task-poll]`）
  - `component_match.py`：删除 `_merge_slot_common_codes` 的缓存命中 dump 日志
- **影响范围**：`backend/app/services/{mq_consumer, slot_detection, component_review, component_match, doubao_api_service, job_service, slot_common_code_cache}.py` + `backend/app/routers/jobs.py`
- **未触发用户可见行为变更**：所有调试日志已被等价非调试日志或同源代码路径取代；MQ 路径与同步单仓位检测的行为差异已消除（均落 DB + 落 json + 写 Redis）

### 2026-08-11 (slot_common_code 二值化 + 仪表过滤放宽)

- **slot_common_code 识别优化**：`doubao_api_service` 新增 `_read_image_base64` 辅助方法——将仓位图先转灰度、自适应对比度拉伸、**Otsu 自适应阈值**二值化为黑白图后再编码输入 LLM（去除灰阶底纹/浅色噪声，突出文字与线条轮廓；用 Otsu 而非固定 128 阈值，避免偏亮/偏暗图把细文字抹掉），提升 LLM 对右下角公共仓号 `slot_common_code` 及元件文字的识别准确率；单图路径 `extract_components_from_image` 与多图批量路径 `extract_components_multi_slot` 均统一走该辅助方法，并打印「仓位图二值化已生效」日志（含阈值与图幅）；PIL 不可用或解码失败时自动回退原始图片编码并打 warning，不影响主流程
- **DPA/MPA/CVM/DPM 过滤放宽（MQ + 实时同步生效）**：`component_review._process_detected_components` 中的仪表过滤条件去除 `is_fallback` 限制，只要 DPA/MPA/CVM/DPM 元件的 `top_left_corner` 等于该仓位公共仓号（`slot_common_norm`）即过滤；同时覆盖 MQ 路径（`detect_one_slot`）与实时检测路径（前端点"确认并继续"），并同步更新上方注释
- **detect_single_slot 过滤后回写 DB**：`detect_single_slot` 在 `_process_detected_components` 过滤完成后，按 `(job_id, slot_id)` 调用新增的 `component_detection_repository.delete_by_slot` 删除该 slot 旧 `component_detections` 行，再 `bulk_upsert` 当前过滤后的元件明细——保证前端审核页 DB 路径读到的就是当前过滤后的结果，不再依赖"先读到旧数据再过滤"的兜底链路；DB 写失败降级为 warning，不影响 `component_summary.json` 增量落盘
- **批量流水线过滤对齐**：`detect_multiple_slots` 多图批路径原本用 `if not comp.get("is_fallback"): kept_multi.append(comp); continue` 反向条件，导致**任何情况下都不会进入 `_is_meter and tlc==common` 过滤分支**（这是上一轮保留方案 B 时写反的逻辑）；改为只看 `_is_meter and tlc == slot_common_norm`，并加 INFO 日志。`run_real_component_pipeline` 落库路径去掉 `_pipeline_is_fallback` 前置，与 MQ 共用的 `_process_detected_components` / `detect_multiple_slots` 单图路径行为对齐
- **save_component_review 改为增量 merge**：旧逻辑用 `component_summary["roi_results"] = []` + 整体重建 + `bulk_upsert(flat_detections)`，会清空前端没传的 slot 的数据（典型场景：前端审核页因 Pinia 缓存/DB 路径只看到部分 slot）。改为以 raw `component_summary.json` 为基底，按 `slot_id` 建索引后只覆盖前端传来的 slot，前端没传的 slot 重新挂回 `roi_results` 保留原状；DB 双写也对应改为「仅对 incoming_slot_ids 做 delete_by_slot + bulk_upsert」，不会清空其他 slot 的历史数据
- **DB 写入原子化（修复 DB 数据凭空消失）**：`delete_by_slot` 之前立即 `commit`，但 `bulk_upsert` 失败时 `session.rollback()` 只能回滚 upsert，不能回滚已 commit 的 delete——导致 `save_component_review` / `detect_single_slot` 在 DB 写入失败时**只剩 delete 生效、upsert 被回滚**，slot 数据凭空消失。改为 `delete_by_slot(commit=False)`，让 delete 与 bulk_upsert 共用同一事务，任一步骤失败都整体回滚，slot 旧数据保留。`save_component_review` 双写 DB 状态独立 INFO 日志，便于排查写入失败

### 2026-08-10 (style 字段修复 + LLM 与基色解耦)

- **根因**：黑底白字基色任务被识别为 `白底红字`，因 LLM 在 prompt 中按基色直接输出 4 枚举，方向错配后被旧 `_resolve_final_style` 收敛到 `黑底白字`，红字信号丢失
- **`doubao_api_service.py`**：`_build_slot_annotation_rule(jobs_style)` 严格约束 LLM **只输出 `有` / `无` 标志**，禁止输出 `白底红字`/`白底黑字`/`红底白字`/`黑底白字` 颜色枚举；JSON schema 与字段说明同步只显示 `有`/`无`；单图/批量两条 prompt 路径同步改造
- **`component_match.py`**：新增 `_STYLE_VALUES` / `_normalize_jobs_style` / `_style_matches_base` / `_resolve_final_style` 集中到公共模块；`_resolve_final_style` 兜底降级：LLM 若仍按训练强先验输出 4 枚举，按"含红字语义"降级为 `有`/`无`，**丢弃 LLM 颜色信息**后按 jobs.style 基色翻译——`白底红字`/`红底白字` → 有；`白底黑字`/`黑底白字` → 无
- **`component_review.py`**：删除本地 `_resolve_final_style`/`_STYLE_VALUES`，从 component_match 导入（避免与 excel_export 循环依赖）；`get_component_review_data` / `save_component_review` 对历史 `det.style` 加 `_style_matches_base` 方向校验，与基色不符则回退到 slot 级 style
- **`component_detection_repository.py`**：落库白名单从旧 3 枚举 (`白底红字`/`白底橘字`/`白底黑字`) 改为新 4 枚举 (`白底红字`/`白底黑字`/`红底白字`/`黑底白字`)，与 DB CHECK 约束一致
- **`excel_export.py`**：slot_style 用 `_resolve_final_style` 翻译 LLM 的"有/无"标志；det_style 增加方向校验兜底；旧 3 枚举硬编码删除
- **`slot_detection.py`**：`detect_single_slot` / `detect_multiple_slots` / `run_real_component_pipeline` 三处 LLM 调用均传入 `jobs_style` 参数，prompt 按基色动态生成
- **`ComponentReviewView.vue`**：编辑表单风格下拉选项对齐 4 枚举（删除已废弃的"白底橘字"）
- **docs**：§1.6 同步描述 LLM "有/无" 严格约束 + 后端降级兜底

### 2026-08-07 (MQ 队列堆积三连修复)

- **`requirements.txt` 缺 `openai`**：`doubao_api_service` 用 OpenAI 兼容 SDK 调豆包，但 `requirements.txt` 漏写，新部署环境装依赖后 `import openai` 直接 `ModuleNotFoundError`。`detect_single_slot` 的 API service 初始化 try/except 把异常**静默吞掉**，任务被标 `succeeded` 但 `detection_count=0`，前端看似无元件。修复：`pip install "openai>=1.40,<2"`（已装 `openai-1.109.1`）并在 `requirements.txt` 显式声明；`slot_detection.py` 初始化失败分支新增 `logger.error(..., exc_info=True)`，下次同类问题不会再静默成功
- **MQ DLX 参数不匹配 (`PRECONDITION_FAILED`)**：consumer 端 `ensure_dlx()` 用 `arguments={"x-dead-letter-exchange": dlx_name}` 声明 v2 队列，但 producer 端 `mq_producer.publish_component_detect` 用裸 `declare_queue(queue, durable=True)` 重复声明，broker 端参数不一致触发 `PRECONDITION_FAILED`，publish 失败回退到同步路径。修复：producer 端也带上 `x-dead-letter-exchange` 参数，与 consumer 端对齐；详见 [mq_producer.py](backend/app/services/mq_producer.py)
- **uvicorn `--reload` 误杀 consumer**：开发时启动 uvicorn 加了 `--reload`，watchdog 监控 `backend/app/` 下的文件改动，一旦改代码就重启进程树，**独立运行的 consumer 进程被牵连误杀**，表现为 RabbitMQ 队列 `consumers=0`、`ready` 一直涨。修复：用普通模式启动 uvicorn（去掉 `--reload`），改代码后手动重启；README "快速开始" 与 "MQ 进程管理" 小节加入明确警告
- **`.env` 缺 DLX/重试变量**：`.env.example` 里 `MQ_DLX_EXCHANGE` / `MQ_DLQ` / `MQ_QUEUE_V2` / `MQ_PUBLISH_RETRY_*` 等变量在用户 `.env` 中缺失，仅默认值生效。已补齐到 `.env`，下次重启 HTTP/consumer 时生效
- **代码清理**：删除临时诊断脚本 `data/check_tasks.py` / `data/diag_detect.py`、临时文件 `data/queue.json` / `data/test_output.xlsx`；删除一次性硬编码用户路径的脚本 `scripts/migrate_files.py`

### 2026-08-07 (修复：MQ 元件检测结果前端不显示)

- **根因**：MQ consumer 写入 `component_detections` 的 `slot_id` 使用短格式 `roi_1_slot_2`（fallback），而 `slot_summary` 的 bbox_map key 为全格式 `page_001_roi_001_2`，`component-review` join 时命名空间不一致 → slots 为空 → 前端"已选 0 个仓位"
- **`slot_detection.py`**：`detect_single_slot` 从 slot_summary 解析真实 `roi_id`（按 `roi_index` 匹配）生成全格式 slot_id（`page_001_roi_001_slot_002`）；`detect_one_slot` 优先取内部返回的 `data.slot_id`
- **`component_match.py`**：`read_component_detections` 的 slot_id 解析兼容全格式/短格式；`read_slot_detections` 的 roi_index 解析兼容 `page_001_roi_001`
- **`component_review.py`**：`get_component_review_data` 从 slot_summary 补齐 DB 路径缺失的 `roi_png_path`
- **数据迁移**：`job_20260807_083939_568cb0` 的 14 行短格式 slot_id 已 UPDATE 为全格式
- **验证**：`GET /api/jobs/{job}/component-review` 返回 `page_001_roi_001` + 2 个 slot，`slot_002` 含 14 个元件

### 2026-08-06 (元件检测 RabbitMQ 异步化，可选)

- **MQ 客户端与降级机制**：新增 `backend/app/core/mq_client.py`，懒加载、`connect()`/`close()`/`is_connected`，连接失败返回 `None`；`AppContext.mq_config` / `mq` 属性对齐 Redis；`main.py` 启动日志同步打印 MQ 状态
- **新增 `cabinet_extra.component_detection_tasks` 表**：ORM `ComponentDetectionTask` + `DB_SCHEMA` + `component_detection_task_repository.py`（insert / mark_running / mark_succeeded / mark_failed / mark_cancelled / get_by_task_id / list_by_job）；CHECK 约束 `status IN ('queued','running','succeeded','failed','cancelled')`
- **`detect_one_slot` 纯函数**：在 `slot_detection.py` 中抽出 MQ consumer 友好的同步入口（基于 `detect_single_slot`），返回 `{slot_id, components, elapsed_sec}`
- **Producer**：新增 `mq_producer.publish_component_detect`（落 DB → publish，UUID4 hex task_id，durable + persistent message）；`job_service.enqueue_component_detect_single` / `enqueue_component_detect_batch`；HTTP 接口在 MQ 启用时入队、否则保留同步分支并按失败自动回退
- **Consumer**：新增 `mq_consumer.ComponentDetectConsumer.start`，循环 `basic_consume`，按消息调用 `detect_one_slot` → `bulk_upsert component_detections` → mark_succeeded/mark_failed；注册 SIGTERM/SIGINT 优雅停机；断连后按 `MQ_RECONNECT_*` 重连，超出后退出由 systemd/docker 拉起
- **Consumer 进程入口**：新增 `backend/app/consumer_main.py`（`python -m app.consumer_main`），新增 `scripts/run_consumer.sh` / `scripts/run_consumer.ps1`
- **HTTP 新接口**：`GET /api/jobs/{id}/detect-tasks/{task_id}`（按 task_id 查询状态，前端轮询用）、`POST /api/jobs/{id}/detect-tasks/{task_id}/cancel`（可选取消能力）；`detect-slot`/`detect-slots` 在 MQ 启用时返回 `{mode:"queued", task_id|tasks:[...]}`
- **配置**：`.env.example` 新增 9 个 `MQ_*` 变量，默认 `MQ_ENABLED=false` 保留旧行为；README 增加 "MQ 异步元件检测" 章节、数据库表 7 说明、API 表格补充 detect-tasks 接口
- **不破坏现有部署**：`MQ_ENABLED=false` 时所有路径不变；MQ 临时不可用时 HTTP 自动回退到同步

### 2026-08-06 (数据库迁库：明细持久化)

- **`component_detections` 元件明细表入库**（DDL 待运维执行，见 `docs/DB_MIGRATION_component_detections.md`）：
  - 移除 `cabinet_extra.jobs` 三列 `slot_summary_path` / `component_summary_path` / `ocr_summary_path`（代码层全部清理，DDL 待执行）
  - 新增 `cabinet_extra.component_detections` 表，承载 `corrected_component_summary.json` 平铺后的每个检测元件一行
  - ORM 新增 `ComponentDetection`（`backend/app/models/orm.py`），`DB_SCHEMA` 同步
  - 新增 `backend/app/repositories/component_detection_repository.py`，提供 `bulk_upsert`（`INSERT ... ON CONFLICT (detection_id) DO UPDATE` 幂等）/ `list_by_job` / `delete_by_job`
  - `save_component_review()` 写 JSON 的同时 `bulk_upsert` 元件明细（DB 失败仅 warn）
  - 新增 `read_component_detections()` 从 DB 读出组装为 `roi_results[].slot_results[].detections[]`
  - `read_component_summary()` 改为三段式优先级：DB → `component_summary.json` → `corrected_component_summary.json`
  - 新增 `scripts/backfill_component_detections.py`（`--dry-run` / `--apply` 500 行/批幂等回填）
- **`slot_detections` 仓位明细表入库**（DDL 待运维执行，见 `docs/DB_MIGRATION_slot_detections.md`）：
  - 新增 `cabinet_extra.slot_detections` 表，承载 `slot_summary.json`（raw）/ `corrected_slot_summary.json`（corrected）/ `slot_review.json`（decision）平铺
  - `version` 枚举：`raw` / `corrected` / `decision`；`decision` 行使用 `roi_id='__decision__'`, `slot_index=0` 标记一个 job 仅一行的整体决策
  - 4 个 CHECK 约束（version / bbox / confidence / decision）+ UNIQUE `(job_id, roi_id, slot_index, version)`
  - ORM 新增 `SlotDetection`，`DB_SCHEMA` 同步；新增 `slot_detection_repository.py`
  - `save_slot_review()` 在写 JSON 同时 `bulk_upsert` corrected + decision 两版本
  - 新增 `_sync_slot_summary_to_db()` 在 YOLO 跑完后入 raw 版本
  - `read_slot_summary()` / `get_slot_review_payload()` 改为四段优先级：DB.corrected → DB.raw → corrected JSON → raw JSON
  - 新增 `scripts/backfill_slot_detections.py`（幂等回填）
- **README 同步**：目录树补充新文件、API 表格补充 `/api/jobs/{id}/slot-result` / `component-result`、数据库章节按真实库类型（VARCHAR/TIMESTAMPTZ/DOUBLE PRECISION）重写、配置章节增加 Redis 全部环境变量与 `proxy.http` 内置代理说明、常见问题补充迁库与回填 FAQ

### 2026-08-05 (下午)

- **Swagger UI / ReDoc 可访问**：基于 FastAPI 内置 OpenAPI，`/docs`、`/redoc`、`/openapi.json` 默认在开发环境暴露；生产环境默认关闭，需 `SWAGGER_ENABLED=true` 开启；`/openapi.json` 始终可用
- **环境区分 (`APP_ENV`)**：新增 `development` / `production` 两种模式，影响 CORS 白名单、日志级别（production 自动降级 DEBUG → INFO 并 warning）、启动日志（production 屏蔽数据库/Redis 密码）、Swagger 暴露；新增 `CORS_ALLOWED_ORIGINS` 配置；详见 README"环境区分"小节
- **README 与代码一致性核对**：补齐目录树（新增 `llm_json_parser.py`）、API 接口（新增 PUT/DELETE `/api/component-mapping/{item_id}`）、配置项（新增 `APP_ENV`、`SWAGGER_ENABLED`、`CORS_ALLOWED_ORIGINS`、`STORAGE_ROOT_DIR`、`PREVIEW_DPI`、`EXPORT_DPI`、`POLL_INTERVAL_MS`、`LOG_LEVEL`）；`ocr_summary_path` 字段标注"未使用，待删除"（本次不动 DB schema）

### 2026-08-05 (上午)

- **LLM JSON 解析抽工具类**：将原 `doubao_api_service._extract_json_from_response` 的 10 行手写解析逻辑迁移至新模块 `backend/app/utils/llm_json_parser.py`（含 `parse_llm_json` / `try_parse_llm_json` / `LLMJSONParseError`）；补强容错：剥离 Markdown 代码块（` ```json ... ``` ` 与裸 ` ``` ` 两种）、去除 `//` 行注释和 `/* */` 块注释、修复末尾多余逗号、用括号配对定位首个完整 JSON 子串（支持 `{}` 与 `[]`）；`doubao_api_service` 改为委托调用，调用方代码与"失败返回 None"语义保持不变
- **L1/L2/L3 母线标识样式区分规则**：当映射表中同一母线标识存在多个样式变体（如 `L1（实心圆元件）` 与 `L1（空心圆元件）`），新增 Prompt + 后处理双重保证：① Prompt 层 `_build_style_disambiguation_rule` 自动检测映射表中的样式变体并动态追加"按图中样式选择完整键名"规则（单图/多图路径均生效）；② 后处理层 `_post_validate_matches` 新增规则 4 `_resolve_style_variant`，按 `matched_mapping_key` / `review_reason` / `specification` / `id_text` 中的样式关键词（实心/填充/solid/filled 与 空心/描边/hollow/open）挑选最匹配变体，无任何线索时默认首变体并 warning，找不到变体时退回裸键；③ `fill_mapping_details` 多候选前缀匹配改用 `_pick_style_candidate_from_list` 按样式挑选，避免盲目选首候选丢失样式区分
- **修复正则词边界 bug**：`_resolve_style_variant` 最初用 `\b` 匹配母线标识后缀边界，Python `re` 在 ASCII 与中文之间不构成词边界，导致 `L1空心圆` 这类键匹配失败；改用显式 lookahead `(?=[^A-Za-z0-9]|$)` 修复
- **修复 `fill_mapping_details` 多候选匹配回写 bug**：原代码多候选前缀匹配只更新局部变量 `matched_key`，未回写到 `comp["matched_mapping_key"]`，导致字段停留在原始裸键；新增 `comp["matched_mapping_key"] = best_candidate` 同步

### 2026-08-04

- **ORM 对齐远程库真实结构（Task 6 收尾）**：远程库 `cabinet_extra.jobs` 表共 17 列，**无** `pipeline_mode`/`error_message` 列（属主 postgres，应用用户无 DDL 权限）。按"不改数据库、改代码"原则，从 `models/orm.py` 与 `models/database.py` DB_SCHEMA 中移除这两列，同步清理 `to_dict()`/`contract_job_meta`/`pipeline_service` 中的对应读取；mock/real 模式改由 `ctx.pipeline_mode`（`PIPELINE_MODE` 环境变量 / config 驱动）判定，YOLO 不可用降级信息改走 `logger.warning`；删除临时探查脚本与 `sql/alter_jobs_add_columns.sql`。验证：`GET /api/jobs` 返回 200（107 条，响应无 pipeline_mode 键），`POST /api/jobs/{id}/process` 正确返回 404 NotFoundError（不再被 UndefinedColumn 500 掩盖）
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