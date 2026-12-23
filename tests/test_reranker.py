"""The cross-encoder itself is measured by evals/rerank.py; these cover how it is wired in."""

import hashlib
import io
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import reranker as reranker_module
from app.services import retrieval
from app.services.reranker import CrossEncoderReranker, download, get_reranker
from app.services.retrieval import HybridSearchService
from tests.conftest import Account, Ingest, tenant_session
from tests.fakes import FakeEmbeddingService


class PrefersLongTexts:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.batches: list[list[str]] = []

    async def scores(self, query: str, texts: list[str]) -> list[float]:
        self.batches.append(texts)
        if self.error:
            raise self.error
        return [float(len(text)) for text in texts]


async def _search(account: Account, embedder: FakeEmbeddingService, top_k: int) -> list[str]:
    async with tenant_session(account.tenant_id) as session:
        found = await HybridSearchService(session, embedder).search(
            "refund", account.tenant_id, top_k
        )
    return [chunk.content for chunk, _ in found]


async def test_reranker_sees_more_candidates_and_decides_the_order(
    tenant_a: Account,
    ingest: Ingest,
    embedder: FakeEmbeddingService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    texts = ["refund", "refund a", "refund a b", "refund a b c", "unrelated but the longest text"]
    for i, text in enumerate(texts):
        await ingest(tenant_a, text, name=f"{i}.txt")
    assert (await _search(tenant_a, embedder, 1)) == ["refund"]

    fake = PrefersLongTexts()
    monkeypatch.setattr(retrieval, "get_reranker", lambda: fake)
    assert await _search(tenant_a, embedder, 2) == [texts[4], texts[3]]
    assert sorted(fake.batches[0]) == sorted(texts)

    monkeypatch.setattr(settings, "RERANK_CANDIDATES", 3)
    assert await _search(tenant_a, embedder, 1) == [texts[2]]


async def test_a_failing_reranker_falls_back_to_the_fused_order(
    tenant_a: Account,
    ingest: Ingest,
    embedder: FakeEmbeddingService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for i, text in enumerate(("refund", "refund a b")):
        await ingest(tenant_a, text, name=f"{i}.txt")
    monkeypatch.setattr(
        retrieval, "get_reranker", lambda: PrefersLongTexts(RuntimeError("model broke"))
    )
    assert await _search(tenant_a, embedder, 1) == ["refund"]


def test_disabled_by_default_and_a_missing_model_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert get_reranker() is None
    monkeypatch.setattr(settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(settings, "RERANK_MODEL_DIR", str(tmp_path))
    # Without the optional packages (as in CI) the message is about those.
    with pytest.raises(RuntimeError, match="python -m app.services.reranker|--extra rerank"):
        get_reranker()


def test_download_rejects_files_with_the_wrong_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        reranker_module.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"tampered")
    )
    with pytest.raises(RuntimeError, match="checksum"):
        download(tmp_path)
    assert list(tmp_path.iterdir()) == []

    expected = hashlib.sha256(b"tampered").hexdigest()
    monkeypatch.setattr(reranker_module, "_FILES", {"model.onnx": ("x", expected)})
    download(tmp_path)
    assert (tmp_path / "model.onnx").read_bytes() == b"tampered"


@pytest.mark.skipif(
    not Path("models/reranker/model.onnx").is_file(), reason="reranking model not downloaded"
)
async def test_real_model_ranks_the_answer_first() -> None:
    pytest.importorskip("onnxruntime")
    model = CrossEncoderReranker(Path("models/reranker"))
    scores = await model.scores(
        "How long do refunds take?",
        ["The office closes at six.", "Refunds are paid within thirty days."],
    )
    assert scores[1] > scores[0]
