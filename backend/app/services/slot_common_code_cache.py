"""Shim for backward compat — real impl moved to app.services.jobs.slot_common_code_cache."""
from app.services.jobs.slot_common_code_cache import *  # noqa: F401,F403
__all__ = [  # type: ignore
    "put_slot_common_code",
    "put_slot_common_code_bulk",
    "get_slot_common_code",
    "get_all_slot_common_codes",
]
