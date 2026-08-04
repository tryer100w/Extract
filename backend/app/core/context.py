"""Application runtime context.

迁移自 app.models.schemas，包含 AppContext dataclass 及相关路径/元数据工具函数。
数据库 schema 常量请见 app.models.database。
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.db import DatabaseManager, PgConnectionWrapper


@dataclass
class AppContext:
    """Application runtime context."""
    base_dir: Path
    config_path: Path
    config: dict[str, Any]
    storage_root: Path
    db_config: dict[str, Any]
    preview_dpi: int
    export_dpi: int
    pipeline_mode: str
    poll_interval_ms: int

    _db_manager: DatabaseManager = None

    # Redis 连接配置，默认 None 表示不可用
    redis_config: dict[str, Any] = None
    # Redis 客户端缓存（私有）
    _redis: Any = None
    # 标记是否已尝试初始化 Redis，防止 Redis 不可用时每次访问都重试连接
    _redis_initialized: bool = False

    @property
    def redis(self) -> Any:
        """获取 Redis 客户端实例（懒加载，可能为 None，由调用方降级处理）。"""
        if not self._redis_initialized:
            from app.core.redis_client import create_redis_client

            # 连接尝试仅执行一次：进程运行期间 Redis 恢复后需重启才生效，
            # 避免在热路径上反复尝试连接导致超时
            self._redis = create_redis_client(self.redis_config)
            self._redis_initialized = True
        return self._redis

    @property
    def db(self) -> DatabaseManager:
        """获取数据库管理器实例。"""
        if self._db_manager is None:
            self._db_manager = DatabaseManager(self.db_config)
        return self._db_manager

    @property
    def dirs(self) -> dict[str, str]:
        return self.config["storage"]["dirs"]

    def ensure_runtime_dirs(self) -> None:
        """Ensure all runtime directories exist."""
        from app.utils import ensure_dir
        ensure_dir(self.storage_root)

    def session(self):
        """获取 SQLAlchemy Session."""
        return self.db.get_session()

    def connect(self) -> PgConnectionWrapper:
        """获取 psycopg2 数据库连接（保持向后兼容）."""
        return self.db.connect()

    def init_db(self) -> None:
        """Initialize database schema."""
        from app.models.database import DB_SCHEMA
        with self.connect() as conn:
            for statement in DB_SCHEMA.strip().split(";"):
                stmt = statement.strip()
                if stmt:
                    conn.execute(stmt)
            # Migration: add project_number and cabinet_name columns if missing
            cur = conn.execute(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_name = 'jobs' AND table_schema = 'cabinet_extra'
                """
            )
            columns = {row["column_name"] for row in cur.fetchall()}
            if "project_number" not in columns:
                conn.execute("ALTER TABLE cabinet_extra.jobs ADD COLUMN project_number TEXT")
            if "cabinet_name" not in columns:
                conn.execute("ALTER TABLE cabinet_extra.jobs ADD COLUMN cabinet_name TEXT")

    def build_job_id(self) -> str:
        """Generate unique job ID."""
        import datetime as dt
        import uuid
        from app.utils import sanitize_token
        prefix = sanitize_token(self.config["storage"].get("job_prefix", "job"), "job")
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}"

    def job_root(self, employee_id: str, created_at: str, job_id: str) -> Path:
        """Get job root directory."""
        from app.utils import sanitize_token
        if isinstance(created_at, datetime.datetime):
            date_part = created_at.strftime("%Y-%m-%d")
        else:
            date_part = str(created_at)[:10]
        return self.storage_root / sanitize_token(employee_id) / date_part / job_id

    def resolve_job_root(self, job_row: dict[str, Any]) -> Path:
        """Resolve job root from database row."""
        return self.job_root(job_row["employee_id"], job_row["created_at"], job_row["job_id"])

    def artifact_dir(self, job_row: dict[str, Any], key: str) -> Path:
        """Get artifact directory for a job."""
        return self.resolve_job_root(job_row) / self.dirs[key]


def artifact_relpath(ctx: AppContext, job_row: dict[str, Any], path: Path | str) -> str:
    """Get relative path from job root."""
    from app.utils import resolve_db_path

    root = ctx.resolve_job_root(job_row).resolve()
    p = resolve_db_path(ctx.storage_root, str(path))

    if not p:
        return ""

    rel = p.relative_to(root)
    return str(rel).replace("\\", "/")


def contract_job_meta(job_row: dict[str, Any]) -> dict[str, Any]:
    """Extract job metadata."""
    created_at = job_row["created_at"]
    if isinstance(created_at, datetime.datetime):
        created_at = created_at.isoformat()
    return {
        "job_id": job_row["job_id"],
        "employee_id": job_row["employee_id"],
        "created_at": created_at,
        "page_count": int(job_row["page_count"]),
    }


def contract_artifact_paths(ctx: AppContext, job_row: dict[str, Any]) -> dict[str, str]:
    """Build artifact paths contract."""
    pipeline_cfg = ctx.config["pipeline"]
    return {
        "source_pdf_path": artifact_relpath(ctx, job_row, job_row["source_pdf_path"]),
        "manifest_path": f"roi/{pipeline_cfg['manifest_filename']}",
        "slot_summary_path": f"slot_yolo/{pipeline_cfg['slot_summary_filename']}",
        "component_summary_path": f"component_yolo/{pipeline_cfg['component_summary_filename']}",
        "ocr_summary_path": f"ocr/{pipeline_cfg['ocr_summary_filename']}",
        "pipeline_result_path": f"excel/{pipeline_cfg['pipeline_result_filename']}",
        "excel_path": f"excel/{pipeline_cfg['excel_filename']}",
    }
