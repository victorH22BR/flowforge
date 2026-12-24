"""Add widget_capability_tokens table for one-time-use enforcement

Revision ID: f3d01a3b3e9e
Revises: 5b7c260dd6ac
Create Date: 2026-12-22 22:44:08.627742
"""

from alembic import op
import sqlalchemy as sa

revision = 'f3d01a3b3e9e'
down_revision = '5b7c260dd6ac'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "widget_capability_tokens",
        sa.Column("jti", sa.String(36), nullable=False),
        sa.Column("bot_id", sa.Integer(), nullable=False),
        sa.Column(
            "used_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["bot_id"],
            ["chatbots.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index(
        "ix_widget_capability_tokens_bot_id",
        "widget_capability_tokens",
        ["bot_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_widget_capability_tokens_bot_id", table_name="widget_capability_tokens")
    op.drop_table("widget_capability_tokens")
