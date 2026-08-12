"""Business metadata repository for DeepResearch sessions.

This repository never reads or writes LangGraph ResearchState.
"""

import asyncio
from datetime import datetime
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from core.database import SessionLocal
from models.research import ResearchSession


class ResearchSessionRepository:
    def _db(self) -> Session:
        return SessionLocal()

    @staticmethod
    def _user_uuid(user_id: Optional[str]):
        return UUID(user_id) if user_id else None

    def create_session(
        self, thread_id: str, query: str, user_id: Optional[str] = None
    ) -> Dict:
        db = self._db()
        try:
            session = db.query(ResearchSession).filter_by(thread_id=thread_id).first()
            if session is None:
                session = ResearchSession(
                    thread_id=thread_id,
                    user_id=self._user_uuid(user_id),
                    query=query,
                    title=(query.strip()[:255] or "深度研究"),
                    status="running",
                )
                db.add(session)
            else:
                session.query = query
                session.title = (query.strip()[:255] or "深度研究")
                if user_id:
                    session.user_id = self._user_uuid(user_id)
                session.status = "running"
                session.error_message = None
                session.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(session)
            return session.to_dict()
        finally:
            db.close()

    def get_session(self, thread_id: str) -> Optional[Dict]:
        db = self._db()
        try:
            session = db.query(ResearchSession).filter_by(thread_id=thread_id).first()
            return session.to_dict() if session else None
        finally:
            db.close()

    def list_sessions(
        self,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict]:
        db = self._db()
        try:
            query = db.query(ResearchSession)
            if user_id:
                query = query.filter(
                    ResearchSession.user_id == self._user_uuid(user_id)
                )
            if status:
                query = query.filter(ResearchSession.status == status)
            rows = query.order_by(ResearchSession.created_at.desc()).limit(limit).all()
            return [row.to_dict() for row in rows]
        finally:
            db.close()

    def update_status(
        self, thread_id: str, status: str, error_message: Optional[str] = None
    ) -> bool:
        db = self._db()
        try:
            session = db.query(ResearchSession).filter_by(thread_id=thread_id).first()
            if session is None:
                return False
            session.status = status
            session.error_message = error_message
            session.updated_at = datetime.utcnow()
            db.commit()
            return True
        finally:
            db.close()

    def delete_session(self, thread_id: str) -> bool:
        db = self._db()
        try:
            deleted = db.query(ResearchSession).filter_by(
                thread_id=thread_id
            ).delete()
            db.commit()
            return deleted > 0
        finally:
            db.close()

    async def acreate_session(self, *args, **kwargs):
        return await asyncio.to_thread(self.create_session, *args, **kwargs)

    async def aget_session(self, *args, **kwargs):
        return await asyncio.to_thread(self.get_session, *args, **kwargs)

    async def alist_sessions(self, *args, **kwargs):
        return await asyncio.to_thread(self.list_sessions, *args, **kwargs)

    async def aupdate_status(self, *args, **kwargs):
        return await asyncio.to_thread(self.update_status, *args, **kwargs)

    async def adelete_session(self, *args, **kwargs):
        return await asyncio.to_thread(self.delete_session, *args, **kwargs)

