import asyncio
import random
import uuid

from app.api.dependencies import get_embedding_service
from app.core.celery_app import celery_app
from app.db.session import create_scoped_sessionmaker
from app.db.tenant_context import tenant_info
from app.services.ingestion import (
    MAX_ATTEMPTS,
    DocumentIngestionService,
    DocumentProcessingError,
)


async def _async_process_document(
    document_id: uuid.UUID, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Async helper function executed inside the Celery worker process."""
    engine, sessionmaker = create_scoped_sessionmaker()
    try:
        async with sessionmaker(info=tenant_info(tenant_id)) as db:
            service = DocumentIngestionService(db, get_embedding_service())
            await service.process_document(document_id, tenant_id, user_id)
    finally:
        await engine.dispose()


@celery_app.task(bind=True, max_retries=MAX_ATTEMPTS - 1)
def process_document_task(self, document_id_str: str, tenant_id_str: str, user_id_str: str):
    """
    Extracts, chunks and embeds an uploaded document. Safe to run any number of
    times, also concurrently: see DocumentIngestionService.process_document.
    """
    try:
        asyncio.run(
            _async_process_document(
                document_id=uuid.UUID(document_id_str),
                tenant_id=uuid.UUID(tenant_id_str),
                user_id=uuid.UUID(user_id_str),
            )
        )
        return {"status": "SUCCESS", "document_id": document_id_str}

    except DocumentProcessingError:
        # Permanent: the same bytes will never succeed, so don't retry.
        raise

    except Exception as exc:
        # 10, 20, 40 s, plus jitter so that documents that failed together
        # don't all come back at the same moment.
        delay = 10 * 2**self.request.retries + random.uniform(0, 5)
        raise self.retry(exc=exc, countdown=delay) from exc
