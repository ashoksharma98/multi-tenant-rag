import copy
import dataclasses

import httpx2
import pytest
from openai import AsyncAzureOpenAI

from app.services.embedding import AzureEmbeddingService
from evals import dataset as ds
from evals.dataset import Question, StaleEmbeddingsError, load_dataset, load_embeddings
from evals.metrics import recall_at_k, reciprocal_rank, regressions

QUESTION = Question("q", "?", (("a.md", "alpha"), ("b.md", "beta")))
HITS = [("c.md", "alpha"), ("a.md", "x alpha\ny"), ("a.md", "beta"), ("b.md", "the beta")]


def test_metrics_need_the_right_quote_in_the_right_document() -> None:
    assert [recall_at_k(QUESTION, HITS, k) for k in (1, 2, 3, 4)] == [0, 0.5, 0.5, 1]
    assert reciprocal_rank(QUESTION, HITS) == 1 / 2
    assert reciprocal_rank(QUESTION, []) == 0


def test_regression_gate_ignores_noise_but_catches_drops() -> None:
    baseline = {"fused": {"recall@5": 0.90, "mrr": 0.80}}
    assert regressions(baseline, {"fused": {"recall@5": 0.89, "mrr": 0.95}}, 0.02) == []
    failed = regressions(baseline, {"fused": {"recall@5": 0.87, "mrr": 0.80}}, 0.02)
    assert len(failed) == 1 and "recall@5" in failed[0]


def test_committed_embeddings_match_corpus_and_chunker() -> None:
    dataset = load_dataset()
    load_embeddings(dataset)
    dimensions = ds.load_manifest()["dimensions"]
    assert dimensions == 1536


@pytest.mark.parametrize("change", ["chunk", "question", "config"])
def test_stale_embeddings_are_refused(change: str) -> None:
    dataset = copy.deepcopy(load_dataset())
    if change == "chunk":
        next(iter(dataset.chunks.values()))[0] += " edited"
    elif change == "question":
        dataset.questions[0] = dataclasses.replace(dataset.questions[0], text="edited?")
    else:
        dataset.chunking["chunk_size"] += 1
    with pytest.raises(StaleEmbeddingsError, match="make eval-embed"):
        load_embeddings(dataset)


async def test_embedding_service_calls_the_api_correctly() -> None:
    """The eval uses frozen vectors, so the live request and response are covered here."""
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        data = [{"object": "embedding", "index": i, "embedding": [float(i)]} for i in range(2)]
        usage = {"prompt_tokens": 2, "total_tokens": 2}
        body = {"object": "list", "model": "m", "data": data, "usage": usage}
        return httpx2.Response(200, json=body)

    service = AzureEmbeddingService()
    service.client = AsyncAzureOpenAI(
        api_key="k",
        azure_endpoint="https://example.test",
        api_version="2024-02-15-preview",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
    )
    vectors = await service.generate_embeddings(["one\ntwo", "three"])

    assert [round(v[0]) for v in vectors] == [0, 1]
    assert f"/deployments/{service.deployment_name}/embeddings" in requests[0].url.path
    assert b'"one two"' in requests[0].content
    assert await service.generate_embeddings([]) == []
    assert len(requests) == 1
