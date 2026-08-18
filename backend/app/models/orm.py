"""SQLAlchemy ORM 模型 - 与 PostgreSQL 数据库真实结构对齐."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    BigInteger,
    JSON,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """SQLAlchemy 声明式基类."""
    pass


class Job(Base):
    """任务 ORM 模型 - 对应 cabinet_extra.jobs 表."""
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "style IN ('白底红字', '白底黑字', '红底白字', '黑底白字')",
            name="jobs_style_check",
        ),
        CheckConstraint(
            # 任务状态枚举白名单(与 JOB_STATUS_OPTIONS + 'review_confirmed' 对齐)。
            # review_confirmed 是 2026-08 引入的"元件审核已确认、等待导出"中间态;
            # 此处 CHECK 阻止任何代码意外写入其他字符串。
            "status IN ("
            "'uploaded', 'annotating', 'queued', "
            "'processing_export', 'processing_slot_yolo', 'pending_slot_detection', "
            "'waiting_slot_review', 'processing_component_yolo', 'processing_ocr', "
            "'waiting_component_review', 'review_confirmed', 'detect_queued', "
            "'processing_excel', 'completed', 'failed'"
            ")",
            name="jobs_status_check",
        ),
        {"schema": "cabinet_extra"},
    )

    job_id = Column(String(64), primary_key=True)
    employee_id = Column(String(128), nullable=False)
    source_pdf_name = Column(String(256), nullable=False)
    source_pdf_path = Column(String(256), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    status = Column(String(64), nullable=False)
    page_count = Column(Integer, nullable=False)
    manifest_path = Column(String(256))
    excel_path = Column(String(256))
    preview_dpi = Column(Integer, nullable=False)
    export_dpi = Column(Integer, nullable=False)
    project_number = Column(String(128))
    cabinet_name = Column(String(128))
    # 风格字段：用户上传时选择的白底/白字系列基色。
    # 三角+R 检出时由后端按基色规则翻转为'白底红字'/'红底白字'，未检出则保持默认基色。
    # 枚举: '白底红字' / '白底黑字' / '红底白字' / '黑底白字'，默认值 '白底黑字'。
    style = Column(String(16), nullable=False, default="白底黑字")

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "job_id": self.job_id,
            "employee_id": self.employee_id,
            "source_pdf_name": self.source_pdf_name,
            "source_pdf_path": self.source_pdf_path,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "status": self.status,
            "page_count": self.page_count or 0,
            "manifest_path": self.manifest_path,
            "excel_path": self.excel_path,
            "preview_dpi": self.preview_dpi,
            "export_dpi": self.export_dpi,
            "project_number": self.project_number,
            "cabinet_name": self.cabinet_name,
            "style": self.style or "白底黑字",
        }


class Roi(Base):
    """ROI ORM 模型 - 对应 cabinet_extra.rois 表."""
    __tablename__ = "rois"
    __table_args__ = {"schema": "cabinet_extra"}

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, index=True)
    page_index = Column(Integer, nullable=False)
    roi_index = Column(Integer, nullable=False)
    label = Column(String(32), nullable=False)
    x0 = Column(Integer, nullable=False)
    y0 = Column(Integer, nullable=False)
    x1 = Column(Integer, nullable=False)
    y1 = Column(Integer, nullable=False)
    preview_w = Column(Integer, nullable=False)
    preview_h = Column(Integer, nullable=False)
    pdf_x0 = Column(Float, nullable=False)
    pdf_y0 = Column(Float, nullable=False)
    pdf_x1 = Column(Float, nullable=False)
    pdf_y1 = Column(Float, nullable=False)
    artifact_path = Column(String(256))
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "job_id": self.job_id,
            "page_index": self.page_index,
            "roi_index": self.roi_index,
            "label": self.label,
            "x0": self.x0,
            "y0": self.y0,
            "x1": self.x1,
            "y1": self.y1,
            "preview_w": self.preview_w,
            "preview_h": self.preview_h,
            "pdf_x0": self.pdf_x0,
            "pdf_y0": self.pdf_y0,
            "pdf_x1": self.pdf_x1,
            "pdf_y1": self.pdf_y1,
            "artifact_path": self.artifact_path,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class JobLog(Base):
    """任务日志 ORM 模型 - 对应 cabinet_extra.job_logs 表."""
    __tablename__ = "job_logs"
    __table_args__ = {"schema": "cabinet_extra"}

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, index=True)
    log_level = Column(String(16), nullable=False)
    step_name = Column(String(128), nullable=False)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "job_id": self.job_id,
            "log_level": self.log_level,
            "step_name": self.step_name,
            "message": self.message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ComponentMapping(Base):
    """元件映射 ORM 模型 - 对应 cabinet_extra.component_mappings 表.

    字段宽度严格对齐 PG 实际列定义(varchar(32) 来自 alter.md):
      - id INTEGER(同 component_detections/rois, sequence)
      - text_info VARCHAR(32) UNIQUE NOT NULL
      - line1-4 VARCHAR(32) NOT NULL DEFAULT ''
      - created_at/updated_at TIMESTAMPTZ DEFAULT now()

    历史背景: ORM 之前写 String(256),但 PG 实际列是 varchar(32);
    若 ORM 端不做修正,SQLAlchemy 在 INSERT 时不校验长度,会让超长值被 PG 截断/抛错。
    """
    __tablename__ = "component_mappings"
    __table_args__ = {"schema": "cabinet_extra"}

    id = Column(Integer, primary_key=True, autoincrement=True)
    text_info = Column(String(32), unique=True, nullable=False)
    line1 = Column(String(32), nullable=False, default="")
    line2 = Column(String(32), nullable=False, default="")
    line3 = Column(String(32), nullable=False, default="")
    line4 = Column(String(32), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "text_info": self.text_info,
            "line1": self.line1,
            "line2": self.line2,
            "line3": self.line3,
            "line4": self.line4,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ComponentDetection(Base):
    """元件检测明细 ORM - 对应 cabinet_extra.component_detections 表.

    字段类型严格对齐实际库定义(alter.md 已执行):
      - id INTEGER(同 component_mappings/rois)
      - job_id VARCHAR(64)(同 jobs.job_id)
      - slot_id VARCHAR(128)(同 job_logs.step_name)
      - detection_id VARCHAR(64) UNIQUE
      - score DOUBLE PRECISION
      - id_text/specification/line1-4/review_reason VARCHAR(64) NOT NULL DEFAULT ''
      - top_left_corner/top_right_corner VARCHAR(32) NOT NULL DEFAULT ''
      - style VARCHAR(16) NOT NULL DEFAULT '白底黑字' CHECK
      - created_at/updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
    """
    __tablename__ = "component_detections"
    __table_args__ = (
        CheckConstraint(
            "style IN ('白底红字', '白底黑字', '红底白字', '黑底白字')",
            name="component_detections_style_check",
        ),
        {"schema": "cabinet_extra"},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, index=True)
    slot_id = Column(String(128), nullable=False)
    detection_id = Column(String(64), nullable=False)
    score = Column(Float)
    id_text = Column(String(64), nullable=False, default="")
    specification = Column(String(64), nullable=False, default="")
    line1 = Column(String(64), nullable=False, default="")
    line2 = Column(String(64), nullable=False, default="")
    line3 = Column(String(64), nullable=False, default="")
    line4 = Column(String(64), nullable=False, default="")
    top_left_corner = Column(String(32), nullable=False, default="")
    top_right_corner = Column(String(32), nullable=False, default="")
    review_reason = Column(String(64), nullable=False, default="")
    style = Column(String(16), nullable=False, default="白底黑字")
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "job_id": self.job_id,
            "slot_id": self.slot_id,
            "detection_id": self.detection_id,
            "score": self.score,
            "id_text": self.id_text,
            "specification": self.specification,
            "line1": self.line1,
            "line2": self.line2,
            "line3": self.line3,
            "line4": self.line4,
            "top_left_corner": self.top_left_corner,
            "top_right_corner": self.top_right_corner,
            "review_reason": self.review_reason,
            "style": self.style,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SlotDetection(Base):
    """仓位检测明细 ORM - 对应 cabinet_extra.slot_detections 表.

    字段类型严格对齐当前 cabinet_extra 已有约定:
      - id INTEGER(同 component_detections)
      - job_id VARCHAR(64)(同 jobs.job_id)
      - roi_id VARCHAR(128)(同 job_logs.step_name)
      - slot_index INTEGER(同 rois.page_index)
      - version VARCHAR(16) CHECK(枚举 raw/corrected/decision)
      - bbox_x0/y0/x1/y1 INTEGER(同 rois.x0/y0/x1/y1) + CHECK (x1>x0, y1>y0)
      - confidence DOUBLE PRECISION(同 rois.pdf_*) + CHECK 0..1
      - source_label VARCHAR(64)(同 jobs.status)
      - slot_crop_path VARCHAR(128)(alter.md 实际库定义)
      - decision VARCHAR(16) CHECK(枚举 approved/rejected/modified,允许 NULL)

    注:UniqueConstraint/ForeignKey 在 DB 端已定义,ORM 端不重复声明以避免 SQLAlchemy 2.0
    对字符串列名解析报错;CheckConstraint 用 SQL 字符串不依赖 Column 解析,保留.
    """
    __tablename__ = "slot_detections"
    __table_args__ = (
        CheckConstraint(
            "version IN ('raw', 'corrected', 'decision')",
            name="slot_detections_version_check",
        ),
        CheckConstraint(
            "bbox_x1 > bbox_x0 AND bbox_y1 > bbox_y0",
            name="slot_detections_bbox_check",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="slot_detections_confidence_check",
        ),
        CheckConstraint(
            "decision IS NULL OR decision IN ('approved', 'rejected', 'modified')",
            name="slot_detections_decision_check",
        ),
        {"schema": "cabinet_extra"},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, index=True)
    roi_id = Column(String(128), nullable=False)
    slot_index = Column(Integer, nullable=False)
    version = Column(String(16), nullable=False, default="raw")
    bbox_x0 = Column(Integer, nullable=False)
    bbox_y0 = Column(Integer, nullable=False)
    bbox_x1 = Column(Integer, nullable=False)
    bbox_y1 = Column(Integer, nullable=False)
    confidence = Column(Float)
    source_label = Column(String(64))
    slot_crop_path = Column(String(128))
    decision = Column(String(16))
    page_index = Column(Integer)
    page_number = Column(Integer)
    reviewed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "job_id": self.job_id,
            "roi_id": self.roi_id,
            "slot_index": self.slot_index,
            "version": self.version,
            "bbox_x0": self.bbox_x0,
            "bbox_y0": self.bbox_y0,
            "bbox_x1": self.bbox_x1,
            "bbox_y1": self.bbox_y1,
            "confidence": self.confidence,
            "source_label": self.source_label,
            "slot_crop_path": self.slot_crop_path,
            "decision": self.decision,
            "page_index": self.page_index,
            "page_number": self.page_number,
            "reviewed": bool(self.reviewed),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ComponentDetectionTask(Base):
    """元件检测任务 ORM - 对应 cabinet_extra.component_detection_tasks 表.

    用于 MQ 异步化后的元件检测任务状态/结果/错误持久化:
      - task_id VARCHAR(64) UNIQUE(UUID4 hex)
      - job_id VARCHAR(64) INDEX,FK→jobs.job_id ON DELETE CASCADE
      - roi_index INTEGER NOT NULL
      - slot_index INTEGER NOT NULL
      - status VARCHAR(16) CHECK(queued/running/succeeded/failed/cancelled)
      - payload JSONB(请求参数快照)
      - result_summary JSONB(成功后填入 detection 数量、耗时等)
      - error_message TEXT
      - queued_at/started_at/finished_at TIMESTAMPTZ
    """
    __tablename__ = "component_detection_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="component_detection_tasks_status_check",
        ),
        {"schema": "cabinet_extra"},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(64), nullable=False)
    job_id = Column(String(64), nullable=False, index=True)
    roi_index = Column(Integer, nullable=False)
    slot_index = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="queued")
    payload = Column(JSONB, nullable=True)
    result_summary = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    queued_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    def to_dict(self) -> dict:
        """转换为字典."""
        return {
            "id": self.id,
            "task_id": self.task_id,
            "job_id": self.job_id,
            "roi_index": self.roi_index,
            "slot_index": self.slot_index,
            "status": self.status,
            "payload": self.payload,
            "result_summary": self.result_summary,
            "error_message": self.error_message,
            "queued_at": self.queued_at.isoformat() if self.queued_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }
