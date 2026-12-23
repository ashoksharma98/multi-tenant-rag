import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_tenant_db
from app.core.config import settings
from app.core.tokens import count_text_tokens
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.services.chunking import RecursiveTokenChunker
from app.services.embedding import BaseEmbeddingService
from app.services.extractor import DocumentExtractor, ExtractedPage

# Canonical MIME type per accepted extension (see DocumentExtractor).
ALLOWED_UPLOAD_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "txt": "text/plain",
    "md": "text/markdown",
}


@dataclass(frozen=True)
class SourceChunk:
    text: str
    page_number: int | None
    section: str | None


_MARKDOWN_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", re.MULTILINE)


class DocumentProcessingError(Exception):
    """
    A permanent failure: the input itself is unprocessable (bad format, no
    extractable text, ...). Retrying the exact same bytes will never succeed,
    unlike a transient failure (e.g. the embedding API being briefly down).
    """


class DocumentIngestionService:
    """Orchestrates document parsing, chunking, embedding, and storage."""

    def __init__(
        self,
        db: AsyncSession,
        embedding_service: BaseEmbeddingService | None = None,
        chunk_size: int = 500,
        chunk_overlap: int = 100,
    ):
        # embedding_service is only required for `process_document` (the
        # Celery task always provides one); `create_pending_document` doesn't
        # need it, so callers that only do that can omit it.
        self.db = db
        self.embedding_service = embedding_service
        self.chunker = RecursiveTokenChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

    @staticmethod
    def compute_content_hash(file_bytes: bytes) -> str:
        """SHA-256 of the raw bytes -- the dedup key. Content-based (not
        filename-based) so a re-uploaded file is caught even if renamed, and
        two different files that happen to share a name are not conflated."""
        return hashlib.sha256(file_bytes).hexdigest()

    def split_pages(self, pages: list[ExtractedPage], content_type: str) -> list[SourceChunk]:
        """
        Chunks each page on its own, so every chunk has exactly one page number.
        The cost: a sentence that runs over a page break is split there.
        """
        chunks = []
        for page in pages:
            headings = (
                [(m.start(), m[1][:255]) for m in _MARKDOWN_HEADING.finditer(page.text)]
                if content_type == ALLOWED_UPLOAD_TYPES["md"]
                else []
            )
            position = 0
            for text in self.chunker.split_text(page.text):
                # Chunks are in order but may overlap, so search on from the
                # start of the previous one.
                position = max(page.text.find(text, position), position)
                section = next((h for at, h in reversed(headings) if at <= position), None)
                chunks.append(SourceChunk(text, page.number, section))
        return chunks

    async def _find_by_hash(self, tenant_id: uuid.UUID, content_hash: str) -> Document | None:
        stmt = select(Document).where(
            Document.tenant_id == tenant_id,
            Document.content_hash == content_hash,
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def _reset_for_reprocessing(
        self, doc: Document, filename: str, content_type: str, file_size_bytes: int
    ) -> Document:
        """A previous ingestion attempt at this exact content permanently
        failed (e.g. corrupt extract) or was transient-retried to exhaustion.
        Re-use the same row rather than insert a second one with the same
        hash -- the unique constraint wouldn't allow that anyway, and keeping
        one row per content means this is a genuine retry, not a new upload."""
        doc.title = filename
        doc.file_type = content_type
        doc.file_size_bytes = file_size_bytes
        doc.status = DocumentStatus.PENDING
        doc.error_message = None
        doc.skipped_pages = []
        await self.db.commit()
        await self.db.refresh(doc)
        return doc

    async def get_or_create_pending_document(
        self,
        tenant_id: uuid.UUID,
        filename: str,
        content_type: str,
        file_size_bytes: int,
        content_hash: str,
    ) -> tuple[Document, bool]:
        """
        Creates the Document row immediately so the upload request can return
        right away; the slow extract/chunk/embed work happens later, out of
        band, via `process_document`. Deduplicates on (tenant_id,
        content_hash) first -- if this exact content already exists for the
        tenant, no new row, no new embedding work.

        Returns (document, is_duplicate):
        - is_duplicate=True: identical content already exists and is
          pending/processing/completed -- the caller must NOT enqueue a
          processing task or charge credits for this request.
        - is_duplicate=False: either genuinely new content, or a previously
          FAILED document at this hash that's now been reset to PENDING for
          a fresh attempt -- the caller should enqueue processing as usual.
        """
        existing = await self._find_by_hash(tenant_id, content_hash)
        if existing is not None:
            if existing.status == DocumentStatus.FAILED:
                doc = await self._reset_for_reprocessing(
                    existing, filename, content_type, file_size_bytes
                )
                return doc, False
            return existing, True

        doc = Document(
            title=filename,
            file_path=f"storage/{tenant_id}/{filename}",
            file_type=content_type,
            file_size_bytes=file_size_bytes,
            content_hash=content_hash,
            tenant_id=tenant_id,
            status=DocumentStatus.PENDING,
        )
        self.db.add(doc)
        try:
            await self.db.commit()
        except IntegrityError:
            # Lost a race with a concurrent upload of the same content for
            # this tenant -- the unique constraint caught what the earlier
            # SELECT couldn't. Fall back to whatever that other request
            # created/left behind, same as the non-racy duplicate path above.
            await self.db.rollback()
            existing = await self._find_by_hash(tenant_id, content_hash)
            if existing is None:
                raise  # pragma: no cover -- constraint violation implies it must exist
            if existing.status == DocumentStatus.FAILED:
                doc = await self._reset_for_reprocessing(
                    existing, filename, content_type, file_size_bytes
                )
                return doc, False
            return existing, True

        await self.db.refresh(doc)
        return doc, False

    async def handle_upload(
        self, *, file: UploadFile, tenant_id: uuid.UUID, user_id: uuid.UUID
    ) -> tuple[Document, bool]:
        """
        Validates an incoming upload, deduplicates it, and (if genuinely new)
        queues it for async processing. Returns (document, is_duplicate) --
        the caller maps that to the response status code (202 new vs 200
        reused).
        """
        if not file.filename:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No file provided.")

        # Never trust the client's path or declared MIME type: keep only the
        # base name, and derive the canonical type from the extension.
        filename = os.path.basename(file.filename.replace("\\", "/")).strip()[:255]
        file_ext = os.path.splitext(filename)[1].lstrip(".").lower()
        content_type = ALLOWED_UPLOAD_TYPES.get(file_ext)
        if not filename or content_type is None:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "Unsupported file type. Supported types: PDF, TXT, MD.",
            )

        # Read at most limit+1 bytes so an oversized upload can't be buffered whole.
        file_bytes = await file.read(settings.MAX_UPLOAD_SIZE_BYTES + 1)
        if len(file_bytes) > settings.MAX_UPLOAD_SIZE_BYTES:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"File exceeds the {settings.MAX_UPLOAD_SIZE_BYTES} byte upload limit.",
            )
        if not file_bytes:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")
        if file_ext == "pdf" and not file_bytes.lstrip().startswith(b"%PDF"):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "The file is not a valid PDF document."
            )

        content_hash = self.compute_content_hash(file_bytes)

        doc, is_duplicate = await self.get_or_create_pending_document(
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            file_size_bytes=len(file_bytes),
            content_hash=content_hash,
        )

        if is_duplicate:
            return doc, True

        # Deferred import: app.tasks.ingestion imports DocumentIngestionService
        # at module load time, so importing it back at module level here
        # would be circular. By call time both modules are already loaded.
        from app.tasks.ingestion import process_document_task

        process_document_task.delay(
            document_id_str=str(doc.id),
            tenant_id_str=str(tenant_id),
            user_id_str=str(user_id),
            file_bytes_hex=file_bytes.hex(),
            content_type=content_type,
        )
        return doc, False

    async def list_for_tenant(self, tenant_id: uuid.UUID) -> list[Document]:
        query = (
            select(Document)
            .where(Document.tenant_id == tenant_id)
            .order_by(Document.created_at.desc())
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_for_tenant(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> Document:
        query = select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
        result = await self.db.execute(query)
        doc = result.scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Document not found or does not belong to this tenant."
            )
        return doc

    async def get_with_chunks(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> Document:
        query = (
            select(Document)
            .options(selectinload(Document.chunks))
            .where(Document.id == document_id, Document.tenant_id == tenant_id)
        )
        result = await self.db.execute(query)
        doc = result.scalar_one_or_none()
        if not doc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Document not found or does not belong to this tenant."
            )
        return doc

    async def process_document(
        self,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
        file_bytes: bytes,
        content_type: str,
    ) -> tuple[Document, int]:
        """
        Runs the actual extract/chunk/embed/store pipeline for an already-created
        pending document. Returns (document, embedding_token_count) -- the
        latter for credit charging. Raises DocumentProcessingError for
        permanent/unretryable failures, or lets other exceptions (e.g.
        embedding API errors) propagate for the caller to decide on retrying.
        Either way, the document is left in FAILED state with an error_message
        before the exception propagates.
        """
        if self.embedding_service is None:
            raise RuntimeError("process_document requires an embedding service.")

        doc = await self.db.get(Document, document_id)
        if doc is None or doc.tenant_id != tenant_id:
            raise DocumentProcessingError(f"Document {document_id} not found for this tenant.")

        doc.status = DocumentStatus.PROCESSING
        await self.db.commit()

        try:
            try:
                pages = DocumentExtractor.extract_pages(file_bytes, content_type)
            except ValueError as e:
                raise DocumentProcessingError(str(e)) from e

            usable, skipped = [], []
            for page in pages:
                if page.is_usable(settings.PDF_MIN_PAGE_CHARS):
                    usable.append(page)
                elif page.number is not None:
                    skipped.append(page.number)
            if not usable:
                raise DocumentProcessingError(
                    "Little or no extractable text; scanned PDFs are not supported yet."
                    if content_type == ALLOWED_UPLOAD_TYPES["pdf"]
                    else "Document contains no extractable text."
                )

            source_chunks = self.split_pages(usable, content_type)
            text_chunks = [chunk.text for chunk in source_chunks]

            if not text_chunks:
                raise DocumentProcessingError("Failed to create text chunks from document.")

            embeddings = await self.embedding_service.generate_embeddings(text_chunks)

            chunk_objects = [
                DocumentChunk(
                    chunk_index=idx,
                    content=chunk.text,
                    page_number=chunk.page_number,
                    section=chunk.section,
                    embedding=vector,
                    document_id=doc.id,
                    tenant_id=tenant_id,
                )
                for idx, (chunk, vector) in enumerate(zip(source_chunks, embeddings, strict=True))
            ]
            self.db.add_all(chunk_objects)

            doc.skipped_pages = skipped
            doc.status = DocumentStatus.COMPLETED
            await self.db.commit()
            await self.db.refresh(doc)

            embedding_tokens = sum(count_text_tokens(chunk) for chunk in text_chunks)
            return doc, embedding_tokens

        except Exception as e:
            await self.db.rollback()
            doc.status = DocumentStatus.FAILED
            # Only our own validation messages are safe to show users; anything
            # else (provider/driver errors) may leak internals.
            doc.error_message = (
                str(e)
                if isinstance(e, DocumentProcessingError)
                else "Processing failed due to a temporary error. Please try again."
            )
            self.db.add(doc)
            await self.db.commit()
            raise


def get_document_service(
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentIngestionService:
    return DocumentIngestionService(db=db)
