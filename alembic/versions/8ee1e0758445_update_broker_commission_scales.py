"""update_broker_commission_scales

Revision ID: 8ee1e0758445
Revises: 74f28b72996f
Create Date: 2026-08-06 18:34:37.260032

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8ee1e0758445'
down_revision: Union[str, None] = '74f28b72996f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('broker_commission_scales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('broker_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('effective_from', sa.Date(), server_default='2026-08-01', nullable=False))
        batch_op.add_column(sa.Column('effective_to', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('max_pmpm_cents', sa.Integer(), server_default='0', nullable=False))
        batch_op.drop_column('effective_date')
        batch_op.drop_column('regulatory_max_cents')
        batch_op.drop_column('end_date')


def downgrade() -> None:
    with op.batch_alter_table('broker_commission_scales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('end_date', sa.DATE(), nullable=True))
        batch_op.add_column(sa.Column('regulatory_max_cents', sa.INTEGER(), nullable=True))
        batch_op.add_column(sa.Column('effective_date', sa.DATE(), server_default='2026-08-01', nullable=False))
        batch_op.drop_column('max_pmpm_cents')
        batch_op.drop_column('effective_to')
        batch_op.drop_column('effective_from')
        batch_op.drop_column('broker_id')
