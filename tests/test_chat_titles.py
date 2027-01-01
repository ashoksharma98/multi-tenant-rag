"""Chats are named after their first question."""

import pytest
from httpx import AsyncClient

from app.services.chat import title_from_question
from tests.conftest import Account


@pytest.mark.parametrize(
    ("question", "title"),
    [
        ("When are refunds issued?", "When are refunds issued?"),
        ("  two\n lines ", "two lines"),
        ("word " * 30, "word " * 10 + "word…"),
        ("x" * 200, "x" * 59 + "…"),
        ("  ", "New Conversation"),
    ],
)
def test_title_from_question(question: str, title: str) -> None:
    assert title_from_question(question) == title


@pytest.mark.parametrize(
    ("body", "title"), [({}, "First question?"), ({"title": "My chat"}, "My chat")]
)
async def test_first_question_names_an_untitled_chat(
    client: AsyncClient, tenant_a: Account, body: dict[str, str], title: str
) -> None:
    session = await client.post("/chat/sessions", headers=tenant_a.headers, json=body)
    other = await client.post("/chat/sessions", headers=tenant_a.headers, json={})
    path = f"/chat/sessions/{session.json()['id']}/messages"
    for question in ("First question?", "Second question?"):
        sent = await client.post(path, headers=tenant_a.headers, json={"message": question})
        assert sent.status_code == 200

    sessions = (await client.get("/chat/sessions", headers=tenant_a.headers)).json()
    assert {s["id"]: s["title"] for s in sessions} == {
        session.json()["id"]: title,
        other.json()["id"]: "New Conversation",
    }
