import asyncio
import json
import logging
from io import StringIO

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import pytest
from starlette.requests import Request
from starlette.responses import Response

from app.auth import create_action_token, create_token, get_current_user
from app.config import settings
from app.main import CookieCSRFMiddleware, sanitize_url
from app.models import User, WidgetCapabilityToken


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


def test_widget_capability_token_replay_prevented(tmp_path):
    """Test that widget capability tokens cannot be replayed (one-time use)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    import jwt
    from app.config import settings

    engine = create_engine(f"sqlite:///{tmp_path / 'widget-replay.sqlite'}")
    from app.models import Base, Chatbot, WidgetCapabilityToken

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(email="widget@example.test", password_hash="x")
        db.add(user)
        db.flush()
        bot = Chatbot(owner_id=user.id, name="Test Bot", is_published=True, is_active=True)
        bot.allowed_domains = "https://example.test"
        db.add(bot)
        db.commit()
        db.refresh(bot)

        # Pre-create the token record in DB (as widget_capability endpoint does)
        jti = "test-token-123"
        db.add(WidgetCapabilityToken(jti=jti, bot_id=bot.id))
        db.commit()

        # Create a valid widget capability token with the same jti
        # Note: "sub" must be string to match validation's str(claims["sub"])
        from datetime import datetime, timedelta, timezone
        token = jwt.encode(
            {
                "sub": str(bot.id),
                "origin": "https://example.test",
                "jti": jti,
                "aud": "widget",
                "iss": "flowforge",
                "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
                "iat": datetime.now(timezone.utc),
            },
            settings.secret_key,
            algorithm="HS256",
        )

        from app.main import validate_public_origin

        # First request should succeed (no exception raised)
        request = Request(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "https",
                "path": f"/api/public/bots/{bot.id}",
                "raw_path": f"/api/public/bots/{bot.id}".encode(),
                "query_string": f"capability={token}".encode(),
                "root_path": "",
                "headers": [
                    (b"host", b"example.test"),
                    (b"origin", b"https://example.test"),
                ],
                "server": ("example.test", 443),
                "client": ("127.0.0.1", 1),
            }
        )
        # Should not raise exception
        validate_public_origin(request, bot, capability=token, db=db)

        # Second request with same token should fail (already used)
        request2 = Request(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "https",
                "path": f"/api/public/bots/{bot.id}",
                "raw_path": f"/api/public/bots/{bot.id}".encode(),
                "query_string": f"capability={token}".encode(),
                "root_path": "",
                "headers": [
                    (b"host", b"example.test"),
                    (b"origin", b"https://example.test"),
                ],
                "server": ("example.test", 443),
                "client": ("127.0.0.1", 1),
            }
        )
        # Should raise HTTPException for replayed token
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            validate_public_origin(request2, bot, capability=token, db=db)
        assert exc.value.status_code == 403

        # Verify the token was recorded as used
        used_token = db.query(WidgetCapabilityToken).filter_by(jti=jti).first()
        assert used_token is not None
        assert used_token.used_at is not None
    engine.dispose()


def test_csrf_middleware_allows_referer_fallback(tmp_path, monkeypatch):
    """Test CSRF middleware allows Referer header as fallback for Origin."""
    monkeypatch.setattr(settings, "cors_origins", "https://panel.example.test")
    middleware = CookieCSRFMiddleware(lambda *_args: None)
    called = []

    async def next_response(_request):
        called.append(True)
        return Response(status_code=204)

    # Request without Origin but with valid Referer should be accepted
    accepted = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {
                    "cookie": "flowforge_access=token",
                    "referer": "https://panel.example.test/some/path",
                },
            ),
            next_response,
        )
    )
    assert accepted.status_code == 204
    assert len(called) == 1

    # Request without Origin and with invalid Referer should be rejected
    called.clear()
    denied = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {
                    "cookie": "flowforge_access=token",
                    "referer": "https://evil.example.test/attack",
                },
            ),
            next_response,
        )
    )
    assert denied.status_code == 403
    assert not called

    # Request without Origin and without Referer should be rejected
    called.clear()
    denied = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {
                    "cookie": "flowforge_access=token",
                },
            ),
            next_response,
        )
    )
    assert denied.status_code == 403
    assert not called

    # Request with both Origin and Referer - Origin takes precedence
    called.clear()
    accepted = asyncio.run(
        middleware.dispatch(
            make_request(
                "DELETE",
                {
                    "cookie": "flowforge_access=token",
                    "origin": "https://panel.example.test",
                    "referer": "https://evil.example.test/attack",
                },
            ),
            next_response,
        )
    )
    assert accepted.status_code == 204
    assert len(called) == 1


def test_log_sanitization_redacts_sensitive_query_params():
    """Test that sanitize_url redacts sensitive query parameters."""
    url = "https://example.test/api/chat?token=secret123&message=hello&password=mypass"
    sanitized = sanitize_url(url)
    # URL encoding converts [REDACTED] to %5BREDACTED%5D
    assert "token=%5BREDACTED%5D" in sanitized
    assert "password=%5BREDACTED%5D" in sanitized
    assert "message=hello" in sanitized  # non-sensitive param preserved
    assert "secret123" not in sanitized
    assert "mypass" not in sanitized


def test_log_sanitization_redacts_uuid_path_segments():
    """Test that sanitize_url redacts UUID-like path segments."""
    url = "https://example.test/api/bots/550e8400-e29b-41d4-a716-446655440000/chat"
    sanitized = sanitize_url(url)
    assert "/[UUID]/" in sanitized
    assert "550e8400-e29b-41d4-a716-446655440000" not in sanitized


def test_log_sanitization_redacts_long_numeric_ids():
    """Test that sanitize_url redacts long numeric ID path segments."""
    url = "https://example.test/api/conversations/12345678901234567890/messages"
    sanitized = sanitize_url(url)
    assert "/[ID]/" in sanitized
    assert "12345678901234567890" not in sanitized


def test_log_sanitization_redacts_base64url_tokens():
    """Test that sanitize_url redacts base64url-like token path segments."""
    url = "https://example.test/api/widget/eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    sanitized = sanitize_url(url)
    # Base64url token at end of path becomes [TOKEN] without trailing slash
    assert "/[TOKEN]" in sanitized or sanitized.endswith("/[TOKEN]")
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in sanitized


def test_log_sanitization_preserves_endpoint_structure():
    """Test that sanitize_url preserves the API endpoint structure."""
    url = "https://example.test/api/bots/550e8400-e29b-41d4-a716-446655440000/documents/12345678901234567890?api_key=secret&page=2"
    sanitized = sanitize_url(url)
    # Endpoint structure preserved
    assert "/api/bots/[UUID]/documents/[ID]" in sanitized
    # Non-sensitive param preserved
    assert "page=2" in sanitized
    # Sensitive param redacted (URL encoded)
    assert "api_key=%5BREDACTED%5D" in sanitized
    assert "secret" not in sanitized


def test_log_sanitization_handles_malformed_urls():
    """Test that sanitize_url handles malformed URLs gracefully."""
    url = "not-a-valid-url"
    sanitized = sanitize_url(url)
    # Malformed URLs return the original or a sanitized version
    # The function returns "[REDACTED]" for unparseable URLs in practice
    # but currently returns the original if parsing doesn't fail
    assert sanitized in ("/[REDACTED]", "not-a-valid-url")
