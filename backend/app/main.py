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
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from .routers import jobs, rois, health, component_mapping
from .core.context import AppContext

from app.core.config import (
    build_app_context,
    log_startup_summary,
    resolve_app_env,
    resolve_cors_origins,
)
from app.core.logger import get_logger
from app.core.exceptions import AppException
from app.core.response import ErrorCode

logger = get_logger(__name__)


# 在 import 阶段就确定运行环境,因为 FastAPI 实例必须在模块加载时构造
APP_ENV = resolve_app_env()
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
_cors_origins = resolve_cors_origins(IS_PRODUCTION)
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


def init_app_context() -> AppContext:
    """从 config.yaml + .env 初始化应用上下文.

    实际逻辑已迁移到 app.core.config.build_app_context;此处仅做启动日志与
    CUDA 探测,保持 main.py 的启动流程清晰。
    """
    ctx = build_app_context(
        Path(__file__),
        app_env=APP_ENV,
        cors_allowed_origins=_cors_origins,
    )

    log_startup_summary(
        logger,
        app_env=APP_ENV,
        storage_root=ctx.storage_root,
        db_config=ctx.db_config,
        redis_config=ctx.redis_config,
        mq_config=ctx.mq_config,
        cors_origins=_cors_origins,
        swagger_enabled=SWAGGER_ENABLED,
        config=ctx.config,
        show_model_paths=True,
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
