"""add_claim_holds

Revision ID: c44b7d2e8f13
Revises: c51a0e7b9d21
Create Date: 2026-12-30 01:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c44b7d2e8f13'
down_revision: Union[str, None] = 'c51a0e7b9d21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('claim_holds',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('claim_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=30), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('held_by_user_id', sa.Integer(), nullable=True),
    sa.Column('held_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('released_by_user_id', sa.Integer(), nullable=True),
    sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolution', sa.String(length=30), nullable=True),
    sa.Column('release_reason', sa.String(length=500), nullable=True),
    sa.Column('release_notes', sa.Text(), nullable=True),
    sa.Column('scheme_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('claim_holds', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_claim_holds_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_claim_holds_claim_id'), ['claim_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_claim_holds_scheme_id'), ['scheme_id'], unique=False)


def downgrade() -> None:
    # Claims still on hold would be stranded without their hold records.
    op.execute("UPDATE claims SET status = 'received' WHERE status = 'hold'")
    with op.batch_alter_table('claim_holds', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_claim_holds_scheme_id'))
        batch_op.drop_index(batch_op.f('ix_claim_holds_claim_id'))
        batch_op.drop_index(batch_op.f('ix_claim_holds_id'))
    op.drop_table('claim_holds')
