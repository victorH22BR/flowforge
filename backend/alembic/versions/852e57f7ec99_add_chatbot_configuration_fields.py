"""Add chatbot configuration fields

Revision ID: 852e57f7ec99
Revises: 20261221_2120
Create Date: 2026-12-21 22:19:47.944972
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '852e57f7ec99'
down_revision = '20261221_2120'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('chatbots', sa.Column('fallback_message', sa.String(length=500), server_default='', nullable=True))
    op.add_column('chatbots', sa.Column('ai_provider', sa.String(length=100), server_default='openai', nullable=True))
    op.add_column('chatbots', sa.Column('ai_model', sa.String(length=100), server_default='gpt-4o-mini', nullable=True))
    op.add_column('chatbots', sa.Column('temperature', sa.Float(), server_default='0.7', nullable=True))
    op.add_column('chatbots', sa.Column('max_response_tokens', sa.Integer(), server_default='600', nullable=True))
    op.add_column('chatbots', sa.Column('retrieval_config', sa.Text(), server_default='{}', nullable=True))


def downgrade() -> None:
    op.drop_column('chatbots', 'retrieval_config')
    op.drop_column('chatbots', 'max_response_tokens')
    op.drop_column('chatbots', 'temperature')
    op.drop_column('chatbots', 'ai_model')
    op.drop_column('chatbots', 'ai_provider')
    op.drop_column('chatbots', 'fallback_message')