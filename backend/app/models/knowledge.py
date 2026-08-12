"""知识库相关模型"""
import uuid
from datetime import datetime
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.database import Base


class KnowledgeBase(Base):
    """知识库模型"""
    __tablename__ = "knowledge_bases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    name = Column(String(255), nullable=False)
    description = Column(Text)
    document_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # 关系
    user = relationship("User", back_populates="knowledge_bases")
    documents = relationship("Document", back_populates="knowledge_base", cascade="all, delete-orphan")


class Document(Base):
    """文档模型"""
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    knowledge_base_id = Column(UUID(as_uuid=True), ForeignKey("knowledge_bases.id", ondelete="CASCADE"))
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    filename = Column(String(255), nullable=False)
    file_type = Column(String(50))
    file_size = Column(BigInteger)
    file_path = Column(String(500))
    status = Column(String(50), default="pending")  # pending, processing, completed, failed
    chunk_count = Column(Integer, default=0)
    error_message = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # 关系
    knowledge_base = relationship("KnowledgeBase", back_populates="documents")
    user = relationship("User", back_populates="documents")
    chunks = relationship("KnowledgeChunk", back_populates="document", cascade="all, delete-orphan")
    ingestion_operation = relationship(
        "DocumentIngestionOperation",
        back_populates="document",
        cascade="all, delete-orphan",
        uselist=False,
    )


class KnowledgeChunk(Base):
    """Canonical Local RAG V2 chunk metadata and lexical corpus.

    Dense vectors live in Milvus. The original text and stable identities live in
    PostgreSQL so lexical retrieval, neighbour expansion and provenance do not
    depend on a mutable collection name.
    """

    __tablename__ = "knowledge_chunks_v2"

    id = Column(String(64), primary_key=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_base_id = Column(
        UUID(as_uuid=True), ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename = Column(String(255), nullable=False)
    file_type = Column(String(50))
    chunk_index = Column(Integer, nullable=False)
    page_start = Column(Integer)
    page_end = Column(Integer)
    heading = Column(String(1000))
    section_path = Column(JSON, default=list)
    original_content = Column(Text, nullable=False)
    retrieval_content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False, index=True)
    previous_chunk_id = Column(String(64))
    next_chunk_id = Column(String(64))
    parent_section_id = Column(String(64))
    block_id = Column(String(128))
    created_at = Column(DateTime, default=datetime.utcnow)

    document = relationship("Document", back_populates="chunks")


class DocumentIngestionOperation(Base):
    """Durable state for one logical Local RAG V2 document ingestion."""

    __tablename__ = "document_ingestion_operations"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "knowledge_base_id", "document_id",
            name="uq_document_ingestion_operation_scope",
        ),
    )

    operation_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    knowledge_base_id = Column(
        UUID(as_uuid=True), ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    status = Column(String(32), nullable=False, default="PENDING", index=True)
    external_task_id = Column(String(255), index=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    last_error = Column(Text)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(
        DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    started_at = Column(DateTime)
    finished_at = Column(DateTime)

    document = relationship("Document", back_populates="ingestion_operation")
