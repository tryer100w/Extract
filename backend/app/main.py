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

app = FastAPI(
    title="UI Extract ROI API",
    description="API for extracting ROI from UI screenshots",
    version="1.0.0"
)

# 跨域中间件配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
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
    
    logger.info(f"startup Storage root: {storage_root}")

    db_config = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "sslmode": os.getenv("DB_SSLMODE", "disable"),
    }

    # Redis 连接配置：从环境变量读取，默认启用（REDIS_ENABLED 可取 0/false/off/no 关闭）
    redis_config = {
        "enabled": str(os.getenv("REDIS_ENABLED", "true")).lower() not in {"0", "false", "off", "no"},
        "host": os.getenv("REDIS_HOST", "127.0.0.1"),
        "port": int(os.getenv("REDIS_PORT", "6379")),
        "db": int(os.getenv("REDIS_DB", "0")),
        "password": os.getenv("REDIS_PASSWORD") or None,
    }

    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
        # Redis 配置来自环境变量（redis_config），供 AppContext.redis 懒加载使用
        redis_config=redis_config,
        preview_dpi=int(os.getenv("PREVIEW_DPI", config.get("app", {}).get("preview_dpi", 120))),
        export_dpi=int(os.getenv("EXPORT_DPI", config.get("app", {}).get("export_dpi", 450))),
        pipeline_mode=os.getenv("PIPELINE_MODE", config.get("app", {}).get("pipeline_mode", "real")),
        poll_interval_ms=int(os.getenv("POLL_INTERVAL_MS", config.get("app", {}).get("job_poll_interval_ms", 1000))),
    )

    ctx.ensure_runtime_dirs()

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

    logger.info(f"startup OCR det model: {config.get('models', {}).get('ocr_det_model', 'N/A')}")
    logger.info(f"startup OCR rec model: {config.get('models', {}).get('ocr_rec_model', 'N/A')}")
    
    return ctx

@app.on_event("startup")
async def startup_event():
    app.state.ctx = init_app_context()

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
