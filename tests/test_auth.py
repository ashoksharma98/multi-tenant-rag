import asyncio

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.credit import CreditTransaction, CreditTransactionReason
from app.models.tenant import Tenant
from tests.conftest import PASSWORD, Account


async def test_signup_grants_trial_credits_with_ledger_entry(
    db: AsyncSession, tenant_a: Account
) -> None:
    tenant = await db.get(Tenant, tenant_a.tenant_id)
    assert tenant is not None
    entry = (
        await db.execute(
            select(CreditTransaction).where(CreditTransaction.tenant_id == tenant_a.tenant_id)
        )
    ).scalar_one()
    assert entry.reason == CreditTransactionReason.INITIAL_GRANT
    assert entry.amount == entry.balance_after == tenant.credit_balance > 0


async def test_duplicate_email_is_rejected(client: AsyncClient, tenant_a: Account) -> None:
    response = await client.post(
        "/auth/signup",
        json={
            "tenant_name": "Other",
            "full_name": "Other",
            "email": tenant_a.email.upper(),
            "password": PASSWORD,
        },
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    ("email", "password"),
    [("alice@example.com", "wrong-password"), ("nobody@example.com", PASSWORD)],
)
async def test_bad_login_does_not_reveal_which_part_was_wrong(
    client: AsyncClient, tenant_a: Account, email: str, password: str
) -> None:
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password."


async def test_refresh_rotates_and_old_token_stops_working(
    client: AsyncClient, tenant_a: Account
) -> None:
    first = await client.post("/auth/refresh", json={"refresh_token": tenant_a.refresh_token})
    assert first.status_code == 200
    rotated = first.json()["refresh_token"]
    assert rotated != tenant_a.refresh_token

    reused = await client.post("/auth/refresh", json={"refresh_token": tenant_a.refresh_token})
    assert reused.status_code == 401


async def test_rotated_token_can_be_refreshed_again(client: AsyncClient, tenant_a: Account) -> None:
    token = tenant_a.refresh_token
    for _ in range(3):
        response = await client.post("/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 200
        token = response.json()["refresh_token"]


async def _refresh(client: AsyncClient, token: str) -> tuple[int, str]:
    response = await client.post("/auth/refresh", json={"refresh_token": token})
    return response.status_code, response.json().get("refresh_token", "")


async def test_reusing_a_rotated_token_ends_that_session_only(
    client: AsyncClient, tenant_a: Account
) -> None:
    login = {"email": tenant_a.email, "password": PASSWORD}
    other_device = (await client.post("/auth/login", json=login)).json()["refresh_token"]
    stolen = tenant_a.refresh_token
    _, second = await _refresh(client, stolen)
    _, current = await _refresh(client, second)

    # An old copy turns up: the token in use stops working too.
    assert (await _refresh(client, stolen))[0] == 401
    assert (await _refresh(client, current))[0] == 401
    # Another login is another family.
    assert (await _refresh(client, other_device))[0] == 200


async def test_simultaneous_refreshes_never_leave_a_usable_token_behind(
    client: AsyncClient, tenant_a: Account
) -> None:
    results = await asyncio.gather(*(_refresh(client, tenant_a.refresh_token) for _ in range(4)))
    assert sorted(status for status, _ in results) == [200, 401, 401, 401]
    # The other three were reuse, so the one token that was issued is dead as well.
    [issued] = [token for status, token in results if status == 200]
    assert (await _refresh(client, issued))[0] == 401


async def test_logout_with_an_outdated_token_still_ends_the_session(
    client: AsyncClient, tenant_a: Account
) -> None:
    _, current = await _refresh(client, tenant_a.refresh_token)
    await client.post("/auth/logout", json={"refresh_token": tenant_a.refresh_token})
    assert (await _refresh(client, current))[0] == 401


async def test_logout_revokes_refresh_token(client: AsyncClient, tenant_a: Account) -> None:
    body = {"refresh_token": tenant_a.refresh_token}
    assert (await client.post("/auth/logout", json=body)).status_code == 204
    assert (await client.post("/auth/refresh", json=body)).status_code == 401
    # Idempotent: logging out twice isn't an error.
    assert (await client.post("/auth/logout", json=body)).status_code == 204


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-jwt"}])
async def test_protected_route_requires_valid_token(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    assert (await client.get("/auth/me", headers=headers)).status_code == 401


async def test_invited_member_joins_inviting_tenant_without_admin_rights(
    client: AsyncClient, tenant_a: Account
) -> None:
    invite = await client.post(
        "/tenants/invites", headers=tenant_a.headers, json={"email": "carol@example.com"}
    )
    assert invite.status_code == 201
    accept_body = {
        "invite_token": invite.json()["invite_token"],
        "full_name": "Carol",
        "password": PASSWORD,
    }
    accepted = await client.post("/auth/invites/accept", json=accept_body)
    assert accepted.status_code == 201
    assert accepted.json()["user"]["tenant_id"] == str(tenant_a.tenant_id)
    assert accepted.json()["user"]["role"] == "member"

    member = {"Authorization": f"Bearer {accepted.json()['access_token']}"}
    assert (await client.get("/tenants/invites", headers=member)).status_code == 403
    # Single use.
    assert (await client.post("/auth/invites/accept", json=accept_body)).status_code == 400
