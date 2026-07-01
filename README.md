# UI ROI Extraction System

基于YOLO和OCR的电气设备UI区域提取系统，用于从电气设备图纸中自动识别和提取仓位信息及元件参数。

## 技术栈

### 后端
- **框架**: FastAPI
- **语言**: Python 3.10+
- **模型**: YOLOv8 (Ultralytics), PaddleOCR
- **数据库**: PostgreSQL
- **Excel导出**: openpyxl

### 前端
- **框架**: Vue 3
- **构建工具**: Vite
- **路由**: Vue Router
- **UI**: Element Plus

## 功能特性

- **仓位检测**: 使用YOLO模型自动检测电气设备中的仓位区域
- **元件识别**: 识别仓位内的电气元件（断路器、隔离开关等）
- **OCR提取**: 使用PaddleOCR提取元件参数信息
- **人工审核**: 支持人工审核和修正识别结果
- **Excel导出**: 将提取结果导出为Excel表格
- **标注工具**: 提供ROI区域标注工具

## 项目结构

```
├── backend/                    # 后端服务
│   ├── app/
│   │   ├── core/              # 核心模块（配置、工具）
│   │   ├── models/            # 数据模型
│   │   ├── modules/           # 业务模块
│   │   │   ├── fusion_ocr/    # OCR融合处理
│   │   │   └── verify_slots/  # 仓位验证
│   │   ├── repositories/      # 数据访问层
│   │   ├── routers/           # API路由
│   │   ├── services/          # 业务服务
│   │   └── main.py            # 入口文件
│   └── requirements.txt       # 依赖列表
├── frontend/                  # 前端应用
│   ├── src/
│   │   ├── api/               # API接口
│   │   ├── router/            # 路由配置
│   │   ├── views/             # 页面组件
│   │   ├── App.vue            # 根组件
│   │   └── main.js            # 入口文件
│   └── package.json           # 前端依赖
├── config/                    # 配置文件（已排除）
├── models/                    # 模型权重（已排除）
└── data/                      # 运行数据（已排除）
```

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- GPU (NVIDIA CUDA) - 用于YOLO和OCR模型推理

### 后端安装

```bash
# 创建虚拟环境
python -m venv .venv

# 激活虚拟环境
# Windows
.venv\Scripts\activate
# Linux/Mac
source .venv/bin/activate

# 安装依赖
pip install -r backend/requirements.txt
```

### 前端安装

```bash
cd frontend
npm install
```

### 运行服务

```bash
# 后端服务
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 前端服务（新终端）
cd frontend
npm run dev
```

## API接口

| 接口 | 方法 | 描述 |
|------|------|------|
| `/api/jobs` | GET | 获取任务列表 |
| `/api/jobs` | POST | 创建新任务 |
| `/api/jobs/{job_id}` | GET | 获取任务详情 |
| `/api/jobs/{job_id}/upload` | POST | 上传文件 |
| `/api/jobs/{job_id}/process` | POST | 执行处理流程 |
| `/api/rois/{job_id}` | GET | 获取ROI列表 |

## 状态流转

```
uploaded → annotating → queued → processing_slot_yolo → waiting_slot_review
                                                        → pending_slot_detection
                                    → processing_component_yolo → ocr_context_binding
```

## 配置说明

### 环境变量

数据库连接通过环境变量配置：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DB_HOST` | 数据库主机 | localhost |
| `DB_PORT` | 数据库端口 | 5432 |
| `DB_NAME` | 数据库名称 | ui_extract_roi |
| `DB_USER` | 数据库用户名 | postgres |
| `DB_PASSWORD` | 数据库密码 | (空) |
| `DB_SSLMODE` | SSL模式 | prefer |

### 配置文件

配置文件位于 `config/config.yaml`，包含以下主要配置：

- **模型路径**: YOLO和OCR模型文件路径
- **数据存储路径**: 上传文件和处理结果存储路径
- **应用配置**: 预览/导出DPI、流水线模式等

## 注意事项

1. YOLO和OCR模型需要GPU支持
2. 模型权重文件较大，需单独下载放置到 `models/` 目录
3. 首次运行需确保数据库已配置且权限正确
4. 数据库需创建 `jobs` 和 `rois` 两张表（应用启动时自动创建）

## License

MIT License