"""Private knowledge-base authorization boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
from uuid import UUID


class KnowledgeBaseAccessDenied(LookupError):
    """Raised without revealing whether another tenant owns the requested KB."""


@dataclass(frozen=True)
class AuthorizedKnowledgeBase:
    knowledge_base_id: str
    user_id: str
    display_name: str


class KnowledgeBaseAccessService:
    """Resolve untrusted API input to a tenant-scoped, stable KB identity."""

    @staticmethod
    def authorize(
        db: Any,
        *,
        user_id: Any,
        knowledge_base_id: Optional[str] = None,
        kb_name: Optional[str] = None,
        model: Any = None,
    ) -> AuthorizedKnowledgeBase:
        if model is None:
            try:
                from models.knowledge import KnowledgeBase as model
            except ImportError:  # pragma: no cover - package import mode
                from app.models.knowledge import KnowledgeBase as model
        KnowledgeBase = model

        if not user_id:
            raise KnowledgeBaseAccessDenied("authentication required for local search")

        query = db.query(KnowledgeBase).filter(KnowledgeBase.user_id == user_id)
        if knowledge_base_id:
            try:
                parsed = UUID(str(knowledge_base_id))
            except (TypeError, ValueError) as exc:
                raise KnowledgeBaseAccessDenied("knowledge base not found") from exc
            query = query.filter(KnowledgeBase.id == parsed)
        elif kb_name:
            # Compatibility only: the name is resolved inside the authenticated
            # tenant and never reaches Milvus as storage identity.
            query = query.filter(KnowledgeBase.name == str(kb_name))
        else:
            raise KnowledgeBaseAccessDenied("a knowledge base must be selected")

        kb = query.first()
        if kb is None:
            raise KnowledgeBaseAccessDenied("knowledge base not found")
        return AuthorizedKnowledgeBase(
            knowledge_base_id=str(kb.id),
            user_id=str(kb.user_id),
            display_name=str(kb.name),
        )

    @staticmethod
    def authorize_document(db: Any, *, scope: AuthorizedKnowledgeBase, document_id: str):
        try:
            from models.knowledge import Document
        except ImportError:  # pragma: no cover
            from app.models.knowledge import Document
        try:
            parsed = UUID(str(document_id))
        except (TypeError, ValueError) as exc:
            raise KnowledgeBaseAccessDenied("document not found") from exc
        document = db.query(Document).filter(
            Document.id == parsed,
            Document.knowledge_base_id == UUID(scope.knowledge_base_id),
            Document.user_id == UUID(scope.user_id),
        ).first()
        if document is None:
            raise KnowledgeBaseAccessDenied("document not found")
        return document
