"""
Regenerates the frozen embeddings with the app's real embedding service:

    make eval-embed        (python -m evals.embed)

Needs the Azure settings from .env. Sends only evals/corpus and the eval
questions. Never touches a database.
"""

import argparse
import asyncio
import json
from datetime import UTC, datetime
from math import ceil
from typing import Any

import numpy as np

from app.core.config import settings
from app.core.tokens import count_text_tokens
from app.models.document import DocumentChunk
from app.services.embedding import AzureEmbeddingService
from evals.dataset import EMBEDDINGS, MANIFEST, load_dataset

BATCH_SIZE = 64
MAX_TEXTS = 3000


def stored_dimensions() -> int:
    """The width of the column the app stores vectors in."""
    column_type: Any = DocumentChunk.__table__.c.embedding.type
    return int(column_type.dim)


async def main(dry_run: bool) -> None:
    dataset = load_dataset()
    chunks, questions = dataset.chunk_texts, [q.text for q in dataset.questions]
    texts = [*chunks, *questions]
    calls = ceil(len(texts) / BATCH_SIZE) + 1  # one more to read the model name
    print(
        f"{len(chunks)} chunks + {len(questions)} questions = {calls} API calls, "
        f"about {sum(map(count_text_tokens, texts))} tokens"
    )
    if len(texts) > MAX_TEXTS:
        raise SystemExit(f"Refusing to embed more than {MAX_TEXTS} texts. Check the corpus.")
    if dry_run:
        return

    service = AzureEmbeddingService()
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        vectors += await service.generate_embeddings(texts[start : start + BATCH_SIZE])
    probe = await service.client.embeddings.create(input=["model"], model=service.deployment_name)

    matrix = np.array(vectors, dtype=np.float32)
    column_dimensions = stored_dimensions()
    if matrix.shape != (len(texts), column_dimensions):
        raise SystemExit(f"Got {matrix.shape}, but the app stores {column_dimensions} dimensions.")

    EMBEDDINGS.parent.mkdir(exist_ok=True)
    np.savez_compressed(EMBEDDINGS, chunks=matrix[: len(chunks)], questions=matrix[len(chunks) :])
    manifest = {
        "model": probe.model,
        "deployment": settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
        "dimensions": column_dimensions,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fingerprint": dataset.fingerprint(),
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {EMBEDDINGS} ({EMBEDDINGS.stat().st_size // 1024} KB) and {MANIFEST}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="only print the cost estimate")
    asyncio.run(main(parser.parse_args().dry_run))
