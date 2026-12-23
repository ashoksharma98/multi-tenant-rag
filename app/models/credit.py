import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class Plan(Base, TimestampMixin):
    """
    A credit plan. Deliberately a table, not an enum/hardcoded constant: adding a
    paid "pro"/"team" tier later (once billing exists) is an INSERT, not a
    schema or code change.
    """

    __tablename__ = "plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    credit_grant_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    # None = one-time grant only, no auto top-up (e.g. a non-renewing trial).
    # Set = recurring grant every N days (e.g. 30 for a monthly paid plan).
    refill_interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # None = no inherent time limit (plan lasts until cancelled -- a billing
    # concern we don't have yet). Set = hard cutoff N days after being granted,
    # enforced regardless of remaining credit balance (the trial's "whichever
    # comes first" rule).
    trial_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CreditTransactionReason(str, enum.Enum):
    INITIAL_GRANT = "initial_grant"
    RECURRING_REFILL = "recurring_refill"
    USAGE_DEBIT = "usage_debit"
    MANUAL_ADJUSTMENT = "manual_adjustment"


class CreditTransaction(Base):
    """
    Immutable ledger entry. Never updated or deleted -- Tenant.credit_balance is
    a cached fast-read value kept in sync with this ledger, not the other way
    around, so the balance is always reconstructable/auditable from history.
    """

    __tablename__ = "credit_transactions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_credit_transactions_tenant_idempotency_key"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    amount: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # positive = grant/refund, negative = debit
    reason: Mapped[CreditTransactionReason] = mapped_column(String(50), nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    # Traceability back to the UsageLog row that caused a debit, if any.
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Names the one operation this entry pays for, so it can't be charged twice.
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
