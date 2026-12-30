"""add_claim_source

Revision ID: c51a0e7b9d21
Revises: e12f8651d10f
Create Date: 2026-12-30 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c51a0e7b9d21'
down_revision: Union[str, None] = 'e12f8651d10f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'claims',
        sa.Column('source', sa.String(length=30), nullable=False, server_default='API_MANUAL'),
    )


def downgrade() -> None:
    with op.batch_alter_table('claims', schema=None) as batch_op:
        batch_op.drop_column('source')
