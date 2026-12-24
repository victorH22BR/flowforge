"""Add worker_id to document_index_jobs for lease ownership tracking.

Revision ID: 20261222_2200
Revises: f3d01a3b3e9e
Create Date: 2026-12-22 22:44:08.627742
"""

from alembic import op
import sqlalchemy as sa


revision = "20261222_2200"
down_revision = "f3d01a3b3e9e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_index_jobs",
        sa.Column("worker_id", sa.String(36), nullable=True, index=True),
    )


def downgrade() -> None:
    # SQLite does not support dropping a column with a dependent index;
    # drop the index first, then the column.
    op.drop_index("ix_document_index_jobs_worker_id", table_name="document_index_jobs")
    op.drop_column("document_index_jobs", "worker_id")
