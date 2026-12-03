"""brokerage links (SnapTrade)

Revision ID: c41d7e2a9b13
Revises: 8e32913a6a5e
Create Date: 2026-12-02 20:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c41d7e2a9b13'
down_revision: Union[str, Sequence[str], None] = '8e32913a6a5e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('brokerage_links',
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('snaptrade_user_id', sa.String(length=64), nullable=False),
    sa.Column('secret_enc', sa.Text(), nullable=False),
    sa.Column('state_enc', sa.Text(), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id'),
    sa.UniqueConstraint('snaptrade_user_id')
    )


def downgrade() -> None:
    op.drop_table('brokerage_links')
