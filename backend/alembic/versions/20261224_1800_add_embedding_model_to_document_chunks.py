"""Add embedding_model and embedding_dimensions columns to document_chunks for AI provider tracking.

Revision ID: 20261224_1800
Revises: 20261222_2200
Create Date: 2026-12-24 18:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20261224_1800"
down_revision = "20261222_2200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column("embedding_model", sa.String(100), nullable=True),
    )
    op.add_column(
        "document_chunks",
        sa.Column("embedding_dimensions", sa.Integer, nullable=True),
    )


def downgrade() -> None:
    op.drop_column("document_chunks", "embedding_dimensions")
    op.drop_column("document_chunks", "embedding_model")
