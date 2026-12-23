"""add is_active to chatbots

Revision ID: 20261221_2120
Revises: 20261123_1201
Create Date: 2026-12-21 21:20:00.187480
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '20261221_2120'
down_revision = '20261123_1201'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('chatbots', sa.Column('is_active', sa.Boolean(), server_default='TRUE', nullable=False))


def downgrade() -> None:
    op.drop_column('chatbots', 'is_active')
