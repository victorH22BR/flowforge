"""Indexed candidate retrieval for document chunks."""

import json
import re

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session


MAX_CANDIDATE_TERMS = 32
MAX_RETRIEVAL_CANDIDATES = 200


def install_sqlite_search(engine: Engine) -> None:
    """Create the development SQLite FTS index when migrations are not used."""
    if engine.dialect.name != "sqlite":
        return

    with engine.begin() as connection:
        existed = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_chunks_fts'"
        ).scalar_one_or_none()
        connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts USING fts5("
            "content, content='document_chunks', content_rowid='id', "
            "tokenize='unicode61 remove_diacritics 2')"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS document_chunks_fts_insert "
            "AFTER INSERT ON document_chunks BEGIN "
            "INSERT INTO document_chunks_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS document_chunks_fts_delete "
            "AFTER DELETE ON document_chunks BEGIN "
            "INSERT INTO document_chunks_fts(document_chunks_fts, rowid, content) "
            "VALUES ('delete', old.id, old.content); END"
        )
        connection.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS document_chunks_fts_update "
            "AFTER UPDATE OF content ON document_chunks BEGIN "
            "INSERT INTO document_chunks_fts(document_chunks_fts, rowid, content) "
            "VALUES ('delete', old.id, old.content); "
            "INSERT INTO document_chunks_fts(rowid, content) VALUES (new.id, new.content); END"
        )
        if not existed:
            connection.exec_driver_sql(
                "INSERT INTO document_chunks_fts(document_chunks_fts) VALUES ('rebuild')"
            )


def _fts_query(query: str) -> str:
    terms = list(dict.fromkeys(re.findall(r"[\w]{2,}", query, flags=re.UNICODE)))
    return " OR ".join(f'"{term}"' for term in terms[:MAX_CANDIDATE_TERMS])


def search_chunk_candidates(
    db: Session,
    bot_id: int,
    query: str,
    limit: int = MAX_RETRIEVAL_CANDIDATES,
) -> list[tuple[str, list[float] | None]]:
    """Use the database text index to narrow the candidate set before ranking."""
    safe_limit = min(max(limit, 1), MAX_RETRIEVAL_CANDIDATES)
    dialect = db.get_bind().dialect.name

    if dialect == "sqlite":
        match_query = _fts_query(query)
        if not match_query:
            return []
        statement = text(
            "SELECT chunks.content, chunks.embedding "
            "FROM document_chunks_fts "
            "JOIN document_chunks AS chunks ON chunks.id = document_chunks_fts.rowid "
            "JOIN knowledge_documents AS documents ON documents.id = chunks.document_id "
            "WHERE documents.bot_id = :bot_id AND document_chunks_fts MATCH :match_query "
            "ORDER BY bm25(document_chunks_fts), chunks.id DESC LIMIT :limit"
        )
        parameters = {"bot_id": bot_id, "match_query": match_query, "limit": safe_limit}
    elif dialect == "postgresql":
        statement = text(
            "SELECT chunks.content, chunks.embedding "
            "FROM document_chunks AS chunks "
            "JOIN knowledge_documents AS documents ON documents.id = chunks.document_id "
            "WHERE documents.bot_id = :bot_id "
            "AND to_tsvector('simple', chunks.content) @@ plainto_tsquery('simple', :query) "
            "ORDER BY ts_rank(to_tsvector('simple', chunks.content), "
            "plainto_tsquery('simple', :query)) DESC, chunks.id DESC LIMIT :limit"
        )
        parameters = {"bot_id": bot_id, "query": query, "limit": safe_limit}
    else:
        raise RuntimeError(f"Indexed chunk search is unsupported for database dialect: {dialect}")

    candidates: list[tuple[str, list[float] | None]] = []
    for row in db.execute(statement, parameters).mappings():
        embedding: list[float] | None = None
        if row["embedding"]:
            try:
                parsed = json.loads(row["embedding"])
                if isinstance(parsed, list) and all(isinstance(value, (int, float)) for value in parsed):
                    embedding = [float(value) for value in parsed]
            except (json.JSONDecodeError, TypeError):
                embedding = None
        candidates.append((row["content"], embedding))
    return candidates

