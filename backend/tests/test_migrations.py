from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text

from app.dev_schema import upgrade_development_schema
from app.models import Base


def test_migrations_upgrade_and_non_destructive_downgrade(tmp_path):
    database_path = tmp_path / "migration-validation.sqlite"
    database_url = f"sqlite:///{database_path}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "head")
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (email, password_hash) VALUES ('preserve@example.test', 'hash')")
        )
        connection.execute(
            text("INSERT INTO chatbots (owner_id, name, business_name, description, instructions, welcome_message, color, allowed_domains) "
                 "VALUES (1, 'bot', '', '', '', '', '#000000', '')")
        )
        connection.execute(
            text("INSERT INTO knowledge_documents (bot_id, name, content) VALUES (1, 'doc', 'content')")
        )
        connection.execute(
            text("INSERT INTO document_chunks (document_id, position, content, embedding) VALUES (1, 0, 'content', '')")
        )
        connection.execute(
            text("INSERT INTO document_index_jobs (document_id, status, attempts) VALUES (1, 'pending', 0)")
        )

    command.downgrade(config, "20261123_1200")
    assert "document_chunks_fts" not in inspect(engine).get_table_names()
    assert inspect(engine).has_table("document_index_jobs")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM document_chunks")) == 1
        assert connection.scalar(text("SELECT count(*) FROM document_index_jobs")) == 1

    command.upgrade(config, "head")
    with pytest.raises(RuntimeError, match="Downgrade would discard"):
        command.downgrade(config, "20261120_1518")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM users")) == 1
        assert connection.scalar(text("SELECT count(*) FROM document_chunks")) == 1
        assert connection.scalar(text("SELECT count(*) FROM document_index_jobs")) == 1
    engine.dispose()


def test_development_bootstrap_upgrades_legacy_unversioned_data(tmp_path):
    database_path = tmp_path / "legacy-development.sqlite"
    database_url = f"sqlite:///{database_path}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    engine = create_engine(database_url)

    command.upgrade(config, "20261120_1518")
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (email, password_hash, email_verified) "
                 "VALUES ('legacy@example.test', 'hash', 1)")
        )
        connection.execute(text("DROP TABLE alembic_version"))

    upgrade_development_schema(engine)

    with engine.connect() as connection:
        assert connection.scalar(
            text("SELECT email FROM users WHERE id = 1")
        ) == "legacy@example.test"
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261222_2200"
        assert "token_version" in {column["name"] for column in inspect(connection).get_columns("users")}
        assert inspect(connection).has_table("document_index_jobs")
        assert inspect(connection).has_table("widget_capability_tokens")
    engine.dispose()


def test_baseline_and_privacy_downgrades_refuse_to_drop_user_data(tmp_path):
    database_path = tmp_path / "irreversible-migrations.sqlite"
    database_url = f"sqlite:///{database_path}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    engine = create_engine(database_url)

    command.upgrade(config, "20261120_1518")
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (email, password_hash, email_verified) "
                 "VALUES ('keep@example.test', 'hash', 1)")
        )
    with pytest.raises(RuntimeError, match="Removing email verification state"):
        command.downgrade(config, "20261120_1115")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM users")) == 1
        assert connection.scalar(
            text("SELECT email_verified FROM users WHERE id=1")
        ) == 1

    baseline_config = Config("alembic.ini")
    baseline_url = f"sqlite:///{tmp_path / 'baseline.sqlite'}"
    baseline_config.set_main_option("sqlalchemy.url", baseline_url)
    baseline_engine = create_engine(baseline_url)
    command.upgrade(baseline_config, "20261120_1115")
    with pytest.raises(RuntimeError, match="initial FlowForge schema"):
        command.downgrade(baseline_config, "base")
    assert inspect(baseline_engine).has_table("users")
    baseline_engine.dispose()
    engine.dispose()


def test_development_bootstrap_recognizes_current_unversioned_schema(tmp_path):
    database_path = tmp_path / "current-unversioned.sqlite"
    engine = create_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(engine)

    upgrade_development_schema(engine)

    with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261222_2200"
    engine.dispose()
