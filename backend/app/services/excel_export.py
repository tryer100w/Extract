"""Shim for backward compat — real impl moved to app.services.jobs.excel_export."""
from app.services.jobs.excel_export import *  # noqa: F401,F403
__all__ = ["generate_excel", "generate_demo_excel"]  # type: ignore
