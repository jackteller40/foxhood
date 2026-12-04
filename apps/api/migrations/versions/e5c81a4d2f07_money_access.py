"""users.money_access: see the Money page and banking tools without being an admin (the demo account)

Revision ID: e5c81a4d2f07
Revises: d7a3f19c5e02
Create Date: 2026-12-03 21:45:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e5c81a4d2f07'
down_revision: Union[str, Sequence[str], None] = 'd7a3f19c5e02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('money_access', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('users', 'money_access')
