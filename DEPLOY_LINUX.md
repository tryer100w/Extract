# UI Extract ROI 后端 — Linux 部署说明

> 配合 `backend.tar.gz` 使用,适用于生产/预发环境手动部署。
> 前端(已构建的 `dist/`)在 `frontend-dist.tar.gz`,**两个包独立**,可分开发布。
> 详细业务说明见项目根目录的 `README.md`。

---

## 0. 部署前必备

| 组件 | 版本 | 说明 |
|------|------|------|
| OS | Linux x86_64 | 已在 Ubuntu 22.04 / RHEL 8+ 验证 |
| Python | **3.10+** | FastAPI 0.115 / Pydantic v2 依赖 |
| PostgreSQL | 13+ | 应用用户需 `cabinet_extra` schema 权限 |
| Redis | 7+ | 元件映射表缓存,可选(不可用自动降级) |
| Nginx | 1.18+ | 反向代理前端 + API, 可选 |
| 端口 | 8018 | 后端 HTTP |

`config/config.yaml` 引用了以下目录,**部署时必须真实存在**:

- `models/slot_yolo/best.pt`
- `models/component_yolo/best.pt`

如果暂不启用检测(纯映射表管理 / 元件审核),YOLO 权重非必需,但 `models/` 目录结构建议预留(否则 `config.yaml` 路径解析会失败)。

---

## 1. 上传包到服务器

从本地 Windows 桌面传到 Linux(替换 `user@server`):

```bash
# 前端构建产物
scp C:\Users\sesa849613\Desktop\frontend-dist.tar.gz user@server:/tmp/

# 后端源码
scp C:\Users\sesa849613\Desktop\backend.tar.gz user@server:/tmp/
```

---

## 2. 解压后端

```bash
ssh user@server
sudo mkdir -p /opt/ui-extract-roi
sudo chown $(whoami) /opt/ui-extract-roi
cd /opt/ui-extract-roi
tar -xzf /tmp/backend.tar.gz
ls backend
# 应该看到: app/ consumer_main.py main.py requirements.txt scripts/
```

---

## 3. 创建 Python 虚拟环境 + 装依赖

```bash
cd /opt/ui-extract-roi/backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip setuptools wheel

# 装 PyTorch(按服务器是否 GPU 选其一)
# 1) GPU 服务器(需要 NVIDIA + 驱动匹配 CUDA 11.8)
pip install torch==2.5.1+cu118 torchvision==0.20.1+cu118 \
    --index-url https://download.pytorch.org/whl/cu118

# 2) CPU 服务器(更轻,生产推荐无 GPU)
# pip install torch==2.5.1+cpu torchvision==0.20.1+cpu \
#     --index-url https://download.pytorch.org/whl/cpu

# 装其它依赖
pip install -r requirements.txt
```

如果服务器 **没有 GPU** 且 `config/config.yaml` 已开 YOLO,需在 `.env` 加 `FORCE_CPU=1`。

---

## 4. 准备运行时目录

```bash
# 运行时数据(PDF 上传 / 转 PNG / corrected JSON / Excel 输出)
sudo mkdir -p /data/runtime_data
sudo chown $(whoami) /data/runtime_data

# YOLO 权重目录(从本地复制过来)
mkdir -p /opt/ui-extract-roi/models
# 用 scp 把本地 models/ 整个传过来:
#   scp -r C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\models\* user@server:/opt/ui-extract-roi/models/
```

---

## 5. 写入 `.env`

```bash
cd /opt/ui-extract-roi
cp .env.example .env
vim .env  # 或 nano
```

**生产环境最少要改这些**:

```dotenv
APP_ENV=production
SWAGGER_ENABLED=false                 # 关闭 Swagger UI
CORS_ALLOWED_ORIGINS=https://your.domain.com  # 前端域名

# 数据库(替换为实际值)
DB_HOST=10.231.52.140
DB_PORT=15432
DB_NAME=FSLSystem_dev
DB_USER=FSL_user
DB_PASSWORD=********

# 存储路径(用绝对路径)
STORAGE_ROOT_DIR=/data/runtime_data

# Redis(可选)
REDIS_HOST=127.0.0.1
REDIS_PASSWORD=********

# MQ(可选,启用才填)
MQ_ENABLED=true
MQ_HOST=127.0.0.1
MQ_USER=guest
MQ_PASSWORD=********
```

---

## 6. 修改 `config/config.yaml`

```bash
vim /opt/ui-extract-roi/../config/config.yaml  # 或放在你 config/ 目录
```

将所有 Windows 路径改为 Linux 路径:

```yaml
storage:
  root_dir: "/data/runtime_data"

models:
  slot_yolo_model: "/opt/ui-extract-roi/models/slot_yolo/best.pt"
  slot_yolo_runner_script: "/opt/ui-extract-roi/backend/app/modules/verify_slots/verify_slots.py"
  component_yolo_model: "/opt/ui-extract-roi/models/component_yolo/best.pt"

doubao:
  api_key: "YOUR_PROD_KEY"
  base_url: "https://ark.cn-beijing.volces.com/api/v3"
```

⚠️ **生产数据库初始化**:首次部署时,把 `sql/component_mappings.sql` 里的 127 条元件映射表导入到生产 PG:

```bash
psql -h $DB_HOST -U $DB_USER -d $DB_NAME -f /opt/ui-extract-roi/../sql/component_mappings.sql
```

(若应用用户无 DDL 权限,让运维执行,只导入 INSERT 部分)

---

## 7. 启动后端

### 7.1 用 systemd(生产推荐)

新建 `/etc/systemd/system/ui-extract-roi.service`:

```ini
[Unit]
Description=UI Extract ROI Backend
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/ui-extract-roi/backend
Environment="PATH=/opt/ui-extract-roi/backend/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ExecStart=/opt/ui-extract-roi/backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8018
Restart=always
RestartSec=5
StandardOutput=append:/var/log/ui-extract-roi.log
StandardError=append:/var/log/ui-extract-roi.err

[Install]
WantedBy=multi-user.target
```

启动:

```bash
sudo systemctl daemon-reload
sudo systemctl enable ui-extract-roi
sudo systemctl start ui-extract-roi
sudo systemctl status ui-extract-roi
```

⚠️ **不要加 `--reload`**(会误杀独立运行的 consumer 进程)

### 7.2 仅 MQ consumer 独立跑(可选)

如果 `MQ_ENABLED=true`,把 consumer 也做成 systemd service:

`/etc/systemd/system/ui-extract-roi-consumer.service`:

```ini
[Unit]
Description=UI Extract ROI MQ Consumer
After=network.target ui-extract-roi.service

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/ui-extract-roi/backend
Environment="PATH=/opt/ui-extract-roi/backend/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ExecStart=/opt/ui-extract-roi/backend/.venv/bin/python -m app.consumer_main
Restart=always
RestartSec=5
StandardOutput=append:/var/log/ui-extract-roi-consumer.log
StandardError=append:/var/log/ui-extract-roi-consumer.err

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now ui-extract-roi-consumer
sudo systemctl status ui-extract-roi-consumer
```

---

## 8. 部署前端(独立 nginx)

```bash
sudo mkdir -p /var/www/ui-extract-roi-frontend
sudo tar -xzf /tmp/frontend-dist.tar.gz -C /var/www/ui-extract-roi-frontend/
# 展开后: /var/www/ui-extract-roi-frontend/index.html + assets/

sudo cp /var/www/ui-extract-roi-frontend/nginx.conf /etc/nginx/conf.d/ui-extract-roi.conf
```

修改 `/etc/nginx/conf.d/ui-extract-roi.conf` 中 `server_name`(改为你的域名),然后:

```bash
sudo nginx -t
sudo systemctl reload nginx
```

---

## 9. 验证

```bash
# 后端健康
curl http://127.0.0.1:8018/api/health
# 期望: {"status":"ok"}

# 前端
curl -I http://127.0.0.1/health
# 期望: 200 OK + text/plain "healthy"

# API 反代
curl http://127.0.0.1/api/health
# 期望: 同样返回 {"status":"ok"}
```

打开浏览器访问 `http://your.server/`,应该看到 UI Extract ROI 上传页。

---

## 10. 多实例负载均衡(可选)

如果后端跑 8018 + 8019 + 8020 三个 uvicorn,改 `/etc/nginx/conf.d/ui-extract-roi.conf` 的 `upstream` 段:

```nginx
upstream ui_extract_roi_backend {
    server 127.0.0.1:8018 max_fails=3 fail_timeout=10s;
    server 127.0.0.1:8019 max_fails=3 fail_timeout=10s;
    server 127.0.0.1:8020 max_fails=3 fail_timeout=10s;
    keepalive 32;
}
```

每个端口复制一份 systemd service(改 `--port`),启动即可。

---

## 11. 常见运维命令

```bash
# 查看实时日志
sudo journalctl -u ui-extract-roi -f
sudo tail -f /var/log/ui-extract-roi.log

# 重启服务
sudo systemctl restart ui-extract-roi
sudo systemctl restart ui-extract-roi-consumer

# 验证依赖连通
cd /opt/ui-extract-roi/backend
source .venv/bin/activate
python -c "from app.core.context import init_app_context; ctx = init_app_context(); print('DB OK'); print('Redis OK')"

# 历史回填(把磁盘 JSON 写到 DB)
python scripts/backfill_component_detections.py --dry-run    # 先预览
python scripts/backfill_component_detections.py --apply --backup  # 真回填
```

---

## 12. 升级流程

```bash
# 1. 上传新包
scp C:\Users\sesa849613\Desktop\backend.tar.gz user@server:/tmp/

# 2. 停服
sudo systemctl stop ui-extract-roi ui-extract-roi-consumer

# 3. 备份旧版
sudo mv /opt/ui-extract-roi /opt/ui-extract-roi.bak.$(date +%Y%m%d)

# 4. 解压新版
sudo mkdir -p /opt/ui-extract-roi
sudo chown $(whoami) /opt/ui-extract-roi
tar -xzf /tmp/backend.tar.gz -C /opt/ui-extract-roi

# 5. 复用旧的 .env / config.yaml / models / data
cp -a /opt/ui-extract-roi.bak.*/backend/.env /opt/ui-extract-roi/backend/
cp -a /opt/ui-extract-roi.bak.*/config/     /opt/ui-extract-roi/

# 6. 重装依赖(若有 requirements.txt 变化)
cd /opt/ui-extract-roi/backend
source .venv/bin/activate
pip install -r requirements.txt

# 7. 启动
sudo systemctl start ui-extract-roi ui-extract-roi-consumer
```

前端升级:重新跑 `npm run build` → `tar -czf frontend-dist.tar.gz -C dist .` → 上传解压到 `/var/www/ui-extract-roi-frontend/`,`nginx -s reload`(无需停服)。

---

## 13. 故障排查

| 现象 | 排查 |
|------|------|
| 启动报 `ModuleNotFoundError` | `source .venv/bin/activate` 后 `pip install -r requirements.txt` |
| 启动报 `YOLO model not found` | 检查 `config/config.yaml` 中 `models.*` 路径,以及 `models/` 目录权限 |
| `pymupdf` 报 `libgl` 错误 | `sudo apt install -y libgl1 libgomp1` |
| 报 DB 连接失败 | `telnet $DB_HOST $DB_PORT`,核对 `.env` 凭证 |
| 前端 404 | `sudo nginx -t && sudo nginx -s reload`;检查 `/var/www/ui-extract-roi-frontend` 是否有 `index.html` |
| API 502 | `systemctl status ui-extract-roi`;`tail /var/log/ui-extract-roi.err` |
| MQ 任务积压 | 检查 `systemctl status ui-extract-roi-consumer`;RabbitMQ Management UI → Queues → `consumers` ≥1 |

---

## 14. 安全建议

- `APP_ENV=production` + `SWAGGER_ENABLED=false`(避免公开暴露内部 API)
- `config/config.yaml` 与 `.env` 权限:`chmod 600`,属主 `www-data`
- DB / Redis 凭证走密钥管理(Vault / K8s Secret),不入 tar 包
- 前端 `CORS_ALLOWED_ORIGINS` 限定实际域名,**不要** `*`
- 启用 HTTPS(Let's Encrypt + certbot)

---

**版本**: 与本 tar 包同步
**问题反馈**: 内部项目群 + `README.md` 章节
