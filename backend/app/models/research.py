"""Research business metadata and legacy checkpoint models."""

import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from core.database import Base


class ResearchSession(Base):
    """Thin product/read-model index; never stores LangGraph execution state."""

    __tablename__ = "research_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    thread_id = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    query = Column(Text, nullable=False)
    title = Column(String(255), nullable=False)
    status = Column(String(24), nullable=False, default="running", index=True)
    error_message = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    user = relationship("User", backref="research_sessions")

    def to_dict(self):
        return {
            "id": str(self.id),
            "thread_id": self.thread_id,
            "session_id": self.thread_id,
            "user_id": str(self.user_id) if self.user_id else None,
            "query": self.query,
            "title": self.title,
            "status": self.status,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ResearchCheckpoint(Base):
    """Legacy snapshot table.

    state_json/ui_state_json are retained for existing data display only. They are
    not authoritative and must never be used to resume new LangGraph executions.
    """

    __tablename__ = "research_checkpoints"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id = Column(String(64), index=True, nullable=False)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    query = Column(Text, nullable=False)
    phase = Column(String(32), nullable=False)
    iteration = Column(Integer, default=0)
    state_json = Column(JSONB, nullable=False)  # legacy, non-authoritative
    ui_state_json = Column(JSONB)  # legacy, non-authoritative
    final_report = Column(Text)  # legacy completed-session display only
    status = Column(String(16), default="running")
    error_message = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", backref="research_checkpoints")

    def to_dict(self, include_state: bool = False):
        result = {
            "id": str(self.id),
            "session_id": self.session_id,
            "user_id": str(self.user_id) if self.user_id else None,
            "query": self.query,
            "phase": self.phase,
            "iteration": self.iteration,
            "status": self.status,
            "error_message": self.error_message,
            "legacy": True,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_state:
            result["final_report"] = self.final_report
            result["state_json"] = self.state_json
            result["ui_state_json"] = self.ui_state_json
        return result

