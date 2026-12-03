"""plaid items and transactions (owner-only bank and card connections)

Revision ID: d7a3f19c5e02
Revises: c41d7e2a9b13
Create Date: 2026-12-03 14:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd7a3f19c5e02'
down_revision: Union[str, Sequence[str], None] = 'c41d7e2a9b13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('plaid_items',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('plaid_item_id', sa.String(length=128), nullable=False),
    sa.Column('access_token_enc', sa.Text(), nullable=False),
    sa.Column('payload_enc', sa.Text(), nullable=False),
    sa.Column('cursor', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('plaid_item_id')
    )
    op.create_index(op.f('ix_plaid_items_user_id'), 'plaid_items', ['user_id'], unique=False)
    op.create_table('fin_transactions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('item_id', sa.Uuid(), nullable=False),
    sa.Column('plaid_txn_id', sa.String(length=128), nullable=False),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('payload_enc', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['item_id'], ['plaid_items.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'plaid_txn_id')
    )
    op.create_index('ix_fin_txn_user_date', 'fin_transactions', ['user_id', 'date'], unique=False)
    op.create_index(op.f('ix_fin_transactions_item_id'), 'fin_transactions', ['item_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_fin_transactions_item_id'), table_name='fin_transactions')
    op.drop_index('ix_fin_txn_user_date', table_name='fin_transactions')
    op.drop_table('fin_transactions')
    op.drop_index(op.f('ix_plaid_items_user_id'), table_name='plaid_items')
    op.drop_table('plaid_items')
