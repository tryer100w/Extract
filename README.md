# UI ROI Extraction System

基于YOLO和Doubao大模型API的电气设备UI区域提取系统，用于从电气设备图纸中自动识别和提取仓位信息及元件参数。

## 技术栈

### 后端
- **框架**: FastAPI
- **语言**: Python 3.10+
- **模型**: YOLOv8 (Ultralytics)
- **大模型**: Doubao Seed 2.0 Mini API
- **数据库**: PostgreSQL
- **Excel导出**: openpyxl

### 前端
- **框架**: Vue 3
- **构建工具**: Vite
- **路由**: Vue Router
- **UI**: Element Plus
- **状态管理**: Pinia

## 功能特性

- **仓位检测**: 使用YOLO模型自动检测电气设备中的仓位区域
- **元件识别**: 调用Doubao大模型API识别仓位内的电气元件（断路器、隔离开关等）
- **元件映射表**: 支持通过映射表自动匹配元件参数，line1-line4自动填充
- **智能匹配**: 大模型返回matched_mapping_key，后端优先使用该key查表
- **人工审核**: 支持人工审核和修正识别结果
- **人工新增仓位**: 支持在仓位审核界面手动绘制并添加新仓位
- **Excel导出**: 将提取结果导出为Excel表格
- **标注工具**: 提供ROI区域标注工具，支持撤销/恢复操作
- **PDF预览**: 支持上传PDF文件并预览
- **网络代理**: 支持配置代理服务器访问外部API
- **一键重启**: 提供restart_services.bat脚本快速重启前后端服务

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
│   │   │   └── doubao_api_service.py   # Doubao API调用
│   │   └── main.py            # 入口文件
│   ├── data/                  # 运行数据（git忽略）
│   │   └── runtime_data/      # 任务运行时数据
│   ├── models/                # 模型权重（git忽略）
│   └── requirements.txt       # 依赖列表
├── frontend/                  # 前端应用
│   ├── src/
│   │   ├── api/               # API接口
│   │   ├── router/            # 路由配置
│   │   ├── store/             # 状态管理
│   │   ├── views/             # 页面组件
│   │   ├── App.vue            # 根组件
│   │   └── main.js            # 入口文件
│   └── package.json           # 前端依赖
├── config/                    # 配置文件
│   ├── config.yaml            # 主配置文件
│   └── 元件映射表.md           # 元件映射表
├── .env.example               # 环境变量示例
├── .gitignore                 # Git忽略规则
├── PROJECT_STRUCTURE.md       # 项目结构说明
├── DEPLOYMENT.md              # 部署说明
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
DB_NAME=FSLSystem_dev
DB_USER=FSL_user
DB_PASSWORD=your_password

ARK_API_KEY=your_doubao_api_key
```

### 运行服务

```bash
# 后端服务
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload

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
| `/api/jobs/{job_id}/slot-review` | GET | 获取仓位审核数据 |
| `/api/jobs/{job_id}/slot-review` | POST | 保存仓位审核结果 |
| `/api/jobs/{job_id}/component-review` | GET | 获取元件审核数据 |
| `/api/jobs/{job_id}/component-review` | POST | 保存元件审核结果 |
| `/api/jobs/{job_id}/detect-slot` | POST | 单仓位检测 |

## 元件映射表

元件映射表位于 `config/元件映射表.md`，包含71条元件定义。映射表格式：

- **文字信息**: 元件标识（如 `800A TPN D.O.T. MCCB`）
- **Line1-Line4**: 工牌文字内容
- **备注**: 特征描述和位置信息

匹配流程：
1. 大模型识别元件文字信息
2. 返回 `matched_mapping_key` 字段
3. 后端使用该key查表，自动填充line1-line4
4. 支持电流数值自动替换（如识别到800A则替换映射表中的数值）

## 状态流转

```
uploaded → processing_slot_yolo → waiting_slot_review → processing_component_yolo → waiting_component_review → completed
```

## 配置说明

### 环境变量

数据库连接通过环境变量配置：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DB_HOST` | 数据库主机 | 10.231.52.140 |
| `DB_PORT` | 数据库端口 | 15432 |
| `DB_NAME` | 数据库名称 | FSLSystem_dev |
| `DB_USER` | 数据库用户名 | FSL_user |
| `DB_PASSWORD` | 数据库密码 | (空) |
| `ARK_API_KEY` | Doubao API密钥 | (空) |
| `FORCE_CPU` | 强制使用CPU | 1 |

### 配置文件

配置文件位于 `config/config.yaml`，包含以下主要配置：

- **模型路径**: YOLO模型文件路径
- **数据存储路径**: 上传文件和处理结果存储路径
- **应用配置**: 预览/导出DPI、流水线模式等
- **Doubao API配置**: API端点和超时设置
- **代理配置**: 网络代理服务器设置

## 注意事项

1. 需要配置Doubao API密钥才能使用元件识别功能
2. YOLO模型权重文件较大，需单独下载放置到 `models/slot_yolo/` 和 `models/component_yolo/` 目录
3. 首次运行需确保数据库已配置且权限正确
4. 数据库需创建 `cabinet_extra.jobs` 和 `cabinet_extra.rois` 表
5. 调用Doubao API需要配置网络代理

## License

MIT License

## 更新日志

### 2026-07-29

- **18:30** - 删除智能填充功能：所有未匹配映射表的元件不再调用智能填充 API，直接保留原始识别结果（未匹配到的元件不会在前端展示，智能填充无实际意义）
- **18:00** - 非元件标识过滤优化：在 `fill_mapping_details` 中对四个文字字段全空的元件标记为"非元件标识"，前端 `ComponentReviewView` 过滤不展示
- **17:30** - 数据库自增 ID 修复：`replace_page_rois` 改为手动分配 ID，解决 SERIAL 序列不同步导致的主键冲突（`psycopg2.errors.UniqueViolation`）
- **17:00** - 前端超时修复：`detectSlot` API 接口超时从 60s 延长至 300s（5分钟），解决豆包 Seed 1.6 视觉 API 检测耗时导致的 `timeout60000ms` 错误
- **16:00** - 元件审核备注优化：匹配成功时显示原始识别文字和匹配项（格式：`已在元件映射表中找到匹配（识别文字：L.T.，匹配：LAMP TEST）`）
- **15:30** - 模糊匹配规则调整：连续匹配字符数从 3 个改为 2 个（`_has_consecutive_match` 和 `_has_chinese_consecutive` 的默认 `min_len` 参数改为 2）
- **15:00** - Prompt 优化：新增规则 `15. 被矩形包围的'A'和'V'不要识别为电流表和电压表`，防止误导
- **14:00** - 标注功能简化：移除标注类型下拉框，所有标注统一使用 `Component` 类型
- **13:00** - 坐标修改按钮移除：删除 `SlotReviewView` 中的"修改坐标"按钮及相关模态框和逻辑
- **12:00** - 代码审查修复：删除所有 `console.log` 调试语句（`AnnotateView`/`SlotReviewView`/`ComponentReviewView`），合并 `deleteAnnotation` 重复函数，移除未使用的导入
- **11:00** - 映射管理入口调整：`App.vue` 中"映射管理"移至顶栏按钮，不再放在下拉菜单中
- **10:00** - UI 优化：`ComponentReviewView` 空状态提示改为"正在调用LLM进行检测，请稍后......"，移除"跳过并查看结果"按钮