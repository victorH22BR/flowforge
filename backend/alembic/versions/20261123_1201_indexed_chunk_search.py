"""Add indexed full-text retrieval for document chunks.

Revision ID: 20261123_1201
Revises: 20261123_1200
"""

from alembic import op
import sqlalchemy as sa


revision = "20261123_1201"
down_revision = "20261123_1200"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_conversations_bot_id_id", "conversations", ["bot_id", "id"])
    op.create_index("ix_messages_conversation_id_id", "messages", ["conversation_id", "id"])
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            "CREATE VIRTUAL TABLE document_chunks_fts USING fts5(content, "
            "content='document_chunks', content_rowid='id', "
            "tokenize='unicode61 remove_diacritics 2')"
        )
        op.execute(
            "CREATE TRIGGER document_chunks_fts_insert AFTER INSERT ON document_chunks "
            "BEGIN INSERT INTO document_chunks_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        op.execute(
            "CREATE TRIGGER document_chunks_fts_delete AFTER DELETE ON document_chunks "
            "BEGIN INSERT INTO document_chunks_fts(document_chunks_fts, rowid, content) "
            "VALUES ('delete', old.id, old.content); END"
        )
        op.execute(
            "CREATE TRIGGER document_chunks_fts_update AFTER UPDATE OF content ON document_chunks "
            "BEGIN INSERT INTO document_chunks_fts(document_chunks_fts, rowid, content) "
            "VALUES ('delete', old.id, old.content); "
            "INSERT INTO document_chunks_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        op.execute("INSERT INTO document_chunks_fts(document_chunks_fts) VALUES ('rebuild')")
    elif dialect == "postgresql":
        index_definitions = {
            "ix_conversations_bot_id_id": (
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_conversations_bot_id_id "
                "ON conversations (bot_id, id)"
            ),
            "ix_messages_conversation_id_id": (
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_messages_conversation_id_id "
                "ON messages (conversation_id, id)"
            ),
            "ix_document_chunks_search_gin": (
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_document_chunks_search_gin "
                "ON document_chunks USING gin (to_tsvector('simple', content))"
            ),
        }
        with op.get_context().autocommit_block():
            bind = op.get_bind()
            for name, statement in index_definitions.items():
                valid = bind.execute(
                    sa.text(
                        "SELECT i.indisvalid FROM pg_index i "
                        "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = :name"
                    ),
                    {"name": name},
                ).scalar_one_or_none()
                if valid is False:
                    op.execute(f"DROP INDEX CONCURRENTLY {name}")
                op.execute(statement)
    else:
        raise RuntimeError(f"Indexed chunk search is unsupported for database dialect: {dialect}")


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER document_chunks_fts_update")
        op.execute("DROP TRIGGER document_chunks_fts_delete")
        op.execute("DROP TRIGGER document_chunks_fts_insert")
        op.execute("DROP TABLE document_chunks_fts")
    elif dialect == "postgresql":
        op.drop_index("ix_document_chunks_search_gin", table_name="document_chunks")
    else:
        raise RuntimeError(f"Indexed chunk search is unsupported for database dialect: {dialect}")
    op.drop_index("ix_messages_conversation_id_id", table_name="messages")
    op.drop_index("ix_conversations_bot_id_id", table_name="conversations")
