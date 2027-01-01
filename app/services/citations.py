"""Checks the [Chunk N] citations in an answer against what was retrieved."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from app.models.document import DocumentChunk

# [Chunk 2], [Chunk 1, Chunk 3], [chunk 1, 3], a copied context header like
# [Chunk 2 | Page 4], the 【】 brackets some models use, and the excerpt marker's
# code copied along: 【05662e005d5b6c30 Chunk 2】.
_MARKER = re.compile(
    r"[\[【]\s*(?:[0-9a-f]{16}\s+)?chunks?\s+(\d+(?:\s*(?:,|and|&)\s*(?:chunk\s+)?\d+)*)\s*(?:\|[^\]】]*)?[\]】]",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
_MAX_QUOTE = 240


@dataclass(frozen=True)
class Citation:
    number: int  # the N in [Chunk N]; its position in the retrieved chunks
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    page_number: int | None
    section: str | None
    quote: str


@dataclass(frozen=True)
class CitedAnswer:
    text: str  # with citations of chunks that were not retrieved removed
    citations: list[Citation]
    invalid_citations: list[int]


def resolve_citations(answer: str, chunks: Sequence[DocumentChunk]) -> CitedAnswer:
    citations: dict[int, Citation] = {}
    invalid: set[int] = set()
    claim_start = 0

    def check(marker: re.Match[str]) -> str:
        nonlocal claim_start
        claim = _last_sentence(answer[claim_start : marker.start()])
        claim_start = marker.end()
        numbers = [int(n) for n in re.findall(r"\d+", marker[1])]
        valid = [n for n in numbers if 1 <= n <= len(chunks)]
        invalid.update(set(numbers) - set(valid))
        for n in valid:
            if n not in citations:
                chunk = chunks[n - 1]
                citations[n] = Citation(
                    number=n,
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    page_number=chunk.page_number,
                    section=chunk.section,
                    quote=_best_quote(chunk.content, claim),
                )
        # Always in our own form: the answer also becomes history for the next question.
        return "".join(f"[Chunk {n}]" for n in valid)

    text = _MARKER.sub(check, answer)
    if invalid:
        # A removed marker leaves its space behind: "claim ." -> "claim."
        text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
        text = re.sub(r"(?<=\S)[ \t]{2,}", " ", text).strip()
    return CitedAnswer(text, [citations[n] for n in sorted(citations)], sorted(invalid))


def strip_citations(text: str) -> str:
    """For past answers: their numbers refer to another question's chunks."""
    return re.sub(r"[ \t]*" + _MARKER.pattern, "", text, flags=re.IGNORECASE)


def _last_sentence(text: str) -> str:
    sentences = [s for s in _SENTENCE_END.split(text) if re.search(r"\w", s)]
    return sentences[-1] if sentences else ""


def _best_quote(content: str, claim: str) -> str:
    """The chunk sentence sharing most words with the claim it supports."""
    words = set(re.findall(r"\w+", claim.lower()))
    sentences = [s.strip() for s in _SENTENCE_END.split(content) if s.strip()] or [content]
    best = max(sentences, key=lambda s: len(words & set(re.findall(r"\w+", s.lower()))))
    return best if len(best) <= _MAX_QUOTE else best[: _MAX_QUOTE - 1].rstrip() + "…"
