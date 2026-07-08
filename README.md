# UI ROI Extraction System

基于YOLO和外部大模型API的电气设备UI区域提取系统，用于从电气设备图纸中自动识别和提取仓位信息及元件参数。

## 技术栈

### 后端
- **框架**: FastAPI
- **语言**: Python 3.10+
- **模型**: YOLOv8 (Ultralytics)
- **大模型**: MiniMax M3 API
- **数据库**: PostgreSQL
- **Excel导出**: openpyxl

### 前端
- **框架**: Vue 3
- **构建工具**: Vite
- **路由**: Vue Router
- **UI**: Element Plus

## 功能特性

- **仓位检测**: 使用YOLO模型自动检测电气设备中的仓位区域
- **元件识别**: 调用MiniMax大模型API直接识别仓位内的电气元件（断路器、隔离开关等）
- **人工审核**: 支持人工审核和修正识别结果
- **Excel导出**: 将提取结果导出为Excel表格
- **标注工具**: 提供ROI区域标注工具
- **PDF预览**: 支持上传PDF文件并预览

## 项目结构

```
├── backend/                    # 后端服务
│   ├── app/
│   │   ├── core/              # 核心模块（配置、工具）
│   │   ├── models/            # 数据模型
│   │   ├── modules/           # 业务模块
│   │   │   ├── fusion_ocr/    # OCR融合处理（已弃用）
│   │   │   └── verify_slots/  # 仓位验证
│   │   ├── repositories/      # 数据访问层
│   │   ├── routers/           # API路由
│   │   ├── services/          # 业务服务
│   │   │   └── minimax_api_service.py  # MiniMax API调用
│   │   └── main.py            # 入口文件
│   ├── data/                  # 运行数据（git忽略）
│   │   └── runtime_data/      # 任务运行时数据
│   ├── models/                # 模型权重（git忽略）
│   │   └── paddleocr/         # OCR模型（已弃用）
│   └── requirements.txt       # 依赖列表
├── frontend/                  # 前端应用
│   ├── src/
│   │   ├── api/               # API接口
│   │   ├── router/            # 路由配置
│   │   ├── views/             # 页面组件
│   │   ├── App.vue            # 根组件
│   │   └── main.js            # 入口文件
│   └── package.json           # 前端依赖
├── config/                    # 配置文件
│   ├── config.yaml            # 主配置文件
│   └── 标准元件映射表.md       # 元件映射表
├── .env.example               # 环境变量示例
├── .gitignore                 # Git忽略规则
└── README.md                  # 项目说明
```

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+
- PostgreSQL 13+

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

### 环境配置

复制 `.env.example` 为 `.env` 并配置数据库连接：

```bash
cp .env.example .env
```

编辑 `.env` 文件：

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=ui_extract_roi
DB_USER=postgres
DB_PASSWORD=your_password
DB_SSLMODE=prefer

MINIMAX_API_KEY=your_minimax_api_key
MINIMAX_GROUP_ID=your_minimax_group_id
```

### 运行服务

```bash
# 后端服务
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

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
| `/api/jobs/{job_id}/pages/{page_index}/preview` | GET | 预览页面 |
| `/api/rois/{job_id}` | GET | 获取ROI列表 |
| `/api/rois/{job_id}` | POST | 保存ROI标注 |
| `/api/rois/{job_id}/slot-review` | POST | 保存仓位审核结果 |

## 状态流转

```
uploaded → waiting_slot_review → waiting_component_review → completed
              ↑                    ↑
              │                    │
        YOLO仓位检测          MiniMax元件识别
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
| `MINIMAX_API_KEY` | MiniMax API密钥 | (空) |
| `MINIMAX_GROUP_ID` | MiniMax Group ID | (空) |

### 配置文件

配置文件位于 `config/config.yaml`，包含以下主要配置：

- **模型路径**: YOLO模型文件路径
- **数据存储路径**: 上传文件和处理结果存储路径
- **应用配置**: 预览/导出DPI、流水线模式等
- **MiniMax API配置**: API端点和超时设置

## 注意事项

1. 需要配置MiniMax API密钥才能使用元件识别功能
2. YOLO模型权重文件较大，需单独下载放置到 `models/slot_yolo/` 目录
3. 首次运行需确保数据库已配置且权限正确
4. 数据库需创建 `cabinet_extra.jobs` 和 `cabinet_extra.rois` 表

## License

MIT License