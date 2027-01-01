import math
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_tenant_id, get_tenant_db
from app.core.config import settings
from app.core.logging import current_context
from app.core.redis_client import get_redis
from app.core.reservations import running_request
from app.models.analytics import UsageLog
from app.models.credit import CreditTransaction, CreditTransactionReason, Plan
from app.models.tenant import Tenant

_INSUFFICIENT_CREDITS_DETAIL = "Insufficient credits. Please upgrade your plan to continue."
_TRIAL_ENDED_DETAIL = "Your trial period has ended. Please upgrade your plan to continue."


@dataclass(frozen=True)
class _DefaultPlanSnapshot:
    """
    A plain-value copy of the default Plan row, safe to hold across requests
    (a live ORM instance isn't -- it's tied to the session that loaded it).
    Matches the handful of attributes signup actually reads off a Plan.
    """

    id: uuid.UUID
    credit_grant_amount: int
    trial_period_days: int | None
    refill_interval_days: int | None


def estimate_cost_usd(tokens: dict[str | None, tuple[int, int]]) -> Decimal | None:
    """`tokens` is {model: (input, output)}. None if any model used has no price."""
    total = 0.0
    for model, (tokens_in, tokens_out) in tokens.items():
        if not tokens_in and not tokens_out:
            continue
        price = settings.MODEL_PRICES_USD_PER_1M.get(model or "")
        if price is None:
            return None
        total += (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000
    return Decimal(f"{total:.6f}")


_default_plan_cache: tuple[_DefaultPlanSnapshot, float] | None = None
_DEFAULT_PLAN_CACHE_TTL_SECONDS = 60.0


class CreditService:
    """
    Owns the credit ledger: initial grants, lazy recurring refills, admission
    checks, and usage-based debiting. Tenant.credit_balance is a cached value
    kept in sync with the CreditTransaction ledger -- the ledger is the source
    of truth, the column exists purely so a balance check doesn't have to
    aggregate the whole transaction history on every request.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    def compute_cost(
        self, prompt_tokens: int, completion_tokens: int, embedding_tokens: int
    ) -> int:
        raw_cost = (
            prompt_tokens / 1000 * settings.CREDIT_COST_PER_1K_PROMPT_TOKENS
            + completion_tokens / 1000 * settings.CREDIT_COST_PER_1K_COMPLETION_TOKENS
            + embedding_tokens / 1000 * settings.CREDIT_COST_PER_1K_EMBEDDING_TOKENS
        )
        return max(settings.CREDIT_MIN_CHARGE_PER_REQUEST, math.ceil(raw_cost))

    async def get_default_plan(self) -> Plan | _DefaultPlanSnapshot:
        """
        Looked up on every signup, but the default plan changes essentially
        never -- a short in-process TTL cache turns that into a free hit on
        all but the first signup per minute, instead of paying a full round
        trip to a remote DB every single time.
        """
        global _default_plan_cache
        now = time.monotonic()
        if _default_plan_cache is not None:
            snapshot, cached_at = _default_plan_cache
            if now - cached_at < _DEFAULT_PLAN_CACHE_TTL_SECONDS:
                return snapshot

        result = await self.db.execute(select(Plan).where(Plan.is_default == True))  # noqa: E712
        plan = result.scalar_one_or_none()
        if plan is None:
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "No default plan is configured."
            )

        snapshot = _DefaultPlanSnapshot(
            id=plan.id,
            credit_grant_amount=plan.credit_grant_amount,
            trial_period_days=plan.trial_period_days,
            refill_interval_days=plan.refill_interval_days,
        )
        _default_plan_cache = (snapshot, now)
        return snapshot

    def assign_plan(self, tenant: Tenant, plan: Plan | _DefaultPlanSnapshot) -> None:
        """
        Sets plan-derived fields on a tenant (pure attribute assignment, no
        ledger entry). Caller MUST flush the tenant row before calling
        `record_initial_grant` -- Tenant and CreditTransaction have no ORM
        `relationship()` linking them, so SQLAlchemy's flush can't infer that
        the ledger insert depends on the tenant row existing first, and may
        order them wrong in the same flush otherwise.
        """
        now = datetime.now(UTC)
        tenant.plan_id = plan.id
        tenant.credit_balance = plan.credit_grant_amount
        tenant.trial_ends_at = (
            now + timedelta(days=plan.trial_period_days) if plan.trial_period_days else None
        )
        tenant.next_refill_at = (
            now + timedelta(days=plan.refill_interval_days) if plan.refill_interval_days else None
        )

    def record_initial_grant(self, tenant: Tenant, plan: Plan | _DefaultPlanSnapshot) -> None:
        """Call only after the tenant row (with plan_id already set) has been flushed."""
        self.db.add(
            CreditTransaction(
                tenant_id=tenant.id,
                amount=plan.credit_grant_amount,
                reason=CreditTransactionReason.INITIAL_GRANT,
                balance_after=plan.credit_grant_amount,
            )
        )

    async def get_credit_status(self, tenant_id: uuid.UUID) -> tuple[Tenant, Plan]:
        tenant = await self.db.get_one(Tenant, tenant_id)
        plan = await self.db.get_one(Plan, tenant.plan_id)
        return tenant, plan

    async def ensure_access(self, tenant_id: uuid.UUID) -> int:
        """
        Pre-flight admission check: applies a lazy recurring refill if one is
        due, then enforces the trial cutoff and balance. Raises 402 if blocked,
        otherwise returns the balance.
        """
        tenant = await self.db.get(Tenant, tenant_id)
        if tenant is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Tenant not found.")
        plan = await self.db.get_one(Plan, tenant.plan_id)

        now = datetime.now(UTC)

        # Hard trial cutoff only applies to non-renewing plans -- a renewing
        # plan has no inherent end date (subscription cancellation is a
        # billing concern we don't have yet).
        if (
            plan.refill_interval_days is None
            and tenant.trial_ends_at
            and now >= tenant.trial_ends_at
        ):
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, _TRIAL_ENDED_DETAIL)

        if (
            plan.refill_interval_days is not None
            and tenant.next_refill_at
            and now >= tenant.next_refill_at
        ):
            await self._apply_recurring_refill(tenant, plan, now)

        if tenant.credit_balance <= 0:
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, _INSUFFICIENT_CREDITS_DETAIL)
        return tenant.credit_balance

    async def can_afford(self, tenant_id: uuid.UUID, *, embedding_tokens: int) -> bool:
        """For work whose whole cost is known before it is paid for."""
        balance = await self.db.scalar(select(Tenant.credit_balance).where(Tenant.id == tenant_id))
        return balance is not None and balance >= self.compute_cost(0, 0, embedding_tokens)

    async def _apply_recurring_refill(self, tenant: Tenant, plan: Plan, now: datetime) -> None:
        # Callers only get here for plans that do refill.
        assert plan.refill_interval_days is not None
        new_next_refill_at = now + timedelta(days=plan.refill_interval_days)

        # Atomic conditional UPDATE: only the first of any concurrently-racing
        # requests sees next_refill_at still <= now and applies the grant: once
        # it commits, next_refill_at has moved into the future, so a second
        # request's WHERE clause no longer matches (and it never double-grants).
        stmt = (
            update(Tenant)
            .where(
                Tenant.id == tenant.id,
                Tenant.next_refill_at.isnot(None),
                Tenant.next_refill_at <= now,
            )
            .values(
                credit_balance=Tenant.credit_balance + plan.credit_grant_amount,
                next_refill_at=new_next_refill_at,
            )
            .returning(Tenant.credit_balance)
        )
        result = await self.db.execute(stmt)
        row = result.first()

        if row is None:
            # A concurrent request already applied this refill; re-sync our
            # in-memory copy so the balance check that follows sees it.
            await self.db.refresh(tenant)
            return

        self.db.add(
            CreditTransaction(
                tenant_id=tenant.id,
                amount=plan.credit_grant_amount,
                reason=CreditTransactionReason.RECURRING_REFILL,
                balance_after=row[0],
            )
        )
        await self.db.commit()
        await self.db.refresh(tenant)

    async def charge(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        endpoint: str,
        query_text: str,
        prompt_tokens: int,
        completion_tokens: int,
        embedding_tokens: int,
        chunks_retrieved: int,
        latency_ms: float,
        llm_model: str | None = None,
    ) -> None:
        """
        Debits the real cost of a completed request and records it. Runs
        AFTER the work is done since generation length is unknown up front --
        this can take the balance slightly negative, which simply blocks the
        *next* request until refill/upgrade (the standard postpaid-metering
        pattern every major LLM API uses).
        """
        await self.stage_charge(
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint=endpoint,
            query_text=query_text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            embedding_tokens=embedding_tokens,
            chunks_retrieved=chunks_retrieved,
            latency_ms=latency_ms,
            llm_model=llm_model,
        )
        await self.db.commit()

    async def stage_charge(
        self,
        *,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID | None,
        endpoint: str,
        query_text: str,
        prompt_tokens: int,
        completion_tokens: int,
        embedding_tokens: int,
        chunks_retrieved: int,
        latency_ms: float,
        llm_model: str | None = None,
        idempotency_key: str | None = None,
    ) -> None:
        """
        `charge` without the commit, so it can share a transaction with the work
        it pays for. A second charge with the same key violates a unique
        constraint, which rolls back that whole transaction.
        """
        amount = self.compute_cost(prompt_tokens, completion_tokens, embedding_tokens)

        # Atomic debit: a single UPDATE using the column's current server-side
        # value, not a Python read-modify-write, so concurrent requests can't
        # race and corrupt the balance.
        stmt = (
            update(Tenant)
            .where(Tenant.id == tenant_id)
            .values(credit_balance=Tenant.credit_balance - amount)
            .returning(Tenant.credit_balance)
        )
        result = await self.db.execute(stmt)
        new_balance = result.scalar_one()

        usage_log = UsageLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint=endpoint,
            query_text=query_text[:1000],
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            # Deliberately prompt + completion + embedding -- a general
            # "tokens processed" figure for this row, not the narrower
            # OpenAI-style prompt+completion-only meaning.
            total_tokens=prompt_tokens + completion_tokens + embedding_tokens,
            credits_charged=amount,
            latency_ms=latency_ms,
            chunks_retrieved=chunks_retrieved,
            llm_model=llm_model,
            cost_usd=estimate_cost_usd(
                {
                    llm_model: (prompt_tokens, completion_tokens),
                    settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT: (embedding_tokens, 0),
                }
            ),
            request_id=current_context().get("request_id"),
        )
        self.db.add(usage_log)
        self.db.add(
            CreditTransaction(
                tenant_id=tenant_id,
                amount=-amount,
                reason=CreditTransactionReason.USAGE_DEBIT,
                balance_after=new_balance,
                reference_id=usage_log.id,
                idempotency_key=idempotency_key,
            )
        )


async def require_credits(
    tenant_id: Annotated[uuid.UUID, Depends(get_current_tenant_id)],
    db: Annotated[AsyncSession, Depends(get_tenant_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> AsyncGenerator[None, None]:
    """
    FastAPI dependency: blocks the request with 402 if the tenant can't pay,
    and with 429 while the rest of its credits may be needed by requests that
    are still running. The last request a balance allows can still overdraw it
    a little, because its cost isn't known in advance.
    """
    balance = await CreditService(db).ensure_access(tenant_id)
    max_running = math.ceil(balance / settings.CREDIT_RESERVE_PER_REQUEST)
    # Held until the response, including a streamed one, has been sent and charged.
    async with running_request(redis, tenant_id, max_running) as allowed:
        if not allowed:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Your remaining credits are reserved for requests that are still running. "
                "Try again when they finish.",
                headers={"Retry-After": "5"},
            )
        yield


def get_credit_service(db: Annotated[AsyncSession, Depends(get_tenant_db)]) -> CreditService:
    return CreditService(db)
