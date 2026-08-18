"""Shim for backward compat — real impl moved to app.services.component.mapping_service."""
from app.services.component.mapping_service import (  # noqa: F401
    _CACHE_KEY,
    _CACHE_TTL,
    _invalidate_cache,
    _load_from_cache,
    _load_from_db,
    _store_to_cache,
    create_mapping_item,
    create_mapping_item_async,
    delete_mapping_item,
    delete_mapping_item_async,
    list_mappings,
    list_mappings_async,
    load_component_mapping,
    update_mapping_cache_row,
    update_mapping_cache_row_async,
    update_mapping_item,
    update_mapping_item_async,
)
__all__ = [  # type: ignore
    "_CACHE_KEY", "_CACHE_TTL",
    "_load_from_cache", "_store_to_cache", "_invalidate_cache", "_load_from_db",
    "load_component_mapping",
    "list_mappings", "create_mapping_item", "update_mapping_item", "delete_mapping_item",
    "list_mappings_async", "create_mapping_item_async", "update_mapping_item_async", "delete_mapping_item_async",
    "update_mapping_cache_row", "update_mapping_cache_row_async",
]
