# UI Extract ROI 部署指南

## 一、项目结构

```
ui-extract-roi-3/
├── backend/              # 后端服务（FastAPI）
│   ├── app/
│   │   ├── main.py      # 应用入口
│   │   ├── core/        # 核心配置
│   │   ├── models/      # 数据模型
│   │   ├── modules/     # 业务模块（fusion_ocr、verify_slots）
│   │   ├── routers/     # API 路由
│   │   ├── services/    # 业务逻辑
│   │   └── repositories/# 数据访问
│   ├── data/            # 运行时数据
│   └── requirements.txt
├── frontend/             # 前端服务（Vue3）
│   ├── src/             # 源代码
│   ├── nginx.conf       # Nginx 配置
│   └── package.json
├── config/               # 配置文件
│   ├── config.yaml      # 主配置
│   └── 元件映射表.md     # 元件映射表
├── models/               # AI 模型文件（git忽略）
│   ├── slot_yolo/       # 仓位检测模型
│   ├── component_yolo/  # 元件检测模型
│   └── paddleocr/       # OCR 模型（已弃用）
├── .env.example         # 环境变量示例
├── .gitignore           # Git 忽略规则
├── README.md            # 项目说明
├── PROJECT_STRUCTURE.md # 项目结构说明
└── DEPLOYMENT.md        # 部署指南
```

## 二、环境要求

### 2.1 软件要求
- **操作系统**: Linux (Ubuntu 20.04/22.04 推荐) 或 Windows 10/11
- **Python**: 3.10+
- **Node.js**: 18+
- **PostgreSQL**: 13+

### 2.2 数据库配置

需要在 PostgreSQL 中创建 `cabinet_extra` schema 并创建以下表：

```sql
CREATE SCHEMA IF NOT EXISTS cabinet_extra;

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

CREATE TABLE cabinet_extra.rois (
    id SERIAL PRIMARY KEY,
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

## 三、部署前准备

### 3.1 配置环境变量

复制 `.env.example` 为 `.env` 并配置数据库连接：

```bash
cp .env.example .env
```

编辑 `.env` 文件：

```env
# 数据库配置
DB_HOST=10.231.52.140
DB_PORT=15432
DB_NAME=FSLSystem_dev
DB_USER=FSL_user
DB_PASSWORD=your_password

# MiniMax API 配置
MINIMAX_API_KEY=your_minimax_api_key
MINIMAX_GROUP_ID=your_minimax_group_id

# 强制使用 CPU（无 GPU 环境）
FORCE_CPU=1
```

### 3.2 检查配置文件

编辑 `config/config.yaml`：

```yaml
app:
  pipeline_mode: "real"  # mock（测试）或 real（生产）
  preview_dpi: 120
  export_dpi: 450

storage:
  root_dir: "backend/data/runtime_data"

pipeline:
  slot_confidence: 0.25
  slot_imgsz: 1280

models:
  slot_yolo_model: "models/slot_yolo/best.pt"
  component_yolo_model: "models/component_yolo/best.pt"

minimax:
  api_key: "${MINIMAX_API_KEY}"
  group_id: "${MINIMAX_GROUP_ID}"
  api_endpoint: "https://api.minimax.chat/v1/text/chatcompletion"
  timeout: 60
  retry_max: 3

proxy:
  http_proxy: "http://58.220.95.32:80"
  https_proxy: "http://58.220.95.32:80"
```

## 四、开发环境部署

### 4.1 后端部署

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

# 启动后端服务
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 4.2 前端部署

```bash
# 进入前端目录
cd frontend

# 安装依赖
npm install

# 启动前端服务
npm run dev
```

### 4.3 验证部署

**测试后端 API：**
```bash
curl http://localhost:8000/api/health

# 应该返回：
# {"status":"ok"}
```

**访问前端页面：**
```
浏览器打开：http://localhost:3000
```

## 五、生产环境部署

### 5.1 后端部署

使用 systemd 管理后端服务：

```bash
sudo vim /etc/systemd/system/ui-extract-roi.service
```

```ini
[Unit]
Description=UI Extract ROI Backend API
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/ui-extract-roi
Environment="PATH=/opt/ui-extract-roi/.venv/bin"
Environment="DB_HOST=10.231.52.140"
Environment="DB_PORT=15432"
Environment="DB_NAME=FSLSystem_dev"
Environment="DB_USER=FSL_user"
Environment="DB_PASSWORD=your_password"
Environment="MINIMAX_API_KEY=your_key"
Environment="MINIMAX_GROUP_ID=your_group_id"
ExecStart=/opt/ui-extract-roi/.venv/bin/python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
```

启动服务：
```bash
sudo systemctl daemon-reload
sudo systemctl enable ui-extract-roi
sudo systemctl start ui-extract-roi
```

### 5.2 前端部署

```bash
# 构建前端
cd frontend
npm run build

# 配置 Nginx
sudo mkdir -p /usr/share/nginx/html/ui-extract-roi
sudo cp -r dist/* /usr/share/nginx/html/ui-extract-roi/
```

```nginx
server {
    listen 80;
    server_name your-domain.com;

    root /usr/share/nginx/html/ui-extract-roi;
    index index.html;

    # 前端路由 - SPA支持
    location / {
        try_files $uri $uri/ /index.html;
    }

    # API反向代理到后端服务
    location /api/ {
        proxy_pass http://localhost:8000/api/;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 100M;
    }
}
```

## 六、数据管理

### 6.1 数据存储位置

运行时数据存储在以下目录：
```
backend/data/runtime_data/
└── {employee_id}/
    └── {date}/
        └── {job_id}/
            ├── input/         # 原始 PDF
            ├── preview/       # 预览图
            ├── roi/           # ROI 裁剪
            ├── slot_yolo/     # 仓位检测结果
            ├── component_yolo/# 元件检测结果
            └── excel/         # 导出 Excel
```

### 6.2 备份数据

```bash
# 备份运行时数据
tar czf runtime_data_backup_$(date +%Y%m%d).tar.gz backend/data/runtime_data/

# 备份配置文件
tar czf config_backup_$(date +%Y%m%d).tar.gz config/ .env
```

## 七、常见问题处理

### 7.1 数据库连接失败

**症状：** 后端启动时报 "could not connect to server"

**解决：**
```bash
# 检查数据库服务
psql -h 10.231.52.140 -p 15432 -U FSL_user -d FSLSystem_dev

# 检查网络连通性
ping 10.231.52.140
telnet 10.231.52.140 15432
```

### 7.2 MiniMax API 调用失败

**症状：** 后端日志显示 "Failed to extract JSON from response"

**解决：**
```bash
# 检查代理配置
curl --proxy http://58.220.95.32:80 https://api.minimax.chat/v1/text/chatcompletion
```

### 7.3 模型加载失败

**症状：** 后端启动时报 "Model file not found"

**解决：**
```bash
# 检查模型文件
ls -la models/slot_yolo/best.pt
ls -la models/component_yolo/best.pt
```

### 7.4 前端无法访问后端 API

**症状：** 浏览器控制台显示 CORS 错误或 404

**解决：**
```bash
# 检查后端是否正常运行
curl http://localhost:8000/api/health

# 检查 Vite 代理配置（开发环境）
cat frontend/vite.config.js
```

## 八、技术支持

如遇到问题，请提供以下信息：

1. **系统信息**
   ```bash
   python --version
   node --version
   pip list | grep -i fastapi
   ```

2. **服务状态**
   ```bash
   # 后端日志
   uvicorn backend.app.main:app --host 0.0.0.0 --port 8000

   # 前端日志
   cd frontend && npm run dev
   ```

3. **配置文件**
   - `.env`（脱敏后）
   - `config/config.yaml`

---

**最后更新**: 2026-07-10  
**版本**: v1.1