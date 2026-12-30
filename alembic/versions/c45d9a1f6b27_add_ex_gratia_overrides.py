"""add_ex_gratia_overrides

Revision ID: c45d9a1f6b27
Revises: c44b7d2e8f13
Create Date: 2026-12-30 01:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c45d9a1f6b27'
down_revision: Union[str, None] = 'c44b7d2e8f13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('schemes', sa.Column('ex_gratia_cap_cents', sa.Integer(), nullable=False, server_default='5000000'))
    op.create_table('ex_gratia_overrides',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('claim_id', sa.Integer(), nullable=False),
    sa.Column('proposed_by_user_id', sa.Integer(), nullable=False),
    sa.Column('proposed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('amount_cents', sa.Integer(), nullable=False),
    sa.Column('approved_by_user_id', sa.Integer(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('scheme_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=50), nullable=False),
    sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status_changed_by', sa.Integer(), nullable=True),
    sa.Column('status_reason', sa.String(length=500), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ex_gratia_overrides', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ex_gratia_overrides_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ex_gratia_overrides_claim_id'), ['claim_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ex_gratia_overrides_scheme_id'), ['scheme_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('ex_gratia_overrides', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ex_gratia_overrides_scheme_id'))
        batch_op.drop_index(batch_op.f('ix_ex_gratia_overrides_claim_id'))
        batch_op.drop_index(batch_op.f('ix_ex_gratia_overrides_id'))
    op.drop_table('ex_gratia_overrides')
    with op.batch_alter_table('schemes', schema=None) as batch_op:
        batch_op.drop_column('ex_gratia_cap_cents')
