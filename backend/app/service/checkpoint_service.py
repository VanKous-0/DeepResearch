"""Read-only compatibility access for pre-PostgresSaver research snapshots.

New DeepResearch sessions never write or resume from this table. Official
LangGraph PostgreSQL checkpoints are the sole execution-state source.
"""

import logging
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from core.database import SessionLocal
from models.research import ResearchCheckpoint

logger = logging.getLogger(__name__)


class LegacyCheckpointService:
    def _get_db(self) -> Session:
        return SessionLocal()

    def load_full_checkpoint(self, session_id: str) -> Optional[Dict]:
        """Load legacy data for completed-history display only."""

        db = self._get_db()
        try:
            row = (
                db.query(ResearchCheckpoint)
                .filter(ResearchCheckpoint.session_id == session_id)
                .order_by(ResearchCheckpoint.updated_at.desc())
                .first()
            )
            return row.to_dict(include_state=True) if row else None
        finally:
            db.close()

    def get_checkpoint_info(self, session_id: str) -> Optional[Dict]:
        db = self._get_db()
        try:
            row = (
                db.query(ResearchCheckpoint)
                .filter(ResearchCheckpoint.session_id == session_id)
                .order_by(ResearchCheckpoint.updated_at.desc())
                .first()
            )
            return row.to_dict() if row else None
        finally:
            db.close()

    def list_checkpoints(
        self, user_id=None, status: Optional[str] = None, limit: int = 20
    ) -> List[Dict]:
        db = self._get_db()
        try:
            query = db.query(ResearchCheckpoint)
            if user_id:
                query = query.filter(ResearchCheckpoint.user_id == UUID(user_id))
            if status:
                query = query.filter(ResearchCheckpoint.status == status)
            return [
                row.to_dict()
                for row in query.order_by(ResearchCheckpoint.created_at.desc())
                .limit(limit)
                .all()
            ]
        finally:
            db.close()

    def delete_checkpoint(self, session_id: str) -> bool:
        db = self._get_db()
        try:
            deleted = db.query(ResearchCheckpoint).filter(
                ResearchCheckpoint.session_id == session_id
            ).delete()
            db.commit()
            return deleted > 0
        finally:
            db.close()


_legacy_checkpoint_service = None


def get_checkpoint_service() -> LegacyCheckpointService:
    """Compatibility accessor; not used by new Graph execution."""

    global _legacy_checkpoint_service
    if _legacy_checkpoint_service is None:
        _legacy_checkpoint_service = LegacyCheckpointService()
    return _legacy_checkpoint_service

