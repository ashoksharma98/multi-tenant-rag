"""Weak retrieval is refused without calling, or paying for, the LLM."""

import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analytics import UsageLog
from app.services.rag import REFUSAL
from app.services.retrieval import Retrieval
from tests.conftest import Account, Ingest
from tests.fakes import FakeLLMService

OFF_TOPIC = "What is the capital of Australia?"


@pytest.mark.parametrize(
    ("similarity", "keyword", "weak"),
    [(0.34, False, True), (0.35, False, False), (0.1, True, False), (-1.0, False, True)],
)
def test_weak_means_low_similarity_and_no_keyword_match(
    similarity: float, keyword: bool, weak: bool
) -> None:
    assert Retrieval([], similarity, keyword).is_weak(0.35) is weak


async def test_off_topic_question_is_refused_without_the_llm(
    client: AsyncClient, db: AsyncSession, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    response = await client.post("/rag/chat", headers=tenant_a.headers, json={"query": OFF_TOPIC})
    body = response.json()
    assert (body["answer"], body["refused"]) == (REFUSAL, True)
    assert (body["sources"], body["citations"]) == ([], [])
    assert llm.calls == []

    log = (await db.execute(select(UsageLog).where(UsageLog.endpoint == "rag.chat"))).scalar_one()
    assert (log.prompt_tokens, log.completion_tokens, log.chunks_retrieved) == (0, 0, 0)
    assert log.credits_charged == 1  # the question was still embedded


async def test_streamed_refusal_uses_the_normal_events(
    client: AsyncClient, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    response = await client.post(
        "/rag/chat", headers=tenant_a.headers, json={"query": OFF_TOPIC, "stream": True}
    )
    frames = [f.split("\ndata: ") for f in response.text.strip().split("\n\n")]
    events = [(f[0].removeprefix("event: "), json.loads(f[1])) for f in frames]
    assert [name for name, _ in events] == ["sources", "token", "citations", "done"]
    assert events[0][1] == []
    assert events[1][1] == {"token": REFUSAL}
    assert events[3][1] == {"refused": True}
    assert llm.calls == []


async def test_workspace_without_documents_is_refused(
    client: AsyncClient, tenant_a: Account, llm: FakeLLMService
) -> None:
    body = (
        await client.post("/rag/chat", headers=tenant_a.headers, json={"query": "refunds?"})
    ).json()
    assert body["refused"] is True
    assert llm.calls == []


async def test_exact_keyword_match_is_answered_despite_low_similarity(
    client: AsyncClient,
    tenant_a: Account,
    ingest: Ingest,
    llm: FakeLLMService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.core.config.settings.RAG_MIN_SIMILARITY", 1.1)
    await ingest(tenant_a, "Use form EX-7 for exports.")
    for query, refused in (("form EX-7", False), ("export paperwork", True)):
        body = (
            await client.post("/rag/chat", headers=tenant_a.headers, json={"query": query})
        ).json()
        assert body["refused"] is refused
    assert len(llm.calls) == 1


async def test_chat_refuses_until_something_was_answered_then_allows_follow_ups(
    client: AsyncClient, tenant_a: Account, ingest: Ingest, llm: FakeLLMService
) -> None:
    await ingest(tenant_a, "Refunds are issued within thirty days.")
    session = await client.post("/chat/sessions", headers=tenant_a.headers, json={})
    session_id = uuid.UUID(session.json()["id"])

    async def send(message: str) -> bool:
        response = await client.post(
            f"/chat/sessions/{session_id}/messages",
            headers=tenant_a.headers,
            json={"message": message},
        )
        assert response.status_code == 200, response.text
        return response.json()["refused"]

    # Earlier refusals are not context: the second one is refused as well.
    assert [await send(OFF_TOPIC), await send(OFF_TOPIC)] == [True, True]
    assert llm.calls == []
    assert await send("refunds") is False
    assert await send("Could you say more about that?") is False
    assert len(llm.calls) == 2
