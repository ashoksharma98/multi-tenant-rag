import enum
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    Computed,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class DocumentStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class Document(Base, TimestampMixin):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_type: Mapped[str] = mapped_column(String(50), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[DocumentStatus] = mapped_column(
        String(20), default=DocumentStatus.PENDING, nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Processing attempts since the last upload. Kept here because a killed
    # worker can't count its own crashes.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    # 1-based numbers of PDF pages left out for having little or no text.
    skipped_pages: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), default=list, server_default="{}", nullable=False
    )

    # SHA-256 (hex) of the raw uploaded bytes, used for tenant-scoped content
    # deduplication. Nullable because documents ingested before this column
    # existed have no retroactive hash (their original bytes are gone -- they
    # were only ever held in memory/the broker, never persisted). NULLs are
    # exempt from the unique constraint below, which is exactly what we want.
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        "DocumentChunk", back_populates="document", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # One row per distinct content per tenant. Deduplication is
        # tenant-scoped (not per-user): the knowledge base is shared within a
        # tenant, so any user re-uploading content another user already
        # ingested should hit the same row.
        UniqueConstraint("tenant_id", "content_hash", name="uq_documents_tenant_content_hash"),
    )


class DocumentChunk(Base, TimestampMixin):
    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Where the text came from: a 1-based PDF page, or a Markdown heading.
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # 1536 dims to match OpenAI's text-embedding-3-small.
    embedding = mapped_column(Vector(1536), nullable=True)

    search_vector = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', content)",
            persisted=True,
        ),
        nullable=True,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")


# HNSW for approximate nearest-neighbor search on the dense vector column;
# GIN for the sparse full-text column -- together they back the hybrid
# search in app/services/retrieval.py.
Index(
    "ix_document_chunks_embedding_hnsw",
    DocumentChunk.embedding,
    postgresql_using="hnsw",
    postgresql_with={"m": 16, "ef_construction": 64},
    postgresql_ops={"embedding": "vector_cosine_ops"},
)

Index(
    "ix_document_chunks_search_vector_gin",
    DocumentChunk.search_vector,
    postgresql_using="gin",
)
