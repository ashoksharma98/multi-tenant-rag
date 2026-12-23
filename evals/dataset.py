"""The labelled corpus, and embeddings frozen to disk so evals need no API key."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.services.embedding import BaseEmbeddingService
from app.services.extractor import DocumentExtractor
from app.services.ingestion import DocumentIngestionService

ROOT = Path(__file__).parent
EMBEDDINGS = ROOT / "embeddings" / "vectors.npz"
MANIFEST = ROOT / "embeddings" / "manifest.json"


class StaleEmbeddingsError(Exception):
    pass


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    # (document name, quote that answers the question). Quotes rather than
    # chunk ids, so the labels survive a change of chunker.
    evidence: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Dataset:
    chunks: dict[str, list[str]]  # document name -> chunk texts, in order
    questions: list[Question]
    chunking: dict[str, Any]

    @property
    def chunk_texts(self) -> list[str]:
        return [text for texts in self.chunks.values() for text in texts]

    def fingerprint(self) -> dict[str, Any]:
        """
        Everything the embeddings depend on. Hashing the chunks the app's own
        chunker produces covers the corpus, the chunking config AND its code.
        """
        return {
            "chunking": self.chunking,
            "chunk_count": len(self.chunk_texts),
            "question_count": len(self.questions),
            "chunks_sha256": _sha256(list(self.chunks.items())),
            "questions_sha256": _sha256([q.text for q in self.questions]),
        }


def _sha256(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def load_dataset() -> Dataset:
    # The app's own extractor and default chunker settings, not a copy of them.
    service = DocumentIngestionService(db=None)  # type: ignore[arg-type]
    chunker = service.chunker
    chunks = {}
    for path in sorted((ROOT / "corpus").glob("*.md")):
        # read_text() normalizes line endings, so hashes match on every OS.
        content = path.read_text(encoding="utf-8").encode()
        pages = DocumentExtractor.extract_pages(content, "text/markdown")
        chunks[path.name] = [c.text for c in service.split_pages(pages, "text/markdown")]

    raw = json.loads((ROOT / "questions.json").read_text(encoding="utf-8"))
    questions = [
        Question(q["id"], q["question"], tuple((doc, quote) for doc, quote in q["evidence"]))
        for q in raw
    ]
    for question in questions:
        for doc, quote in question.evidence:
            if not any(contains(text, quote) for text in chunks.get(doc, [])):
                raise ValueError(f"{question.id}: no single chunk of {doc} contains {quote!r}")
    return Dataset(
        chunks,
        questions,
        {
            "chunker": type(chunker).__name__,
            "chunk_size": chunker.chunk_size,
            "chunk_overlap": chunker.chunk_overlap,
        },
    )


def contains(text: str, quote: str) -> bool:
    return " ".join(quote.split()) in " ".join(text.split())


class FrozenEmbeddings(BaseEmbeddingService):
    """Serves committed vectors by exact text; never calls an API."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    async def generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        return [self._vectors[text] for text in texts]

    async def generate_single_embedding(self, text: str) -> list[float]:
        return self._vectors[text]


def load_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return manifest


def load_embeddings(dataset: Dataset) -> FrozenEmbeddings:
    """Refuses embeddings that no longer match the corpus, chunker or questions."""
    recorded = load_manifest()["fingerprint"]
    current = dataset.fingerprint()
    changed = [key for key in current if recorded.get(key) != current[key]]
    if changed:
        raise StaleEmbeddingsError(
            f"evals/embeddings is stale ({', '.join(changed)} changed). "
            "Regenerate with `make eval-embed`, then update the baseline."
        )
    with np.load(EMBEDDINGS) as saved:
        texts = [*dataset.chunk_texts, *(q.text for q in dataset.questions)]
        vectors = [*saved["chunks"].tolist(), *saved["questions"].tolist()]
    return FrozenEmbeddings(dict(zip(texts, vectors, strict=True)))
