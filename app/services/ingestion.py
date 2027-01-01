import asyncio
import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_tenant_db
from app.core import storage
from app.core.config import settings
from app.core.tokens import count_text_tokens
from app.core.tracing import tracer
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.services.chunking import RecursiveCharacterChunker
from app.services.credits import CreditService
from app.services.embedding import BaseEmbeddingService
from app.services.extractor import DocumentExtractor, ExtractedPage

logger = logging.getLogger(__name__)

# Then the document is marked failed. Uploading the file again starts over.
MAX_ATTEMPTS = 4

# A document unfinished for this long has lost its task (for example the broker
# was wiped): uploading the file again requeues it. Attempts take 5 minutes at most.
_STALLED_AFTER = timedelta(minutes=15)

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


def _needs_reprocessing(doc: Document) -> bool:
    if doc.status == DocumentStatus.COMPLETED:
        return False
    return (
        doc.status == DocumentStatus.FAILED or doc.updated_at < datetime.now(UTC) - _STALLED_AFTER
    )


def _embedding_tokens(chunks: list[SourceChunk]) -> int:
    return sum(count_text_tokens(chunk.text) for chunk in chunks)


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
        self.chunker = RecursiveCharacterChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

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
        """A previous ingestion attempt at this exact content failed, or its
        task was lost.
        Re-use the same row rather than insert a second one with the same
        hash -- the unique constraint wouldn't allow that anyway, and keeping
        one row per content means this is a genuine retry, not a new upload."""
        doc.title = filename
        doc.file_type = content_type
        doc.file_size_bytes = file_size_bytes
        doc.status = DocumentStatus.PENDING
        doc.error_message = None
        doc.skipped_pages = []
        doc.attempts = 0
        # Rows from before files were stored hold a path that never existed.
        doc.file_path = storage.storage_key(doc.tenant_id, doc.id)
        doc.updated_at = datetime.now(UTC)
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
          FAILED or stalled document at this hash that's now been reset to
          PENDING for a fresh attempt -- the caller should enqueue processing as usual.
        """
        existing = await self._find_by_hash(tenant_id, content_hash)
        if existing is not None:
            if _needs_reprocessing(existing):
                doc = await self._reset_for_reprocessing(
                    existing, filename, content_type, file_size_bytes
                )
                return doc, False
            return existing, True

        document_id = uuid.uuid4()
        doc = Document(
            id=document_id,
            title=filename,
            file_path=storage.storage_key(tenant_id, document_id),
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
            if _needs_reprocessing(existing):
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

        document_id = doc.id  # a rollback below would expire `doc`
        try:
            await asyncio.to_thread(storage.save, doc.file_path, file_bytes)
            self._enqueue(doc, user_id)
        except Exception as e:
            logger.exception("Could not queue document %s", document_id)
            await self._record_failure(
                document_id, tenant_id, "The upload could not be queued. Please try again."
            )
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The upload could not be queued. Please try again.",
            ) from e
        return doc, False

    @staticmethod
    def _enqueue(doc: Document, user_id: uuid.UUID) -> None:
        # Deferred import: app.tasks.ingestion imports DocumentIngestionService
        # at module load time, so importing it back at module level here
        # would be circular. By call time both modules are already loaded.
        from app.tasks.ingestion import process_document_task

        process_document_task.delay(
            document_id_str=str(doc.id),
            tenant_id_str=str(doc.tenant_id),
            user_id_str=str(user_id),
        )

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

    async def delete_document(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """
        Removes the document, its chunks with their vectors, and the stored file.
        A task still working on it finds the row gone and saves nothing.
        """
        result = await self.db.execute(
            delete(Document)  # the foreign key cascades to the chunks
            .where(Document.id == document_id, Document.tenant_id == tenant_id)
            .returning(Document.id)
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Document not found or does not belong to this tenant."
            )
        await self.db.commit()
        # After the commit, so a document never exists without its file.
        key = storage.storage_key(tenant_id, document_id)
        try:
            await asyncio.to_thread(storage.delete, key)
        except OSError:
            logger.exception("Document %s was deleted, but its file %s was not", document_id, key)

    async def process_document(
        self, document_id: uuid.UUID, tenant_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        """
        Extracts, chunks and embeds a stored upload. Safe to repeat, and to run
        twice at once: chunks, status and charge are saved in one transaction,
        under a lock on the document, and only if it isn't completed yet. A
        worker that dies at any point leaves either all of that or none of it.

        Raises DocumentProcessingError for permanent failures. Anything else is
        worth retrying, until MAX_ATTEMPTS marks the document as failed.
        """
        if self.embedding_service is None:
            raise RuntimeError("process_document requires an embedding service.")

        doc = await self._lock(document_id, tenant_id)
        if doc is None or doc.status not in (DocumentStatus.PENDING, DocumentStatus.PROCESSING):
            await self.db.rollback()
            return  # deleted, or already settled by another delivery of this task
        if doc.attempts >= MAX_ATTEMPTS:
            # Only a task that keeps killing its worker gets here: an ordinary
            # error on the last attempt has already marked the document failed.
            await self.db.rollback()
            reason = "Processing stopped unexpectedly several times."
            await self._record_failure(document_id, tenant_id, reason)
            raise DocumentProcessingError(reason)
        doc.status = DocumentStatus.PROCESSING
        doc.attempts += 1
        attempt, key, content_type = doc.attempts, doc.file_path, doc.file_type
        await self.db.commit()

        try:
            with tracer.start_as_current_span("extract and chunk"):
                file_bytes = await asyncio.to_thread(storage.read, key)
                chunks, skipped = self._extract(file_bytes, content_type)
            await self._check_credits(tenant_id, chunks)
            with tracer.start_as_current_span("embed chunks", attributes={"chunks": len(chunks)}):
                embeddings = await self.embedding_service.generate_embeddings(
                    [c.text for c in chunks]
                )
            with tracer.start_as_current_span("save"):
                await self._save(document_id, tenant_id, user_id, chunks, embeddings, skipped)
        except DocumentProcessingError as e:
            await self._record_failure(document_id, tenant_id, str(e))
            raise
        except Exception:
            # The cause (provider, driver) may reveal internals, so it is logged
            # by Celery but not shown to users.
            if attempt >= MAX_ATTEMPTS:
                await self._record_failure(
                    document_id,
                    tenant_id,
                    "Processing failed due to a temporary error. Please try again.",
                )
            else:
                await self._record_retry(document_id, tenant_id)
            raise

    async def _check_credits(self, tenant_id: uuid.UUID, chunks: list[SourceChunk]) -> None:
        # The upload was accepted on a positive balance alone; only now is the
        # price known. Checked before we pay the provider.
        affordable = await CreditService(self.db).can_afford(
            tenant_id, embedding_tokens=_embedding_tokens(chunks)
        )
        await self.db.rollback()  # no open transaction while waiting for embeddings
        if not affordable:
            raise DocumentProcessingError("Not enough credits to process this document.")

    def _extract(self, file_bytes: bytes, content_type: str) -> tuple[list[SourceChunk], list[int]]:
        """The chunks to index, and the numbers of the pages that were skipped."""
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
        chunks = self.split_pages(usable, content_type)
        if not chunks:
            raise DocumentProcessingError("Failed to create text chunks from document.")
        return chunks, skipped

    async def _save(
        self,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        chunks: list[SourceChunk],
        embeddings: list[list[float]],
        skipped: list[int],
    ) -> None:
        doc = await self._lock(document_id, tenant_id)
        if doc is None or doc.status == DocumentStatus.COMPLETED:
            await self.db.rollback()
            return  # deleted meanwhile, or another delivery finished first

        # Normally there is nothing to delete.
        await self.db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        self.db.add_all(
            DocumentChunk(
                chunk_index=idx,
                content=chunk.text,
                page_number=chunk.page_number,
                section=chunk.section,
                embedding=vector,
                document_id=document_id,
                tenant_id=tenant_id,
            )
            for idx, (chunk, vector) in enumerate(zip(chunks, embeddings, strict=True))
        )
        doc.skipped_pages = skipped
        doc.status = DocumentStatus.COMPLETED
        doc.error_message = None
        await CreditService(self.db).stage_charge(
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint="documents.upload",
            query_text=doc.title,
            prompt_tokens=0,
            completion_tokens=0,
            embedding_tokens=_embedding_tokens(chunks),
            chunks_retrieved=0,
            latency_ms=0.0,
            idempotency_key=f"document:{document_id}:ingest",
        )
        await self.db.commit()

    async def _lock(self, document_id: uuid.UUID, tenant_id: uuid.UUID) -> Document | None:
        """Locks the row until the transaction ends, and reads its current state."""
        stmt = (
            select(Document)
            .where(Document.id == document_id, Document.tenant_id == tenant_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def _record_failure(
        self, document_id: uuid.UUID, tenant_id: uuid.UUID, reason: str
    ) -> None:
        """
        The end of the line: failed documents, with their reason and stored
        file, take the place of a dead-letter queue.
        """
        await self._settle(document_id, tenant_id, DocumentStatus.FAILED, reason)
        logger.error("Document %s failed permanently: %s", document_id, reason)

    async def _record_retry(self, document_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
        await self._settle(document_id, tenant_id, DocumentStatus.PENDING, None)

    async def _settle(
        self,
        document_id: uuid.UUID,
        tenant_id: uuid.UUID,
        status: DocumentStatus,
        reason: str | None,
    ) -> None:
        await self.db.rollback()
        doc = await self._lock(document_id, tenant_id)
        # Never undo the result of another delivery that got there first.
        if doc is not None and doc.status != DocumentStatus.COMPLETED:
            doc.status = status
            doc.error_message = reason
        await self.db.commit()


def get_document_service(
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
) -> DocumentIngestionService:
    return DocumentIngestionService(db=db)
