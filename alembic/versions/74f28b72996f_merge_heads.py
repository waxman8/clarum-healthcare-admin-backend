"""Merge heads

Revision ID: 74f28b72996f
Revises: 001cb7cc0cf4, b4c5d6e7f8a9
Create Date: 2026-08-06 18:21:50.868681

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '74f28b72996f'
down_revision: Union[str, None] = ('001cb7cc0cf4', 'b4c5d6e7f8a9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
