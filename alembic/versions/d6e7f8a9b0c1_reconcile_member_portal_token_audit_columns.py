"""Reconcile audit columns on member portal tokens.

Some databases were migrated with an early version of the member portal token
migration that did not create the ``Auditable`` mixin columns.  The revision was
subsequently updated, leaving already-stamped databases with a table shape that
does not match the model.  Add any missing columns here rather than changing
the historical revision again.

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-08-11 20:15:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "d6e7f8a9b0c1"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    existing_columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("member_portal_tokens")
    }

    missing_columns = [
        column
        for column in (
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("updated_by", sa.Integer(), nullable=True),
        )
        if column.name not in existing_columns
    ]

    if missing_columns:
        with op.batch_alter_table("member_portal_tokens") as batch_op:
            for column in missing_columns:
                batch_op.add_column(column)


def downgrade():
    # The preceding revision's current definition includes these columns.  This
    # migration may also have been a no-op on a database created from that
    # definition, so dropping them would make a downgrade inconsistent.
    pass
