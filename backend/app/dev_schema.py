"""Safe Alembic bootstrap for development databases created before migrations."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect


BASELINE_COLUMNS = {
    "users": {"id", "email", "password_hash", "created_at"},
    "chatbots": {
        "id", "owner_id", "name", "business_name", "description", "instructions",
        "welcome_message", "color", "allowed_domains", "created_at",
    },
    "knowledge_documents": {"id", "bot_id", "name", "content", "created_at"},
    "document_chunks": {"id", "document_id", "position", "content", "embedding"},
    "conversations": {"id", "bot_id", "visitor_id", "created_at"},
    "messages": {"id", "conversation_id", "role", "content", "created_at"},
    "rate_limit_buckets": {"key", "window_start", "expires_at", "count"},
}
BASELINE_INDEXES = {
    "users": {"ix_users_email"},
    "chatbots": {"ix_chatbots_owner_id"},
    "knowledge_documents": {"ix_knowledge_documents_bot_id"},
    "document_chunks": {"ix_document_chunks_document_id"},
    "conversations": {"ix_conversations_bot_id", "ix_conversations_visitor_id"},
    "messages": {"ix_messages_conversation_id"},
    "rate_limit_buckets": {"ix_rate_limit_buckets_expires_at"},
}
BASELINE_FOREIGN_KEYS = (
    ("chatbots", ("owner_id",), "users", ("id",)),
    ("knowledge_documents", ("bot_id",), "chatbots", ("id",)),
    ("document_chunks", ("document_id",), "knowledge_documents", ("id",)),
    ("conversations", ("bot_id",), "chatbots", ("id",)),
    ("messages", ("conversation_id",), "conversations", ("id",)),
)


def _config(engine: Engine) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    url = engine.url.render_as_string(hide_password=False).replace("%", "%%")
    config.set_main_option("sqlalchemy.url", url)
    # Use absolute path for script_location to work from any working directory
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    return config


def _has_baseline_constraints(inspector) -> bool:
    for table, expected_indexes in BASELINE_INDEXES.items():
        indexes = {index["name"] for index in inspector.get_indexes(table)}
        if not expected_indexes <= indexes:
            return False

    for table, columns, referred_table, referred_columns in BASELINE_FOREIGN_KEYS:
        foreign_keys = inspector.get_foreign_keys(table)
        if not any(
            tuple(key["constrained_columns"]) == columns
            and key["referred_table"] == referred_table
            and tuple(key["referred_columns"]) == referred_columns
            and (key.get("options") or {}).get("ondelete", "").upper() == "CASCADE"
            for key in foreign_keys
        ):
            return False

    user_indexes = {
        index["name"]: index
        for index in inspector.get_indexes("users")
    }
    if not user_indexes["ix_users_email"].get("unique"):
        return False
    bucket_pk = inspector.get_pk_constraint("rate_limit_buckets")
    if tuple(bucket_pk.get("constrained_columns") or ()) != ("key", "window_start"):
        return False
    return True


def _current_model_schema(engine: Engine) -> bool:
    inspector = inspect(engine)
    if not all(inspector.has_table(table) for table in BASELINE_COLUMNS):
        return False
    for table, expected in BASELINE_COLUMNS.items():
        actual = {column["name"] for column in inspector.get_columns(table)}
        if not expected <= actual:
            return False
    users = {column["name"] for column in inspector.get_columns("users")}
    documents = {
        column["name"] for column in inspector.get_columns("knowledge_documents")
    }
    jobs = {
        column["name"] for column in inspector.get_columns("document_index_jobs")
    } if inspector.has_table("document_index_jobs") else set()
    job_indexes = {
        index["name"] for index in inspector.get_indexes("document_index_jobs")
    } if jobs else set()
    current_indexes = {
        "ix_knowledge_documents_indexing_status",
        "ix_document_index_jobs_document_id",
        "ix_document_index_jobs_status",
        "ix_document_index_jobs_available_at",
        "ix_conversations_bot_id_id",
        "ix_messages_conversation_id_id",
    }
    all_indexes = {
        index["name"]
        for table in ("knowledge_documents", "conversations", "messages")
        for index in inspector.get_indexes(table)
    } | job_indexes
    return (
        "token_version" in users
        and "indexing_status" in documents
        and {
            "id", "document_id", "status", "attempts", "available_at",
            "locked_until", "last_error", "created_at",
        } <= jobs
        and current_indexes <= all_indexes
        and _has_baseline_constraints(inspector)
    )


def _validate_legacy_schema(engine: Engine) -> str:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names()) - {"alembic_version"}
    expected_tables = set(BASELINE_COLUMNS)
    if existing_tables != expected_tables:
        missing = sorted(expected_tables - existing_tables)
        extra = sorted(existing_tables - expected_tables)
        raise RuntimeError(
            "Unversioned development database does not match a known FlowForge schema; "
            f"missing tables={missing}, extra tables={extra}. Back up and migrate it manually."
        )

    missing_columns: dict[str, list[str]] = {}
    for table, expected in BASELINE_COLUMNS.items():
        actual = {column["name"] for column in inspector.get_columns(table)}
        missing = expected - actual
        if missing:
            missing_columns[table] = sorted(missing)
    if missing_columns:
        raise RuntimeError(
            "Unversioned development database is missing baseline columns; "
            f"back up and migrate it manually: {missing_columns}"
        )
    if not _has_baseline_constraints(inspector):
        raise RuntimeError(
            "Unversioned development database does not match FlowForge baseline indexes "
            "or foreign keys. Back up and migrate it manually."
        )

    users = {column["name"] for column in inspector.get_columns("users")}
    return "20261120_1518" if "email_verified" in users else "20261120_1115"


def upgrade_development_schema(engine: Engine) -> None:
    """Upgrade empty or known legacy development DBs without dropping application data."""
    config = _config(engine)
    inspector = inspect(engine)
    if not inspector.has_table("alembic_version"):
        app_tables = set(inspector.get_table_names())
        if not app_tables:
            command.upgrade(config, "head")
            return

        if _current_model_schema(engine):
            command.stamp(config, "head")
        else:
            baseline = _validate_legacy_schema(engine)
            command.stamp(config, baseline)

    command.upgrade(config, "head")
