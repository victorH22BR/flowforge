"""Add durable document indexing state and job queue.

Revision ID: 20261123_1200
Revises: 20261120_1518
"""

from alembic import op
import sqlalchemy as sa


revision = "20261123_1200"
down_revision = "20261120_1518"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "knowledge_documents",
        sa.Column("indexing_status", sa.String(length=20), nullable=False, server_default="ready"),
    )
    op.create_index(
        "ix_knowledge_documents_indexing_status",
        "knowledge_documents",
        ["indexing_status"],
    )
    op.create_table(
        "document_index_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "document_id",
            sa.Integer(),
            sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_document_index_jobs_document_id",
        "document_index_jobs",
        ["document_id"],
        unique=True,
    )
    op.create_index("ix_document_index_jobs_status", "document_index_jobs", ["status"])
    op.create_index("ix_document_index_jobs_available_at", "document_index_jobs", ["available_at"])


def downgrade() -> None:
    raise RuntimeError(
        "Downgrade would discard token revocation state and durable indexing jobs. "
        "Restore from a verified backup or use a forward migration."
    )
