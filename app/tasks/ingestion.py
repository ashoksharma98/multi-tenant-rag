import asyncio
import uuid

from app.api.dependencies import get_embedding_service
from app.core.celery_app import celery_app
from app.db.session import create_scoped_sessionmaker
from app.db.tenant_context import tenant_info
from app.services.credits import CreditService
from app.services.ingestion import DocumentIngestionService, DocumentProcessingError


async def _async_process_document(
    document_id: uuid.UUID,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    file_bytes: bytes,
    content_type: str,
) -> None:
    """Async helper function executed inside the Celery worker process."""

    engine, sessionmaker = create_scoped_sessionmaker()

    try:
        async with sessionmaker(info=tenant_info(tenant_id)) as db:
            embedder = get_embedding_service()
            ingestion_service = DocumentIngestionService(db, embedder)

            doc, embedding_tokens = await ingestion_service.process_document(
                document_id=document_id,
                tenant_id=tenant_id,
                file_bytes=file_bytes,
                content_type=content_type,
            )

            # Real cost is only known once processing succeeds -- charged here,
            # not at upload time, same postpaid pattern as the sync AI endpoints.
            await CreditService(db).charge(
                tenant_id=tenant_id,
                user_id=user_id,
                endpoint="documents.upload",
                query_text=doc.title,
                prompt_tokens=0,
                completion_tokens=0,
                embedding_tokens=embedding_tokens,
                chunks_retrieved=0,
                latency_ms=0.0,
            )
    finally:
        await engine.dispose()


@celery_app.task(bind=True, max_retries=3, default_retry_delay=10)
def process_document_task(
    self,
    document_id_str: str,
    tenant_id_str: str,
    user_id_str: str,
    file_bytes_hex: str,
    content_type: str,
):
    """
    Celery background task for asynchronous document extraction, chunking,
    and vector embedding. The Document row already exists (created
    synchronously at upload time with status=PENDING); this fills it in.
    """
    try:
        asyncio.run(
            _async_process_document(
                document_id=uuid.UUID(document_id_str),
                tenant_id=uuid.UUID(tenant_id_str),
                user_id=uuid.UUID(user_id_str),
                file_bytes=bytes.fromhex(file_bytes_hex),
                content_type=content_type,
            )
        )
        return {"status": "SUCCESS", "document_id": document_id_str}

    except DocumentProcessingError:
        # Permanent failure (bad format, no extractable text, ...). The
        # document is already marked FAILED with an error_message; retrying
        # the exact same bytes would never succeed, so don't.
        raise

    except Exception as exc:
        # Transient failure candidate (e.g. the embedding API briefly down).
        # self.retry() re-raises the original exception once max_retries is
        # exhausted, so the document still ends up correctly marked FAILED.
        raise self.retry(exc=exc) from exc
