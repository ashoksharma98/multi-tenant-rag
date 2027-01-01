"""Tenant isolation as seen through the public API."""

import uuid

from httpx import AsyncClient

from tests.conftest import Account, Ingest


async def test_documents_are_invisible_to_other_tenants(
    client: AsyncClient, tenant_a: Account, tenant_b: Account, ingest: Ingest
) -> None:
    doc_id = await ingest(tenant_a, "The launch code for project falcon is 7421.")

    assert (await client.get("/documents", headers=tenant_b.headers)).json() == []
    for path in (f"/documents/{doc_id}", f"/documents/{doc_id}/status"):
        assert (await client.get(path, headers=tenant_b.headers)).status_code == 404
        assert (await client.get(path, headers=tenant_a.headers)).status_code == 200


async def test_search_never_returns_another_tenants_chunks(
    client: AsyncClient, tenant_a: Account, tenant_b: Account, ingest: Ingest
) -> None:
    text = "The launch code for project falcon is {}."
    await ingest(tenant_a, text.format("7421"))
    doc_b = await ingest(tenant_b, text.format("9999"))

    response = await client.post(
        "/search", headers=tenant_b.headers, json={"query": "falcon launch code", "top_k": 20}
    )
    assert response.status_code == 200
    assert {r["document_id"] for r in response.json()["results"]} == {doc_b}


async def test_chat_sessions_are_invisible_to_other_tenants(
    client: AsyncClient, tenant_a: Account, tenant_b: Account
) -> None:
    created = await client.post("/chat/sessions", headers=tenant_a.headers, json={"title": "x"})
    path = f"/chat/sessions/{created.json()['id']}"

    assert (await client.get("/chat/sessions", headers=tenant_b.headers)).json() == []
    assert (await client.get(path, headers=tenant_b.headers)).status_code == 404
    assert (await client.delete(path, headers=tenant_b.headers)).status_code == 404
    message = await client.post(
        f"{path}/messages", headers=tenant_b.headers, json={"message": "hello"}
    )
    assert message.status_code == 404
    assert (await client.get(path, headers=tenant_a.headers)).status_code == 200


async def test_same_content_is_deduplicated_per_tenant_only(
    client: AsyncClient, tenant_a: Account, tenant_b: Account, ingest: Ingest
) -> None:
    doc_a = await ingest(tenant_a, "identical content")
    doc_b = await ingest(tenant_b, "identical content")
    assert uuid.UUID(doc_a) != uuid.UUID(doc_b)
