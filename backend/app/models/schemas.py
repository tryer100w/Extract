"""Data models and schemas."""
from __future__ import annotations

import os
import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import RealDictCursor


DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS cabinet_extra.jobs (
    job_id TEXT PRIMARY KEY,
    employee_id TEXT NOT NULL,
    source_pdf_name TEXT NOT NULL,
    source_pdf_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    page_count INTEGER NOT NULL,
    pipeline_mode TEXT NOT NULL,
    manifest_path TEXT,
    slot_summary_path TEXT,
    component_summary_path TEXT,
    ocr_summary_path TEXT,
    excel_path TEXT,
    error_message TEXT,
    preview_dpi INTEGER NOT NULL,
    export_dpi INTEGER NOT NULL,
    project_number TEXT,
    cabinet_name TEXT
);

CREATE TABLE IF NOT EXISTS cabinet_extra.rois (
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
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, page_index, roi_index)
);
"""

JOB_STATUS_OPTIONS = [
    "uploaded",
    "annotating",
    "queued",
    "processing_export",
    "processing_slot_yolo",
    "pending_slot_detection",
    "waiting_slot_review",
    "processing_component_yolo",
    "processing_ocr",
    "waiting_component_review",
    "processing_excel",
    "completed",
    "failed",
]

PIPELINE_SCHEMA_VERSION = "ui_extract_roi_pipeline_v1"
LEGACY_API_SCHEMA_VERSION = "api_freeze_v1"


class PgConnectionWrapper:
    """Wraps psycopg2 connection to provide sqlite3-like API."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __enter__(self) -> "PgConnectionWrapper":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        self._conn.close()

    def _prepare_query(self, query: str) -> str:
        """Replace SQLite ? placeholders with PostgreSQL %s."""
        return query.replace("?", "%s")

    def execute(self, query: str, params: Any = None) -> Any:
        """Execute a query and return cursor."""
        query = self._prepare_query(query)
        cur = self._conn.cursor(cursor_factory=RealDictCursor)
        if params is not None:
            cur.execute(query, params)
        else:
            cur.execute(query)
        return cur

    def executemany(self, query: str, params_list: list[Any]) -> Any:
        """Execute a query multiple times."""
        query = self._prepare_query(query)
        cur = self._conn.cursor(cursor_factory=RealDictCursor)
        cur.executemany(query, params_list)
        return cur

    def cursor(self) -> Any:
        """Return a cursor with RealDictCursor factory."""
        return self._conn.cursor(cursor_factory=RealDictCursor)

    def commit(self) -> None:
        """Commit the transaction."""
        self._conn.commit()

    def rollback(self) -> None:
        """Rollback the transaction."""
        self._conn.rollback()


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

    @property
    def dirs(self) -> dict[str, str]:
        return self.config["storage"]["dirs"]

    def ensure_runtime_dirs(self) -> None:
        """Ensure all runtime directories exist."""
        from ..core.utils import ensure_dir
        ensure_dir(self.storage_root)

    def connect(self) -> PgConnectionWrapper:
        """Create database connection."""
        conn = psycopg2.connect(
            host=self.db_config["host"],
            port=self.db_config["port"],
            dbname=self.db_config["dbname"],
            user=self.db_config["user"],
            password=self.db_config["password"],
            sslmode=self.db_config.get("sslmode", "prefer"),
            connect_timeout=self.db_config.get("connect_timeout", 10),
        )
        return PgConnectionWrapper(conn)

    def init_db(self) -> None:
        """Initialize database schema."""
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
        from ..core.utils import sanitize_token
        prefix = sanitize_token(self.config["storage"].get("job_prefix", "job"), "job")
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}"

    def job_root(self, employee_id: str, created_at: str, job_id: str) -> Path:
        """Get job root directory."""
        from ..core.utils import sanitize_token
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
    from ..core.utils import resolve_db_path
    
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
        "pipeline_mode": job_row.get("pipeline_mode", "real"),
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
