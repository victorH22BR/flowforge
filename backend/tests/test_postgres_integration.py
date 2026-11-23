from concurrent.futures import ThreadPoolExecutor
import os
import re
import uuid

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.models import Base


TEST_DATABASE_URL = os.environ.get("FLOWFORGE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set FLOWFORGE_TEST_DATABASE_URL to run against a dedicated test database",
)


def test_postgres_schema_and_concurrent_inserts():
    database_url = make_url(TEST_DATABASE_URL)
    database_name = (database_url.database or "").lower()
    if database_url.get_backend_name() != "postgresql" or not re.search(
        r"(?:^|[_-])test$", database_name
    ):
        pytest.fail(
            "FLOWFORGE_TEST_DATABASE_URL must point to a PostgreSQL database "
            "whose name ends with a separate '_test' component."
        )

    admin_engine = create_engine(database_url)
    schema = f"flowforge_it_{uuid.uuid4().hex}"
    engine = None
    schema_created = False
    try:
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        schema_created = True

        engine = create_engine(database_url)

        @event.listens_for(engine, "connect")
        def set_isolated_schema(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute(f'SET search_path TO "{schema}"')
            cursor.close()

        Base.metadata.create_all(bind=engine)

        def insert_marker(index: int) -> int:
            session_local = sessionmaker(bind=engine)
            with session_local() as session:
                session.execute(
                    text(
                        "insert into users "
                        "(email, password_hash, email_verified) "
                        "values (:email, :password_hash, false)"
                    ),
                    {
                        "email": f"concurrency-{index}@example.com",
                        "password_hash": "test-only",
                    },
                )
                session.commit()
            return index

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(insert_marker, range(8)))

        assert results == list(range(8))
        with engine.connect() as connection:
            count = connection.scalar(
                text(
                    "select count(*) from users "
                    "where email like 'concurrency-%@example.com'"
                )
            )
        assert count == 8
    finally:
        if engine is not None:
            engine.dispose()
        if schema_created:
            with admin_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()
