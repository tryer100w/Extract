"""SQLAlchemy ORM 模型 - 与 PostgreSQL 数据库真实结构对齐."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Column, Integer, String, Float, DateTime, Text, BigInteger
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """SQLAlchemy 声明式基类."""
    pass


class Job(Base):
    """任务 ORM 模型 - 对应 cabinet_extra.jobs 表."""
    __tablename__ = "jobs"
    __table_args__ = {"schema": "cabinet_extra"}

    job_id = Column(String(64), primary_key=True)
    employee_id = Column(String(128), nullable=False)
    source_pdf_name = Column(String(256), nullable=False)
    source_pdf_path = Column(String(256), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    status = Column(String(64), nullable=False)
    page_count = Column(Integer, nullable=False)
    manifest_path = Column(String(256))
    slot_summary_path = Column(String(256))
    component_summary_path = Column(String(256))
    ocr_summary_path = Column(String(256))
    excel_path = Column(String(256))
    preview_dpi = Column(Integer, nullable=False)
    export_dpi = Column(Integer, nullable=False)
    project_number = Column(String(128))
    cabinet_name = Column(String(128))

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
            "page_count": self.page_count,
            "manifest_path": self.manifest_path,
            "slot_summary_path": self.slot_summary_path,
            "component_summary_path": self.component_summary_path,
            "ocr_summary_path": self.ocr_summary_path,
            "excel_path": self.excel_path,
            "preview_dpi": self.preview_dpi,
            "export_dpi": self.export_dpi,
            "project_number": self.project_number,
            "cabinet_name": self.cabinet_name,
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
    """元件映射 ORM 模型 - 对应 cabinet_extra.component_mappings 表."""
    __tablename__ = "component_mappings"
    __table_args__ = {"schema": "cabinet_extra"}

    id = Column(Integer, primary_key=True, autoincrement=True)
    text_info = Column(String(256), unique=True, nullable=False)
    line1 = Column(String(256), nullable=False, default="")
    line2 = Column(String(256), nullable=False, default="")
    line3 = Column(String(256), nullable=False, default="")
    line4 = Column(String(256), nullable=False, default="")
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
