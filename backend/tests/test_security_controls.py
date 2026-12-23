import asyncio

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.auth import create_action_token, create_token, get_current_user
from app.config import settings
from app.main import CookieCSRFMiddleware
from app.models import User


def make_request(method, headers):
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": "/api/account",
            "raw_path": b"/api/account",
            "query_string": b"",
            "root_path": "",
            "headers": [(key.encode(), value.encode()) for key, value in headers.items()],
            "server": ("testserver", 443),
            "client": ("127.0.0.1", 1),
        }
    )


def test_cookie_mutations_require_allowed_origin_but_bearer_remains_compatible(monkeypatch):
    monkeypatch.setattr(settings, "cors_origins", "https://panel.example.test")
    middleware = CookieCSRFMiddleware(lambda *_args: None)
    called = []

    async def next_response(_request):
        called.append(True)
        return Response(status_code=204)

    denied = asyncio.run(
        middleware.dispatch(
            make_request("DELETE", {"cookie": "flowforge_access=token"}),
            next_response,
        )
    )
    assert denied.status_code == 403
    assert not called

    accepted = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {
                    "cookie": "flowforge_access=token",
                    "origin": "https://panel.example.test",
                },
            ),
            next_response,
        )
    )
    bearer_accepted = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {"authorization": "Bearer token", "origin": "https://other.test"},
            ),
            next_response,
        )
    )
    assert accepted.status_code == 204
    assert bearer_accepted.status_code == 204
    assert len(called) == 2


def test_password_reset_token_version_revokes_old_access_tokens(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.main import confirm_password_reset
    from app.schemas import PasswordResetRequest

    engine = create_engine(f"sqlite:///{tmp_path / 'token-test.sqlite'}")
    from app.models import Base

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(email="token@example.test", password_hash="x")
        db.add(user)
        db.commit()
        token = create_token(user.id, user.token_version)
        reset_token = create_action_token(
            user.id,
            "password-reset",
            30,
            token_version=user.token_version,
        )
        request = PasswordResetRequest(token=reset_token, password="new-password-123")
        assert confirm_password_reset(request, db) == {"status": "Senha redefinida"}
        with pytest.raises(HTTPException) as stale_reset:
            confirm_password_reset(request, db)
        assert stale_reset.value.status_code == 400

        with pytest.raises(HTTPException) as revoked_access:
            get_current_user(
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
                None,
                db,
            )
        assert revoked_access.value.status_code == 401
    engine.dispose()


def test_cookie_authentication_works_in_development_and_production(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(f"sqlite:///{tmp_path / 'cookie-auth.sqlite'}")
    from app.models import Base

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(email="cookie@example.test", password_hash="x")
        db.add(user)
        db.commit()
        token = create_token(user.id, user.token_version)
        for environment in ("development", "production"):
            monkeypatch.setattr(settings, "app_env", environment)
            assert get_current_user(None, token, db).id == user.id
    engine.dispose()


def test_account_deletion_cascades_without_loading_related_rows(tmp_path):
    from sqlalchemy import create_engine, event, func, select
    from sqlalchemy.orm import Session

    from app.main import delete_account
    from app.models import (
        Base,
        Chatbot,
        Conversation,
        DocumentChunk,
        DocumentIndexJob,
        KnowledgeDocument,
        Message,
    )

    engine = create_engine(f"sqlite:///{tmp_path / 'account-cascade.sqlite'}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        user = User(email="delete@example.test", password_hash="x")
        db.add(user)
        db.flush()
        bot = Chatbot(owner_id=user.id, name="bot")
        db.add(bot)
        db.flush()
        document = KnowledgeDocument(
            bot_id=bot.id,
            name="doc",
            content="content",
            indexing_status="pending",
        )
        conversation = Conversation(bot_id=bot.id, visitor_id="visitor")
        db.add_all([document, conversation])
        db.flush()
        db.add_all(
            [
                DocumentChunk(document_id=document.id, position=0, content="content"),
                DocumentIndexJob(document_id=document.id, status="pending", attempts=0),
                Message(conversation_id=conversation.id, role="user", content="hello"),
            ]
        )
        db.commit()

        assert delete_account(user, db).status_code == 204
        for model in (User, Chatbot, KnowledgeDocument, DocumentChunk, DocumentIndexJob, Conversation, Message):
            assert db.scalar(select(func.count()).select_from(model)) == 0
    engine.dispose()


def test_development_lifespan_creates_schema_and_stops_cleanly(tmp_path, monkeypatch):
    import asyncio

    from sqlalchemy import create_engine

    from app import main
    from app.config import settings

    engine = create_engine(f"sqlite:///{tmp_path / 'lifespan-test.sqlite'}")
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "openai_api_key", None)

    async def enter_and_exit():
        async with main.lifespan(main.app):
            assert hasattr(main.app.state, "document_upload_semaphore")
            with engine.connect() as connection:
                assert connection.exec_driver_sql(
                    "SELECT 1 FROM sqlite_master WHERE name='document_chunks_fts'"
                ).scalar_one() == 1

    asyncio.run(enter_and_exit())
    engine.dispose()
