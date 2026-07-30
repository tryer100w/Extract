"""ORM 模型 - SQLAlchemy 声明式基类."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """SQLAlchemy 声明式基类."""
    pass


class JobLog(Base):
    """任务日志 ORM 模型."""
    __tablename__ = "job_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, nullable=False, index=True)
    log_level = Column(String, nullable=False)
    step_name = Column(String, nullable=False)
    message = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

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