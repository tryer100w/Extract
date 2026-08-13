"""主 FastAPI 应用程序."""
import os
import sys

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

try:
    from dotenv import load_dotenv
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env_path = os.path.join(base_dir, ".env")
    print(f"[startup] Looking for .env at: {env_path}", flush=True)
    if os.path.exists(env_path):
        load_dotenv(dotenv_path=env_path)
        print(f"[startup] Loaded .env from: {env_path}", flush=True)
    else:
        load_dotenv()
        print(f"[startup] Loaded .env from current directory", flush=True)
except ImportError:
    pass

from pathlib import Path
from typing import Any
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from .routers import jobs, rois, health, component_mapping
from .core.context import AppContext

import yaml

from app.core.logger import get_logger
from app.core.exceptions import AppException
from app.core.response import ErrorCode

logger = get_logger(__name__)


def _resolve_app_env() -> str:
    """解析运行环境标识.

    APP_ENV 取值范围: development | production
    - development: 开发模式(默认),Swagger UI 暴露,CORS 放行 *
    - production:  生产模式,Swagger 默认关闭,CORS 使用白名单,日志精简
    其他值会被警告并回落为 development,避免因拼写错误导致意外行为.
    """
    from app.core.context import VALID_ENVS, ENV_DEVELOPMENT
    raw = os.getenv("APP_ENV", ENV_DEVELOPMENT).strip().lower()
    if raw not in VALID_ENVS:
        print(
            f"[startup][WARN] APP_ENV={raw!r} 无效,回落为 'development'."
            f" 有效值: {sorted(VALID_ENVS)}",
            flush=True,
        )
        return ENV_DEVELOPMENT
    return raw


# 在 import 阶段就确定运行环境,因为 FastAPI 实例必须在模块加载时构造
APP_ENV = _resolve_app_env()
IS_PRODUCTION = APP_ENV == "production"
# /docs 与 /redoc 在 production 默认关闭;SWAGGER_ENABLED=true 可强制开启
SWAGGER_ENABLED = (
    os.getenv("SWAGGER_ENABLED", "false" if IS_PRODUCTION else "true").lower()
    in {"1", "true", "yes", "on"}
)

print(f"[startup] APP_ENV={APP_ENV} swagger_enabled={SWAGGER_ENABLED}", flush=True)

app = FastAPI(
    title="UI Extract ROI API",
    description="API for extracting ROI from UI screenshots",
    version="1.0.0",
    docs_url="/docs" if SWAGGER_ENABLED else None,
    redoc_url="/redoc" if SWAGGER_ENABLED else None,
    openapi_url="/openapi.json",  # 始终保留 openapi.json,供代码生成与外部探测
)

# 跨域中间件配置:开发环境放行 *,生产环境从 CORS_ALLOWED_ORIGINS 读取白名单
def _resolve_cors_origins() -> list[str]:
    if not IS_PRODUCTION:
        return ["*"]
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if not raw:
        print(
            "[startup][WARN] APP_ENV=production 但 CORS_ALLOWED_ORIGINS 未配置,"
            " 回落为 ['*'](不推荐生产使用)",
            flush=True,
        )
        return ["*"]
    # 逗号分隔,支持 "https://a.com,https://b.com"
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or ["*"]


_cors_origins = _resolve_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 异常处理器
@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    """统一处理业务异常，返回标准错误响应。"""
    status_code = ErrorCode.get_http_status(exc.code)
    return JSONResponse(
        status_code=status_code,
        content={"code": exc.code, "message": exc.message, "data": exc.data},
    )

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """兜底异常处理器，捕获所有未处理的异常。"""
    logger.error("Unhandled exception: %s", str(exc), exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"code": ErrorCode.INTERNAL_ERROR, "message": "服务器内部错误", "data": None},
    )

# Windows 平台下，Intel MKL 运行时 DLL（mkl_intel_thread.1.dll, mkl_core.1.dll 等）
# 由 `mkl` 包安装到 .venv\Library\bin 目录，但该目录不在默认的
# DLL 搜索路径中。PyTorch CPU 版本依赖这些 DLL，如果找不到会导致
# "WinError 126" 错误。在导入 torch 之前，将该目录添加到 PATH
if sys.platform == "win32":
    _base_dir = Path(__file__).resolve().parent.parent.parent
    _mkl_bin = _base_dir / ".venv" / "Library" / "bin"
    if _mkl_bin.is_dir():
        _mkl_bin_str = str(_mkl_bin)
        _cur_path = os.environ.get("PATH", "")
        if _mkl_bin_str not in _cur_path.split(os.pathsep):
            os.environ["PATH"] = _mkl_bin_str + os.pathsep + _cur_path
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(_mkl_bin_str)
                except Exception:
                    pass
            logger.info(f"startup Added MKL bin to PATH: {_mkl_bin_str}")

def load_config(config_path: Path) -> dict[str, Any]:
    """从 YAML 文件加载配置."""
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    raise FileNotFoundError(f"配置文件未找到: {config_path}")

def init_app_context():
    """从 config.yaml 初始化应用上下文."""
    logger.info(f"startup __file__: {__file__}")
    logger.info(f"startup os.getcwd(): {os.getcwd()}")
    base_dir = Path(__file__).parent.parent.parent
    logger.info(f"startup base_dir: {base_dir}")
    config_path = base_dir / "config" / "config.yaml"
    
    logger.info(f"startup Loading config from: {config_path}")
    config = load_config(config_path)
    
    config_storage_root = config.get("storage", {}).get("root_dir")
    default_storage_root = Path(os.environ.get("USERPROFILE", "C:\\Users\\sesa849613")) / "ui_extract_roi_data"
    
    env_storage_root = os.getenv("STORAGE_ROOT_DIR")
    raw_storage_root = env_storage_root or config_storage_root or str(default_storage_root)
    
    storage_root = Path(raw_storage_root)
    if not storage_root.is_absolute():
        storage_root = base_dir / raw_storage_root
    
    storage_root = storage_root.resolve()
    storage_root.mkdir(parents=True, exist_ok=True)

    # 防呆:若配置的 storage root 是空的(刚创建),大概率是配置指向错误,
    # 自动回退到项目内 backend/data/runtime_data(历史数据所在位置),
    # 避免"历史任务列表正常但检测结果为空"的静默数据丢失。
    # 判断依据:root 下没有任何子目录(真实的 runtime_data 必然有 employee_id 目录)。
    if not any(storage_root.iterdir()):
        legacy_root = base_dir / "backend" / "data" / "runtime_data"
        if legacy_root.exists() and any(legacy_root.iterdir()):
            logger.warning(
                f"startup Storage root {storage_root} is empty, "
                f"falling back to {legacy_root} (contains historical data)"
            )
            storage_root = legacy_root.resolve()
            storage_root.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"startup Storage root: {storage_root}")

    db_config = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "sslmode": os.getenv("DB_SSLMODE", "disable"),
        # SQLAlchemy connection pool sizing. 多个 uvicorn worker 共享 PG 时,
        # 默认 pool_size=5 + max_overflow=10 = 15/进程,极易耗尽 PG 的 max_connections.
        # 单机 3 后端时建议:pool_size=3, max_overflow=2 -> 每进程最多 5 个连接,
        # 3 进程 = 15,远低于 PG 默认 100。
        "pool_size": int(os.getenv("DB_POOL_SIZE", "3")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "2")),
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", "10")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
    }

    # Redis 连接配置：从环境变量读取，默认启用（REDIS_ENABLED 可取 0/false/off/no 关闭）
    redis_config = {
        "enabled": str(os.getenv("REDIS_ENABLED", "true")).lower() not in {"0", "false", "off", "no"},
        "host": os.getenv("REDIS_HOST", "127.0.0.1"),
        "port": int(os.getenv("REDIS_PORT", "6379")),
        "db": int(os.getenv("REDIS_DB", "0")),
        "password": os.getenv("REDIS_PASSWORD") or None,
    }

    # RabbitMQ 连接配置：从环境变量读取，默认关闭（保护现有部署）
    mq_config = {
        "enabled": str(os.getenv("MQ_ENABLED", "false")).lower() in {"1", "true", "yes", "on"},
        "host": os.getenv("MQ_HOST", "127.0.0.1"),
        "port": int(os.getenv("MQ_PORT", "5672")),
        "user": os.getenv("MQ_USER", "guest"),
        "password": os.getenv("MQ_PASSWORD", "guest") or None,
        "vhost": os.getenv("MQ_VHOST", "/"),
        "queue_component_detect": os.getenv("MQ_QUEUE_COMPONENT_DETECT", "component.detect.queue"),
        "prefetch_count": int(os.getenv("MQ_PREFETCH_COUNT", "4")),
        "reconnect_max_attempts": int(os.getenv("MQ_RECONNECT_MAX_ATTEMPTS", "5")),
        "reconnect_interval_sec": int(os.getenv("MQ_RECONNECT_INTERVAL_SEC", "5")),
    }

    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
        # Redis 配置来自环境变量（redis_config），供 AppContext.redis 懒加载使用
        redis_config=redis_config,
        # RabbitMQ 配置来自环境变量（mq_config），供 AppContext.mq 懒加载使用
        mq_config=mq_config,
        preview_dpi=int(os.getenv("PREVIEW_DPI", config.get("app", {}).get("preview_dpi", 120))),
        export_dpi=int(os.getenv("EXPORT_DPI", config.get("app", {}).get("export_dpi", 450))),
        pipeline_mode=os.getenv("PIPELINE_MODE", config.get("app", {}).get("pipeline_mode", "real")),
        poll_interval_ms=int(os.getenv("POLL_INTERVAL_MS", config.get("app", {}).get("job_poll_interval_ms", 1000))),
        # 运行环境与 CORS 白名单,已在模块顶部解析,这里直接传入
        app_env=APP_ENV,
        cors_allowed_origins=_cors_origins,
    )

    ctx.ensure_runtime_dirs()

    # 启动摘要:生产环境不打印敏感字段(数据库/Redis 密码),开发环境完整打印
    def _mask(value: Any) -> str:
        if value is None or value == "":
            return "<unset>"
        return "***"

    env_label = f"[{'PRODUCTION' if IS_PRODUCTION else 'DEVELOPMENT'}]"
    logger.info(f"{env_label} startup Storage root: {storage_root}")
    logger.info(
        f"{env_label} DB host={db_config.get('host')}:{db_config.get('port')} "
        f"db={db_config.get('dbname')} user={db_config.get('user')} password={_mask(db_config.get('password'))}"
    )
    logger.info(
        f"{env_label} Redis enabled={redis_config['enabled']} "
        f"host={redis_config['host']}:{redis_config['port']} "
        f"db={redis_config['db']} password={_mask(redis_config.get('password'))}"
    )
    logger.info(
        f"{env_label} MQ enabled={mq_config['enabled']} "
        f"host={mq_config['host']}:{mq_config['port']} "
        f"vhost={mq_config['vhost']} user={mq_config['user']} password={_mask(mq_config.get('password'))} "
        f"queue={mq_config['queue_component_detect']}"
    )
    logger.info(
        f"{env_label} CORS allowed_origins={_cors_origins} "
        f"swagger_enabled={SWAGGER_ENABLED}"
    )

    force_cpu = str(os.getenv("FORCE_CPU", "")).lower() in {"1", "true", "yes", "on"}
    if force_cpu:
        os.environ["FORCE_CPU"] = "1"
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
        logger.info("startup FORCE_CPU=1 -> YOLO/OCR will run on CPU")
    else:
        try:
            import torch
            if torch.cuda.is_available():
                logger.info(f"startup CUDA available: {torch.cuda.get_device_name(0)}")
            else:
                logger.info("startup CUDA not available, models will fall back to CPU")
        except Exception as exc:
            logger.error(f"startup torch check failed: {exc}, models will run on CPU")

    # 模型路径只在开发环境打印,生产环境可能涉及内部路径
    if not IS_PRODUCTION:
        logger.info(f"startup OCR det model: {config.get('models', {}).get('ocr_det_model', 'N/A')}")
        logger.info(f"startup OCR rec model: {config.get('models', {}).get('ocr_rec_model', 'N/A')}")

    return ctx

@app.on_event("startup")
async def startup_event():
    app.state.ctx = init_app_context()
    # MQ 异步初始化(失败自动降级,不影响启动)
    mq = await app.state.ctx.ensure_mq()
    if mq is not None:
        logger.info("[startup] MQ client ready queue=%s", mq.queue_component_detect)
    else:
        logger.info("[startup] MQ client not available; detect endpoints will use sync fallback")

# 包含路由模块
app.include_router(health.router)
app.include_router(jobs.router)
app.include_router(rois.router)
app.include_router(component_mapping.router)

frontend_dist = Path(__file__).parent.parent.parent / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="static")
    logger.info(f"startup Serving static files from: {frontend_dist}")
else:
    logger.info(f"startup Frontend dist not found: {frontend_dist}")

@app.get("/")
async def root():
    return {"message": "UI Extract ROI API is running"}
