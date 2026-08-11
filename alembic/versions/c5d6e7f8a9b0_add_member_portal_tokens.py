"""add member portal tokens

Revision ID: c5d6e7f8a9b0
Revises: e12f8651d10f
Create Date: 2026-08-11 16:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c5d6e7f8a9b0'
down_revision = 'e12f8651d10f'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'member_portal_tokens',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('member_id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('token_hash', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='pending'),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['member_id'], ['members.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash')
    )
    op.create_index(op.f('ix_member_portal_tokens_id'), 'member_portal_tokens', ['id'], unique=False)
    op.create_index(op.f('ix_member_portal_tokens_member_id'), 'member_portal_tokens', ['member_id'], unique=False)
    op.create_index(op.f('ix_member_portal_tokens_email'), 'member_portal_tokens', ['email'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_member_portal_tokens_email'), table_name='member_portal_tokens')
    op.drop_index(op.f('ix_member_portal_tokens_member_id'), table_name='member_portal_tokens')
    op.drop_index(op.f('ix_member_portal_tokens_id'), table_name='member_portal_tokens')
    op.drop_table('member_portal_tokens')
