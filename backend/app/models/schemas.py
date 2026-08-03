"""Models schemas 兼容层。

实际实现已迁移到：
- app.core.context (AppContext, artifact_relpath, contract_*)
- app.models.database (DB_SCHEMA, JOB_STATUS_OPTIONS, etc.)
此文件保留以保持向后兼容。
"""
from app.core.context import AppContext, artifact_relpath, contract_job_meta, contract_artifact_paths
from app.models.database import DB_SCHEMA, JOB_STATUS_OPTIONS, PIPELINE_SCHEMA_VERSION, LEGACY_API_SCHEMA_VERSION

__all__ = [
    "AppContext",
    "DB_SCHEMA",
    "JOB_STATUS_OPTIONS",
    "PIPELINE_SCHEMA_VERSION",
    "LEGACY_API_SCHEMA_VERSION",
    "artifact_relpath",
    "contract_job_meta",
    "contract_artifact_paths",
]
