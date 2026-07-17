"""Main FastAPI application."""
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
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .routers import jobs, rois, health, component_mapping
from .models.schemas import AppContext

import yaml

app = FastAPI(
    title="UI Extract ROI API",
    description="API for extracting ROI from UI screenshots",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# On Windows, the Intel MKL runtime DLLs (mkl_intel_thread.1.dll, mkl_core.1.dll, etc.)
# are installed by the `mkl` package into .venv\Library\bin, which is NOT on the
# default DLL search path. PyTorch CPU build links against these and fails to load
# with "WinError 126" if they cannot be found. Prepend that directory to PATH
# before any torch import happens.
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
            print(f"[startup] Added MKL bin to PATH: {_mkl_bin_str}", flush=True)

def load_config(config_path: Path) -> dict[str, Any]:
    """Load configuration from YAML file."""
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    raise FileNotFoundError(f"Config file not found: {config_path}")

def init_app_context():
    """Initialize application context from config.yaml."""
    print(f"[startup] __file__: {__file__}", flush=True)
    print(f"[startup] os.getcwd(): {os.getcwd()}", flush=True)
    base_dir = Path(__file__).parent.parent.parent
    print(f"[startup] base_dir: {base_dir}", flush=True)
    config_path = base_dir / "config" / "config.yaml"
    
    print(f"[startup] Loading config from: {config_path}", flush=True)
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
    
    print(f"[startup] Storage root: {storage_root}", flush=True)

    db_config = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "sslmode": os.getenv("DB_SSLMODE", "disable"),
    }

    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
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
        print("[startup] FORCE_CPU=1 -> YOLO/OCR will run on CPU", flush=True)
    else:
        try:
            import torch
            if torch.cuda.is_available():
                print(f"[startup] CUDA available: {torch.cuda.get_device_name(0)}", flush=True)
            else:
                print("[startup] CUDA not available, models will fall back to CPU", flush=True)
        except Exception as exc:
            print(f"[startup] torch check failed: {exc}, models will run on CPU", flush=True)

    print(f"[startup] OCR det model: {config.get('models', {}).get('ocr_det_model', 'N/A')}", flush=True)
    print(f"[startup] OCR rec model: {config.get('models', {}).get('ocr_rec_model', 'N/A')}", flush=True)
    
    return ctx

@app.on_event("startup")
async def startup_event():
    app.state.ctx = init_app_context()

# Include routers
app.include_router(health.router)
app.include_router(jobs.router)
app.include_router(rois.router)
app.include_router(component_mapping.router)

frontend_dist = Path(__file__).parent.parent.parent / "frontend" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="static")
    print(f"[startup] Serving static files from: {frontend_dist}", flush=True)
else:
    print(f"[startup] Frontend dist not found: {frontend_dist}", flush=True)

@app.get("/")
async def root():
    return {"message": "UI Extract ROI API is running"}
