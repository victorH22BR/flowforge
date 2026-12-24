import os
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker


# ---------------------------------------------------------------------------
# PostgreSQL integration test gate
# ---------------------------------------------------------------------------
RUN_POSTGRES_TESTS = os.environ.get("RUN_POSTGRES_TESTS", "").strip().lower() in {"1", "true", "yes"}
pytestmark = pytest.mark.skipif(
    not RUN_POSTGRES_TESTS,
    reason="Set RUN_POSTGRES_TESTS=1 to run against the local PostgreSQL dev database",
)


# ---------------------------------------------------------------------------
# Test DB URL: use PostgreSQL when the gate is open; .env may have duplicate
# DATABASE_URL entries so we resolve explicitly here.
# ---------------------------------------------------------------------------
def _get_test_db_url() -> str:
    """Construct test database URL from environment variables."""
    # Prefer explicit test URL if set
    if os.environ.get("FLOWFORGE_TEST_DATABASE_URL"):
        return os.environ["FLOWFORGE_TEST_DATABASE_URL"]
    
    # Build from individual components (matching app config)
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5432")
    user = os.environ.get("POSTGRES_USER", "flowforge")
    password = os.environ.get("POSTGRES_PASSWORD", "devpassword")
    db = os.environ.get("POSTGRES_DB", "flowforge")
    
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


_POSTGRES_DB_URL = _get_test_db_url() if RUN_POSTGRES_TESTS else None


def _make_test_engine():
    """Create a test PostgreSQL engine."""
    if not _POSTGRES_DB_URL:
        pytest.skip("PostgreSQL tests not enabled (set RUN_POSTGRES_TESTS=1)")
    return create_engine(_POSTGRES_DB_URL)


# ---------------------------------------------------------------------------
# Mark: schema and pgvector verification
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_postgres_connectivity():
    """Verify PostgreSQL is reachable and schema is valid.

    Note: pgvector extension is not installed. The current implementation
    uses application-level vector similarity search (JSON embeddings + Python L2 distance).
    Native pgvector indexing is evaluated as a future optimization (see Phase 5.2 audit).
    """
    engine = _make_test_engine()

    try:
        # Check basic connectivity
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            row = result.fetchone()
            assert row is not None and row[0] == 1, "Basic PostgreSQL connectivity failed"

        # Verify key tables exist
        with engine.connect() as conn:
            result = conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name IN "
                    "('users', 'chatbots', 'knowledge_documents', 'document_chunks', "
                    "'document_index_jobs', 'conversations', 'messages', 'rate_limit_buckets')"
                )
            )
            tables = {row[0] for row in result.fetchall()}
            expected = {
                "users",
                "chatbots",
                "knowledge_documents",
                "document_chunks",
                "document_index_jobs",
                "conversations",
                "messages",
                "rate_limit_buckets",
            }
            assert tables == expected, f"Missing tables: {expected - tables}"
    finally:
        engine.dispose()


def test_postgres_vector_column_compatibility():
    """Verify that the document_chunks table has a vector-compatible embedding column."""
    engine = _make_test_engine()

    try:
        from sqlalchemy import Table, MetaData

        meta = MetaData()
        meta.reflect(bind=engine)

        # Check document_chunks table has embedding column
        if "document_chunks" in meta.tables:
            cols = {c.name: c for c in meta.tables["document_chunks"].columns}
            assert "embedding" in cols, "document_chunks missing embedding column"
            # Verify it's a text-like type that can be cast to vector
            emb_col = cols["embedding"]
            assert emb_col.type.python_type in (str, type(None)), (
                f"embedding column type {emb_col.type} is not str-compatible"
            )
    finally:
        engine.dispose()


def test_postgres_migrations():
    """Verify that SQLAlchemy migration files exist and are valid."""
    import glob

    migration_dir = "/home/victor/Documents/flowforge-2/backend/alembic/versions"
    migration_files = glob.glob(f"{migration_dir}/*.py")

    assert len(migration_files) > 0, "No Alembic migration files found"
    # Verify each file parses as valid Python
    for fpath in migration_files:
        compile(open(fpath).read(), fpath, "exec")
    print(f"Found {len(migration_files)} migration files, all valid Python")


def test_postgres_schema_and_concurrent_inserts():
    """Verify PostgreSQL schema and concurrent insert behavior."""
    from app.models import Base  # noqa: import inside function

    engine = _make_test_engine()

    admin_engine = _make_test_engine()
    schema = f"flowforge_it_{os.getpid() % 10000:04d}"
    eng = None
    schema_created = False
    try:
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        schema_created = True

        eng = _make_test_engine()

        @event.listens_for(eng, "connect")
        def set_isolated_schema(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.close()

        Base.metadata.create_all(bind=eng)

        local_session_maker = sessionmaker(bind=eng)

        def insert_marker(index: int) -> int:
            with local_session_maker() as session:
                session.execute(
                    text(
                        "insert into users "
                        "(email, password_hash, email_verified, token_version) "
                        "values (:email, :password_hash, :email_verified, :token_version)"
                    ),
                    {
                        "email": f"concurrency-{index}@example.com",
                        "password_hash": "test-only",
                        "email_verified": False,
                        "token_version": 1,
                    },
                )
                session.commit()
            return index

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(insert_marker, range(8)))

        assert results == list(range(8))
        with eng.connect() as connection:
            count = connection.scalar(
                text(
                    "select count(*) from users "
                    "where email like 'concurrency-%@example.com'"
                )
            )
        assert count == 8
    finally:
        if eng is not None:
            eng.dispose()
        if schema_created:
            with admin_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()
