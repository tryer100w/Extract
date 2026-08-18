"""Repository layer - data access."""
from .job_repository import (
    create_job,
    get_job,
    list_jobs,
    update_job,
)
from .roi_repository import (
    list_rois,
    replace_rois_for_page,
    update_roi_artifact_path,
)
from .component_detection_repository import (
    bulk_upsert,
    list_by_job as list_component_detections_by_job,
    delete_by_job as delete_component_detections_by_job,
    delete_by_slot,
    count_by_job as count_component_detections_by_job,
)
from .slot_detection_repository import (
    bulk_upsert as bulk_upsert_slot_detections,
    list_by_job as list_slot_detections_by_job,
    delete_by_job as delete_slot_detections_by_job,
    list_corrected_with_reviewed as list_corrected_slots_with_reviewed,
    mark_all_corrected_reviewed as mark_all_corrected_slots_reviewed,
    mark_all_slots_reviewed as mark_all_slots_reviewed,
    mark_single_slot_reviewed as mark_single_slot_reviewed,
    reset_corrected_reviewed as reset_corrected_slots_reviewed,
)
from . import component_detection_task_repository
from . import job_log_repository

__all__ = [
    "create_job",
    "get_job",
    "update_job",
    "list_jobs",
    "list_rois",
    "replace_rois_for_page",
    "update_roi_artifact_path",
    "bulk_upsert",
    "list_component_detections_by_job",
    "delete_component_detections_by_job",
    "delete_by_slot",
    "count_component_detections_by_job",
    "bulk_upsert_slot_detections",
    "list_slot_detections_by_job",
    "delete_slot_detections_by_job",
    "list_corrected_slots_with_reviewed",
    "mark_all_corrected_slots_reviewed",
    "mark_all_slots_reviewed",
    "mark_single_slot_reviewed",
    "reset_corrected_slots_reviewed",
    "component_detection_task_repository",
    "job_log_repository",
]
