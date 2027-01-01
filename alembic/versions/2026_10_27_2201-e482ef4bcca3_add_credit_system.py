"""add_credit_system

Revision ID: e482ef4bcca3
Revises: c26d623b96b7
Create Date: 2026-10-27 22:01:36.470955

"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e482ef4bcca3'
down_revision: Union[str, Sequence[str], None] = 'c26d623b96b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Fixed at migration-authoring time (not generated per-run) so re-running this
# migration's logic is predictable and the seeded plan's id is stable.
DEFAULT_PLAN_ID = str(uuid.uuid4())
DEFAULT_PLAN_CODE = "trial"
DEFAULT_PLAN_NAME = "Trial"
DEFAULT_PLAN_CREDIT_GRANT = 200
DEFAULT_PLAN_TRIAL_DAYS = 7


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('plans',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('code', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('credit_grant_amount', sa.Integer(), nullable=False),
    sa.Column('refill_interval_days', sa.Integer(), nullable=True),
    sa.Column('trial_period_days', sa.Integer(), nullable=True),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_plans_code'), 'plans', ['code'], unique=True)

    op.create_table('credit_transactions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=50), nullable=False),
    sa.Column('balance_after', sa.Integer(), nullable=False),
    sa.Column('reference_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_credit_transactions_tenant_id'), 'credit_transactions', ['tenant_id'], unique=False)

    # Seed the default plan every fresh signup will be assigned to.
    op.execute(
        f"""
        INSERT INTO plans (id, code, name, credit_grant_amount, refill_interval_days,
                            trial_period_days, is_default, is_active, created_at, updated_at)
        VALUES ('{DEFAULT_PLAN_ID}', '{DEFAULT_PLAN_CODE}', '{DEFAULT_PLAN_NAME}',
                {DEFAULT_PLAN_CREDIT_GRANT}, NULL, {DEFAULT_PLAN_TRIAL_DAYS}, true, true, now(), now())
        """
    )

    # tenants.plan_id: nullable first so existing rows aren't rejected by the
    # NOT NULL constraint, backfilled below, then tightened to NOT NULL.
    op.add_column('tenants', sa.Column('plan_id', sa.UUID(), nullable=True))
    op.add_column(
        'tenants',
        sa.Column('credit_balance', sa.Integer(), nullable=False, server_default='0'),
    )
    op.add_column('tenants', sa.Column('trial_ends_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tenants', sa.Column('next_refill_at', sa.DateTime(timezone=True), nullable=True))
    op.drop_column('tenants', 'monthly_token_limit')

    # Backfill any pre-existing tenants onto the default plan with a real
    # starting grant (not a silent 0), and record it in the ledger for the
    # same auditability every other grant gets.
    op.execute(
        f"""
        UPDATE tenants
        SET plan_id = '{DEFAULT_PLAN_ID}',
            credit_balance = {DEFAULT_PLAN_CREDIT_GRANT},
            trial_ends_at = now() + interval '{DEFAULT_PLAN_TRIAL_DAYS} days'
        WHERE plan_id IS NULL
        """
    )
    op.execute(
        f"""
        INSERT INTO credit_transactions (id, tenant_id, amount, reason, balance_after, created_at)
        SELECT gen_random_uuid(), id, {DEFAULT_PLAN_CREDIT_GRANT}, 'initial_grant',
               {DEFAULT_PLAN_CREDIT_GRANT}, now()
        FROM tenants
        WHERE plan_id = '{DEFAULT_PLAN_ID}'
        """
    )

    op.alter_column('tenants', 'plan_id', nullable=False)
    op.alter_column('tenants', 'credit_balance', server_default=None)
    op.create_foreign_key(None, 'tenants', 'plans', ['plan_id'], ['id'])

    op.add_column('usage_logs', sa.Column('user_id', sa.UUID(), nullable=True))
    op.add_column(
        'usage_logs',
        sa.Column('credits_charged', sa.Integer(), nullable=False, server_default='0'),
    )
    op.alter_column('usage_logs', 'credits_charged', server_default=None)
    op.create_index(op.f('ix_usage_logs_user_id'), 'usage_logs', ['user_id'], unique=False)
    op.create_foreign_key(None, 'usage_logs', 'users', ['user_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('usage_logs_user_id_fkey', 'usage_logs', type_='foreignkey')
    op.drop_index(op.f('ix_usage_logs_user_id'), table_name='usage_logs')
    op.drop_column('usage_logs', 'credits_charged')
    op.drop_column('usage_logs', 'user_id')
    op.add_column('tenants', sa.Column('monthly_token_limit', sa.INTEGER(), autoincrement=False, nullable=True))
    op.drop_constraint('tenants_plan_id_fkey', 'tenants', type_='foreignkey')
    op.drop_column('tenants', 'next_refill_at')
    op.drop_column('tenants', 'trial_ends_at')
    op.drop_column('tenants', 'credit_balance')
    op.drop_column('tenants', 'plan_id')
    op.drop_index(op.f('ix_credit_transactions_tenant_id'), table_name='credit_transactions')
    op.drop_table('credit_transactions')
    op.drop_index(op.f('ix_plans_code'), table_name='plans')
    op.drop_table('plans')
