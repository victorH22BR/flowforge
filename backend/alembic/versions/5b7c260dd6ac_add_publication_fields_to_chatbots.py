"""add_publication_fields_to_chatbots

Revision ID: 5b7c260dd6ac
Revises: 852e57f7ec99
Create Date: 2026-12-22 08:26:06.229169

"""
from alembic import op
import sqlalchemy as sa

revision = '5b7c260dd6ac'
down_revision = '852e57f7ec99'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add is_published column with default False
    op.add_column(
        'chatbots',
        sa.Column('is_published', sa.Boolean(), nullable=False, server_default=sa.false())
    )
    # Add published_at column (nullable, no default)
    op.add_column(
        'chatbots',
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('chatbots', 'published_at')
    op.drop_column('chatbots', 'is_published')