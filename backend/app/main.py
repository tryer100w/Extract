"""Main application entry point."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .core.config import load_config
from .models.schemas import AppContext
from .routers import jobs_router, rois_router

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_PROJECT_ROOT = _BACKEND_DIR.parents[0]


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="UI Extract ROI", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    config_path = _PROJECT_ROOT / "config" / "config.yaml"
    config = load_config(config_path)
    base_dir = _PROJECT_ROOT
    storage_root = (base_dir / config["storage"]["root_dir"]).resolve()
    db_path = (base_dir / config["storage"]["database_path"]).resolve()

    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_path=db_path,
        preview_dpi=int(config["app"]["preview_dpi"]),
        export_dpi=int(config["app"]["export_dpi"]),
        pipeline_mode=str(config["app"]["pipeline_mode"]).strip().lower(),
        poll_interval_ms=int(config["app"]["job_poll_interval_ms"]),
    )
    ctx.ensure_runtime_dirs()
    ctx.init_db()

    app.state.ctx = ctx

    app.include_router(jobs_router, prefix="/api")
    app.include_router(rois_router, prefix="/api")

    @app.get("/api/health")
    async def health_check():
        return {"status": "ok", "pipeline_mode": ctx.pipeline_mode}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    context: AppContext = app.state.ctx
    uvicorn.run(
        "backend.app.main:app",
        host=context.config["app"]["host"],
        port=int(context.config["app"]["port"]),
        reload=True,
    )
