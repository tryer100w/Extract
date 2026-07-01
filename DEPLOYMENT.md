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
│   └── requirements.txt
├── frontend/             # 前端服务（Vue3 + Nginx）
│   ├── src/             # 源代码
│   ├── nginx.conf       # Nginx 配置
│   └── package.json
├── config/               # 配置文件
│   ├── config.yaml      # 主配置
│   └── 标准元件映射表.md
├── models/               # AI 模型文件
│   ├── slot_yolo/       # 仓位检测模型
│   ├── component_yolo/  # 元件检测模型
│   └── paddleocr/       # OCR 模型
├── data/                 # 运行时数据（自动创建）
├── Dockerfile            # 后端镜像
├── Dockerfile.frontend   # 前端镜像
├── docker-compose.yml    # 服务编排
├── .env                  # 环境变量
└── .dockerignore         # Docker 忽略配置
```

## 二、环境要求

### 2.1 硬件要求
- **GPU**: NVIDIA GPU（推荐 RTX 3060 或更高）
- **内存**: 至少 16GB RAM
- **磁盘**: 至少 50GB 可用空间

### 2.2 软件要求
- **操作系统**: Linux (Ubuntu 20.04/22.04 推荐) 或 Windows 10/11
- **Docker**: 20.10+
- **Docker Compose**: 2.0+
- **NVIDIA Driver**: 525.60.13 或更高
- **NVIDIA Container Toolkit**: 已安装并配置

### 2.3 安装 NVIDIA Container Toolkit

**Ubuntu:**
```bash
# 添加 NVIDIA 仓库
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/libnvidia-container/gpgkey | sudo apt-key add -
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.repo | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list

# 安装
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit

# 配置 Docker
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

**验证安装:**
```bash
docker run --rm --gpus all nvidia/cuda:12.3.2-base-ubuntu22.04 nvidia-smi
```

## 三、部署前准备

### 3.1 检查项目文件

确保以下文件和目录存在：
```bash
ls -la
# 应该看到：
# backend/
# frontend/
# config/
# models/
# Dockerfile
# Dockerfile.frontend
# docker-compose.yml
# .env
```

### 3.2 检查模型文件

```bash
ls -la models/
# 应该看到：
# slot_yolo/best.pt
# component_yolo/best.pt
# paddleocr/PP-OCRv5_server_det/
# paddleocr/PP-OCRv5_server_rec/
```

### 3.3 配置环境变量

编辑 `.env` 文件：
```bash
# 应用配置
APP_HOST=0.0.0.0
APP_PORT=8018
CONFIG_PATH=/app/config/config.yaml
NGINX_PORT=80

# 流水线模式: mock（测试）或 real（生产）
PIPELINE_MODE=real

# 模型路径（容器内路径，无需修改）
SLOT_YOLO_MODEL=/models/slot_yolo/best.pt
COMPONENT_YOLO_MODEL=/models/component_yolo/best.pt
OCR_DET_MODEL=/models/paddleocr/PP-OCRv5_server_det
OCR_REC_MODEL=/models/paddleocr/PP-OCRv5_server_rec

# 存储路径（容器内路径，无需修改）
STORAGE_ROOT_DIR=data/runtime_data
DATABASE_PATH=data/runtime_data/ui_extract_roi.db
```

### 3.4 检查配置文件

编辑 `config/config.yaml`：
```yaml
app:
  pipeline_mode: "real"  # 改为 "mock" 可进入测试模式
  preview_dpi: 120
  export_dpi: 450

storage:
  root_dir: "data/runtime_data"
  database_path: "data/runtime_data/ui_extract_roi.db"

models:
  slot_yolo_model: "/models/slot_yolo/best.pt"
  component_yolo_model: "/models/component_yolo/best.pt"
  ocr_det_model: "/models/paddleocr/PP-OCRv5_server_det"
  ocr_rec_model: "/models/paddleocr/PP-OCRv5_server_rec"
```

## 四、Docker 部署步骤

### 4.1 构建镜像

```bash
# 构建所有服务镜像（首次构建约 30-60 分钟）
docker-compose build

# 或分别构建
docker-compose build ui-extract-roi      # 后端（含 CUDA、PyTorch、PaddleOCR）
docker-compose build frontend            # 前端（含 Node.js、Nginx）
```

**构建过程说明：**
- 后端镜像：基于 `nvidia/cuda:12.3.2-runtime-ubuntu22.04`，安装 Python 依赖和 AI 模型库
- 前端镜像：基于 `node:20-alpine` 构建，最终使用 `nginx:alpine` 运行

### 4.2 启动服务

```bash
# 启动所有服务（后台运行）
docker-compose up -d

# 查看服务状态
docker-compose ps

# 查看实时日志
docker-compose logs -f

# 查看特定服务日志
docker-compose logs -f ui-extract-roi      # 后端日志
docker-compose logs -f frontend            # 前端日志
```

### 4.3 验证部署

**检查服务状态：**
```bash
docker-compose ps
# 应该看到两个服务都是 "running" 状态
```

**测试后端 API：**
```bash
# 健康检查
curl http://localhost:8018/api/health

# 应该返回：
# {"status":"ok","pipeline_mode":"real"}
```

**访问前端页面：**
```
浏览器打开：http://localhost
# 或指定端口：http://localhost:80（如果 NGINX_PORT=80）
```

## 五、数据管理

### 5.1 数据存储位置

运行时数据存储在 Docker Volume 中：
```bash
# 查看 volume
docker volume ls
# 应该看到：ui-extract-roi-3_runtime_data

# 数据目录结构：
# data/runtime_data/
# ├── ui_extract_roi.db          # SQLite 数据库
# └── {employee_id}/             # 按工号组织
#     └── {date}/                # 按日期组织
#         └── {job_id}/          # 任务目录
#             ├── input/         # 原始 PDF
#             ├── preview/       # 预览图
#             ├── roi/           # ROI 裁剪
#             ├── slot_yolo/     # 仓位检测结果
#             ├── component_yolo/# 元件检测结果
#             ├── ocr/           # OCR 结果
#             └── excel/         # 导出 Excel
```

### 5.2 备份数据

```bash
# 备份数据库和运行时数据
docker run --rm \
  -v ui-extract-roi-3_runtime_data:/data \
  -v $(pwd):/backup \
  alpine tar czf /backup/runtime_data_backup_$(date +%Y%m%d).tar.gz /data

# 备份配置文件
tar czf config_backup_$(date +%Y%m%d).tar.gz config/ .env
```

### 5.3 恢复数据

```bash
# 停止服务
docker-compose down

# 恢复数据
docker run --rm \
  -v ui-extract-roi-3_runtime_data:/data \
  -v $(pwd):/backup \
  alpine tar xzf /backup/runtime_data_backup_YYYYMMDD.tar.gz -C /

# 重新启动
docker-compose up -d
```

## 六、服务管理

### 6.1 常用命令

```bash
# 启动服务
docker-compose up -d

# 停止服务
docker-compose down

# 重启服务
docker-compose restart

# 重启单个服务
docker-compose restart ui-extract-roi
docker-compose restart frontend

# 查看服务状态
docker-compose ps

# 查看日志
docker-compose logs -f

# 进入后端容器
docker-compose exec ui-extract-roi bash

# 进入前端容器
docker-compose exec frontend sh
```

### 6.2 更新部署

```bash
# 1. 停止服务
docker-compose down

# 2. 备份数据（重要！）
docker run --rm \
  -v ui-extract-roi-3_runtime_data:/data \
  -v $(pwd):/backup \
  alpine tar czf /backup/backup_before_update_$(date +%Y%m%d).tar.gz /data

# 3. 拉取最新代码
git pull

# 4. 重新构建镜像
docker-compose build

# 5. 启动服务
docker-compose up -d

# 6. 验证部署
docker-compose ps
curl http://localhost:8018/api/health
```

### 6.3 清理资源

```bash
# 停止并删除所有容器、网络
docker-compose down

# 停止并删除所有容器、网络、镜像
docker-compose down --rmi all

# 停止并删除所有容器、网络、镜像、数据卷（谨慎！）
docker-compose down --rmi all -v

# 清理未使用的 Docker 资源
docker system prune -a
```

## 七、常见问题处理

### 7.1 GPU 不可用

**症状：** 后端日志显示 "CUDA not available"

**解决：**
```bash
# 检查 NVIDIA 驱动
nvidia-smi

# 检查 Docker GPU 支持
docker run --rm --gpus all nvidia/cuda:12.3.2-base-ubuntu22.04 nvidia-smi

# 如果失败，重新安装 NVIDIA Container Toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

### 7.2 模型加载失败

**症状：** 后端启动时报 "Model file not found"

**解决：**
```bash
# 检查模型文件是否存在
ls -la models/slot_yolo/best.pt
ls -la models/component_yolo/best.pt
ls -la models/paddleocr/

# 检查 Docker 挂载
docker-compose exec ui-extract-roi ls -la /models
```

### 7.3 端口冲突

**症状：** "Port 80 is already in use"

**解决：**
```bash
# 修改 .env 文件中的 NGINX_PORT
NGINX_PORT=8080

# 重启服务
docker-compose restart frontend
```

### 7.4 数据库锁定

**症状：** 后端日志显示 "database is locked"

**解决：**
```bash
# 停止服务
docker-compose down

# 删除数据库锁文件
docker run --rm -v ui-extract-roi-3_runtime_data:/data alpine rm -f /data/runtime_data/ui_extract_roi.db-journal

# 重新启动
docker-compose up -d
```

### 7.5 内存不足

**症状：** 容器被 OOM killed

**解决：**
```bash
# 在 docker-compose.yml 中增加内存限制
services:
  ui-extract-roi:
    deploy:
      resources:
        limits:
          memory: 8G
        reservations:
          memory: 4G
```

### 7.6 前端无法访问后端 API

**症状：** 浏览器控制台显示 CORS 错误或 404

**解决：**
```bash
# 检查后端是否正常运行
curl http://localhost:8018/api/health

# 检查 Nginx 配置
docker-compose exec frontend cat /etc/nginx/conf.d/default.conf

# 重启前端服务
docker-compose restart frontend
```

## 八、性能优化

### 8.1 GPU 加速

确保模型推理使用 GPU：
```python
# 在 config/config.yaml 中确认
pipeline_mode: "real"  # 必须是 real 模式
```

### 8.2 批量处理

调整并发处理数量：
```yaml
# config/config.yaml
app:
  max_concurrent_jobs: 2  # 根据 GPU 内存调整
```

### 8.3 日志管理

限制日志文件大小：
```yaml
# docker-compose.yml
services:
  ui-extract-roi:
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

## 九、安全建议

### 9.1 访问控制

- 生产环境建议配置防火墙，仅开放必要端口
- 考虑添加 HTTP Basic Auth 或集成企业 SSO

### 9.2 数据加密

- 敏感数据（如 .env）不要提交到版本控制
- 定期备份数据并加密存储

### 9.3 更新维护

- 定期更新 Docker 镜像以获取安全补丁
- 监控 NVIDIA 驱动和 CUDA 版本更新

## 十、技术支持

如遇到问题，请提供以下信息：

1. **系统信息**
   ```bash
   docker --version
   docker-compose --version
   nvidia-smi
   ```

2. **服务状态**
   ```bash
   docker-compose ps
   docker-compose logs --tail=100
   ```

3. **配置文件**
   - `.env`（脱敏后）
   - `config/config.yaml`

---

**最后更新**: 2026-06-30  
**版本**: v1.0
