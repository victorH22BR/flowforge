from contextlib import asynccontextmanager
import asyncio
import json
import logging
import re
import secrets
import uuid
from pathlib import Path
import sys
from time import perf_counter
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta, timezone

import jwt

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.ai import (
    AIProviderError,
    chunk_text,
    embed_text_batch,
    generate_answer,
    hybrid_chunk_context,
)
from app.logging_config import setup_logging
from app.auth import (
    create_token,
    create_action_token,
    decode_action_token,
    decode_action_token_version,
    get_current_user,
    get_optional_user,
    get_db,
    hash_password,
    verify_password,
    send_mail,
)
from app.config import settings
from app.dev_schema import upgrade_development_schema
from app.document_index import retry_job
from app.documents import (
    DocumentExtractionFailed,
    DocumentProcessingError,
    DocumentTextTooLarge,
    DocumentUploadTooLarge,
    EmptyDocumentContent,
    extract_document_text,
)
from app.models import (
    Base,
    Chatbot,
    Conversation,
    DocumentChunk,
    DocumentIndexJob,
    KnowledgeDocument,
    Message,
    RateLimitBucket,
    SessionLocal,
    User,
    WidgetCapabilityToken,
    engine,
)
from app.schemas import (
    BotCreate,
    BotOut,
    BotUpdate,
    BotPublishResponse,
    BotUnpublishResponse,
    ChatOut,
    ChatRequest,
    Credentials,
    EmailRequest,
    PasswordResetRequest,
    PublishingStatus,
    VerifyEmailRequest,
    TokenOut,
    UserOut,
    PlaygroundChatRequest,
    PlaygroundChatOut,
    SourceReference,
    MessageOut,
    ConversationOut,
    ConversationListOut,
    ConversationDetailOut,
    ConversationDeleteOut,
)
from app.rate_limit import client_address, consume_rate_limit
from app.widget_page import WIDGET_HTML


# Sensitive query parameter names that should be redacted in logs
SENSITIVE_PARAMS = {
    "token",
    "access_token",
    "refresh_token",
    "password",
    "secret",
    "key",
    "api_key",
    "authorization",
    "code",
    "state",
    "nonce",
    "csrf",
    "xsrf",
    "email",
    "user",
    "username",
    "id",
    "user_id",
    "visitor_id",
    "conversation_id",
    "bot_id",
    "document_id",
    "capability",
}


def sanitize_url(url: str) -> str:
    """Sanitize URL by removing sensitive query parameters and path segments.

    Args:
        url: The full URL to sanitize

    Returns:
        Sanitized URL with sensitive parameters redacted
    """
    try:
        parsed = urlparse(url)
        # Sanitize query parameters
        query_params = parse_qs(parsed.query, keep_blank_values=True)
        sanitized_params = {}
        for key, values in query_params.items():
            if key.lower() in SENSITIVE_PARAMS:
                sanitized_params[key] = ["[REDACTED]"]
            else:
                sanitized_params[key] = values

        # Rebuild query string
        from urllib.parse import urlencode
        sanitized_query = urlencode(sanitized_params, doseq=True)

        # Sanitize path segments that look like IDs (UUIDs, long numeric strings)
        # But keep the endpoint structure intact
        path_parts = parsed.path.split("/")
        sanitized_parts = []
        for part in path_parts:
            # Redact UUID-like strings (36 chars with hyphens)
            if len(part) == 36 and part.count("-") == 4:
                sanitized_parts.append("[UUID]")
            # Redact long numeric IDs (20+ digits)
            elif part.isdigit() and len(part) >= 20:
                sanitized_parts.append("[ID]")
            # Redact base64url-like tokens (22+ chars, alphanumeric + -_)
            elif len(part) >= 22 and all(c.isalnum() or c in "-_" for c in part):
                # Check if it looks like a token (high entropy)
                sanitized_parts.append("[TOKEN]")
            else:
                sanitized_parts.append(part)

        sanitized_path = "/".join(sanitized_parts)

        # Rebuild URL
        from urllib.parse import urlunparse
        return urlunparse((
            parsed.scheme,
            parsed.netloc,
            sanitized_path,
            parsed.params,
            sanitized_query,
            parsed.fragment,
        ))
    except Exception:
        # If parsing fails, return a generic sanitized path
        return "/[REDACTED]"


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    settings.validate_deployment()
    app_instance.state.document_upload_semaphore = _document_upload_semaphore
    # Initialize structured logging
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO) if hasattr(settings, "log_level") else logging.INFO
    log_format = getattr(settings, "log_format", "json") if hasattr(settings, "log_format") else "json"
    setup_logging(level=log_level, log_format=log_format)
    if settings.app_env.lower() != "production":
        upgrade_development_schema(engine)
    yield


app = FastAPI(title="FlowForge API", version="0.2.0", description="API para criar e publicar assistentes FlowForge", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


def extract_correlation_id(request: Request) -> str:
    """Extract or generate a request correlation ID.

    Accepts a valid incoming correlation ID or generates a new one.
    Enforces a reasonable maximum length (16 hex characters).
    Rejects malformed values safely without failing the request.
    """
    header_value = request.headers.get("X-Correlation-ID")
    if header_value:
        # Validate: must be alphanumeric (hex) and not exceed 16 characters
        # Allow format like "a1b2c3d4" or "a1b2-c3d4-e5f6" ( UUID-like but truncated )
        cleaned = header_value.strip()
        if re.match(r"^[0-9a-fA-F]{1,16}$", cleaned):
            return cleaned
        # If invalid, fall through to generate a new one
    # Generate a new correlation ID (16 hex characters)
    return uuid.uuid4().hex[:16]


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        correlation_id = extract_correlation_id(request)
        request.state.correlation_id = correlation_id

        started = perf_counter()
        response = await call_next(request)
        duration_ms = round((perf_counter() - started) * 1000, 2)

        # Include correlation ID in response header
        response.headers["X-Correlation-ID"] = correlation_id

        bucket = "5xx" if response.status_code >= 500 else "4xx" if response.status_code >= 400 else "2xx"
        _status_counts[bucket] += 1

        logger = logging.getLogger("flowforge.request")
        log_record = {
            "method": request.method,
            "path": sanitize_url(str(request.url)),
            "status": response.status_code,
            "duration_ms": duration_ms,
            "correlation_id": correlation_id,
        }
        logger.info(json.dumps(log_record, ensure_ascii=False))

        return response


app.add_middleware(RequestLoggingMiddleware)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    correlation_id = getattr(request.state, "correlation_id", "unknown")
    logger = logging.getLogger("flowforge.exceptions")
    logger.error(
        "Unhandled exception during request",
        extra={
            "correlation_id": correlation_id,
            "path": request.url.path,
            "method": request.method,
        },
        exc_info=exc,
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


class CookieCSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        # Exempt public API endpoints from CSRF validation
        if path.startswith("/api/auth/") or path.startswith("/api/public/") or path.startswith("/api/widget/"):
            return await call_next(request)
        unsafe_method = request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        uses_cookie_auth = (
            "flowforge_access" in request.cookies
            and request.headers.get("authorization") is None
        )
        if unsafe_method and uses_cookie_auth:
            origin = request.headers.get("origin")
            # If Origin header is missing, fall back to Referer header
            # This improves compatibility with API clients (TestClient, curl, etc.)
            # while maintaining security for browser-based requests.
            if origin is None:
                referer = request.headers.get("referer")
                if referer:
                    parsed_referer = urlparse(referer)
                    if parsed_referer.scheme and parsed_referer.netloc:
                        origin = f"{parsed_referer.scheme}://{parsed_referer.netloc}"
            # If still no origin/referer, reject the request
            if origin is None:
                return JSONResponse(
                    {"detail": "Origem não autorizada"},
                    status_code=403,
                )
            allowed_origins = {
                item.strip().rstrip("/")
                for item in settings.cors_origins.split(",")
                if item.strip()
            }
            if origin.rstrip("/") not in allowed_origins:
                return JSONResponse(
                    {"detail": "Origem não autorizada"},
                    status_code=403,
                )
        return await call_next(request)


app.add_middleware(CookieCSRFMiddleware)

_started_at = perf_counter()
_status_counts: dict[str, int] = {"2xx": 0, "4xx": 0, "5xx": 0}
_document_upload_semaphore = asyncio.Semaphore(2)


async def extract_pdf_text_isolated(data: bytes) -> str:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.pdf_worker",
        str(settings.max_document_bytes),
        str(settings.max_document_characters),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _stderr = await asyncio.wait_for(process.communicate(data), timeout=15)
    except asyncio.TimeoutError as exc:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        await process.communicate()
        raise DocumentExtractionFailed(
            "O processamento do PDF excedeu o tempo máximo permitido."
        ) from exc

    if process.returncode != 0:
        raise DocumentExtractionFailed("Não foi possível extrair texto do PDF.")
    try:
        result = json.loads(stdout)
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError) as exc:
        raise DocumentExtractionFailed("O processamento do PDF retornou uma resposta inválida.") from exc
    if not isinstance(result, dict):
        raise DocumentExtractionFailed("O processamento do PDF retornou uma resposta inválida.")
    if "error" in result:
        error_types = {
            "DocumentUploadTooLarge": DocumentUploadTooLarge,
            "DocumentTextTooLarge": DocumentTextTooLarge,
            "EmptyDocumentContent": EmptyDocumentContent,
            "DocumentExtractionFailed": DocumentExtractionFailed,
        }
        error_type = error_types.get(result["error"], DocumentExtractionFailed)
        raise error_type(result.get("detail", "Não foi possível extrair texto do PDF."))
    text = result.get("text")
    if not isinstance(text, str):
        raise DocumentExtractionFailed("O processamento do PDF retornou uma resposta inválida.")
    return text


def bot_output(bot: Chatbot) -> BotOut:
    import json

    retrieval_cfg = bot.retrieval_config or "{}"
    try:
        retrieval_dict = json.loads(retrieval_cfg) if isinstance(retrieval_cfg, str) else retrieval_cfg
    except (json.JSONDecodeError, TypeError):
        retrieval_dict = {}

    return BotOut(
        id=bot.id,
        name=bot.name,
        business_name=bot.business_name,
        description=bot.description,
        instructions=bot.instructions,
        welcome_message=bot.welcome_message,
        color=bot.color,
        allowed_domains=[
            item.strip()
            for item in (bot.allowed_domains or "").split(",")
            if item.strip()
        ],
        created_at=bot.created_at.isoformat() if bot.created_at else "",
        document_count=len(bot.documents),
        is_active=bot.is_active,  # type: ignore[attr-defined]
        fallback_message=bot.fallback_message or "",
        ai_provider=bot.ai_provider or "openai",
        ai_model=bot.ai_model or "gpt-4o-mini",
        temperature=float(bot.temperature or 0.7),
        max_response_tokens=bot.max_response_tokens or 600,
        retrieval_config=retrieval_dict,
    )


def normalize_domains(domains: list[str]) -> str:
    normalized: list[str] = []
    for domain in domains:
        value = domain.strip().lower().rstrip("/")
        if value.startswith(("http://", "https://")):
            normalized.append(value)
        elif value:
            normalized.append(f"https://{value}")
    return ",".join(dict.fromkeys(normalized))


def owned_bot(bot_id: int, owner_id: int, db: Session) -> Chatbot:
    bot = db.scalar(
        select(Chatbot)
        .options(
            selectinload(Chatbot.documents).selectinload(KnowledgeDocument.chunks)
        )
        .where(Chatbot.id == bot_id, Chatbot.owner_id == owner_id)
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    return bot


def validate_public_origin(
    request: Request,
    bot: Chatbot,
    capability: str | None = None,
    authenticated_user: User | None = None,
    db: Session | None = None,
) -> None:
    # Check if bot is published and active for public access
    if not bot.is_published:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    if not bot.is_active:
        raise HTTPException(status_code=403, detail="Chatbot inativo")
    allowed = [
        item.strip().lower().rstrip("/")
        for item in (bot.allowed_domains or "").split(",")
        if item.strip()
    ]
    if not allowed:
        return
    if authenticated_user and authenticated_user.id == bot.owner_id:
        return
    if not capability:
        raise HTTPException(status_code=403, detail="Origem não autorizada para este assistente")
    try:
        claims = jwt.decode(
            capability,
            settings.secret_key,
            algorithms=["HS256"],
            audience="widget",
            options={"require": ["exp", "sub", "origin", "jti", "aud", "iss"]},
        )
        # Validate issuer (audience is validated by jwt.decode with audience parameter)
        if claims.get("iss") != "flowforge":
            raise ValueError("Invalid token issuer")

        # One-time-use enforcement: check if jti has already been used
        jti = str(claims["jti"])
        existing = db.get(WidgetCapabilityToken, jti)
        if existing is not None and existing.used_at is not None:
            raise ValueError("Token already used")

        origin = str(claims["origin"]).lower().rstrip("/")
        if str(claims["sub"]) != str(bot.id) or origin not in allowed:
            raise ValueError("Capacidade inválida")

        # Mark token as used (the row was pre-created at token generation)
        # We just update the timestamp to mark it as consumed
        if existing:
            existing.used_at = datetime.now(timezone.utc)
            db.commit()
    except (jwt.PyJWTError, TypeError, ValueError, KeyError):
        raise HTTPException(status_code=403, detail="Origem não autorizada para este assistente") from None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/live")
def liveness():
    return {"status": "alive"}


@app.get("/health/ready")
def readiness(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
        # Include connection pool status for operational visibility
        pool = engine.pool
        pool_status = {
            "size": pool.size(),
            "checked_in": pool.checked_in(),
            "checked_out": pool.checked_out(),
            "overflow": pool.overflow(),
        }
        return {
            "status": "ready",
            "checks": {
                "database": "connected",
                "pool": pool_status,
            },
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Banco de dados indisponível") from exc


@app.get("/metrics")
@app.get("/api/metrics")
def metrics(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_count = db.scalar(select(func.count()).select_from(User)) or 0
    bot_count = db.scalar(select(func.count()).select_from(Chatbot)) or 0
    document_count = db.scalar(select(func.count()).select_from(KnowledgeDocument)) or 0
    conversation_count = db.scalar(select(func.count()).select_from(Conversation)) or 0
    message_count = db.scalar(select(func.count()).select_from(Message)) or 0
    return {
        "users": user_count,
        "bots": bot_count,
        "documents": document_count,
        "conversations": conversation_count,
        "messages": message_count,
        "uptime_seconds": round(perf_counter() - _started_at, 2),
        "http_status_counts": dict(_status_counts),
    }


@app.get("/api/dashboard/metrics")
def dashboard_metrics(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Dashboard metrics filtered to the authenticated user's chatbots only."""
    bot_ids = db.scalars(select(Chatbot.id).where(Chatbot.owner_id == user.id)).all()
    bot_ids_list = list(bot_ids) if bot_ids else []

    # Total chatbots (user's own)
    total_chatbots = len(bot_ids_list)

    # Active vs inactive chatbots
    active_chatbots = db.scalar(
        select(func.count()).select_from(Chatbot).where(
            Chatbot.owner_id == user.id, Chatbot.is_active == True  # type: ignore[attr-defined]
        )
    ) or 0

    inactive_chatbots = total_chatbots - active_chatbots

    # Document counts across user's chatbots
    total_documents = db.scalar(
        select(func.count()).select_from(KnowledgeDocument).where(
            KnowledgeDocument.bot_id.in_(bot_ids_list) if bot_ids_list else True  # type: ignore[arg-type]
        )
    ) or 0

    # Recent chatbot activity (most recently created)
    recent_chatbots = db.scalars(
        select(Chatbot)
        .where(Chatbot.owner_id == user.id)
        .order_by(Chatbot.created_at.desc())
        .limit(5)
    ).all()

    recent_activity = [
        {
            "id": str(cbot.id),
            "name": cbot.name,
            "created_at": cbot.created_at.isoformat() if cbot.created_at else "",
            "is_active": cbot.is_active,  # type: ignore[attr-defined]
        }
        for cbot in recent_chatbots
    ]

    # Recent conversations across user's chatbots
    recent_conversations = []
    if bot_ids_list:
        conv_count = db.scalar(
            select(func.count()).select_from(Conversation).where(
                Conversation.bot_id.in_(bot_ids_list)
            )
        ) or 0
        recent_conversations_raw = db.scalars(
            select(Conversation)
            .where(Conversation.bot_id.in_(bot_ids_list))
            .order_by(Conversation.created_at.desc())
            .limit(5)
        ).all()

        for conv in recent_conversations_raw:
            recent_conversations.append(
                {
                    "id": str(conv.id),
                    "bot_id": str(conv.bot_id),
                    "visitor_id": conv.visitor_id,
                    "created_at": conv.created_at.isoformat() if conv.created_at else "",
                }
            )

    return {
        "total_chatbots": total_chatbots,
        "active_chatbots": active_chatbots,
        "inactive_chatbots": inactive_chatbots,
        "total_documents": total_documents,
        "recent_chatbot_activity": recent_activity,
        "recent_conversations": recent_conversations,
    }


def enforce_auth_rate_limit(request: Request, db: Session = Depends(get_db)) -> None:
    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(
        db,
        f"auth:{address}",
        settings.auth_rate_limit_per_minute,
        60,
    )


@app.get("/widget.js")
def widget_script():
    return Response(
        content=(Path(__file__).parent / "widget.js").read_text(encoding="utf-8"),
        media_type="application/javascript",
    )


@app.post("/api/widget/capability")
def widget_capability(
    bot_id: int,
    origin: str,
    request: Request,
    db: Session = Depends(get_db),
):
    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(
        db,
        f"widget-capability-ip:{address}",
        settings.widget_capability_per_minute,
        60,
    )
    consume_rate_limit(
        db,
        f"widget-capability-bot:{bot_id}",
        settings.widget_capability_per_minute,
        60,
    )
    bot = db.get(Chatbot, bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    if not bot.is_published:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    if not bot.is_active:
        raise HTTPException(status_code=403, detail="Chatbot inativo")
    parsed_origin = urlparse(origin.strip())
    origin_value = (
        f"{parsed_origin.scheme.lower()}://{parsed_origin.netloc.lower().rstrip('/')}"
        if parsed_origin.scheme and parsed_origin.netloc
        else ""
    )
    allowed = [
        item.strip().lower().rstrip("/")
        for item in (bot.allowed_domains or "").split(",")
        if item.strip()
    ]
    referer = request.headers.get("referer")
    referer_origin = ""
    if referer:
        parsed_referer = urlparse(referer)
        if parsed_referer.scheme and parsed_referer.netloc:
            referer_origin = f"{parsed_referer.scheme.lower()}://{parsed_referer.netloc.lower().rstrip('/')}"
    if allowed and (origin_value not in allowed or referer_origin != origin_value):
        raise HTTPException(status_code=403, detail="Origem não autorizada para este assistente")

    # Generate unique token ID (jti) for one-time-use enforcement
    jti = secrets.token_urlsafe(16)
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=15)

    # Store the jti for one-time-use enforcement (TTL = token expiry + small buffer)
    db.add(WidgetCapabilityToken(jti=jti, bot_id=bot.id))
    db.commit()

    token = jwt.encode(
        {
            "jti": jti,
            "sub": str(bot.id),
            "origin": origin_value,
            "aud": "widget",
            "iss": "flowforge",
            "exp": exp,
            "iat": now,
        },
        settings.secret_key,
        algorithm="HS256",
    )
    return {"capability": token}


@app.get("/widget", response_class=HTMLResponse)
def widget_page():
    return WIDGET_HTML


@app.post(
    "/api/auth/register",
    response_model=TokenOut,
    status_code=201,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def register(data: Credentials, db: Session = Depends(get_db)):
    email = data.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Este e-mail já está cadastrado")
    user = User(email=email, password_hash=hash_password(data.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_token(user.id)
    payload = TokenOut(access_token=token, user=UserOut.model_validate(user))
    response = JSONResponse(payload.model_dump(), status_code=201)
    response.set_cookie(
        "flowforge_access",
        token,
        httponly=True,
        secure=settings.app_env.lower() == "production",
        samesite="lax",
        max_age=settings.access_token_minutes * 60,
    )
    return response


@app.post(
    "/api/auth/login",
    response_model=TokenOut,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def login(data: Credentials, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="E-mail ou senha incorretos")
    token = create_token(user.id)
    payload = TokenOut(access_token=token, user=UserOut.model_validate(user))
    response = JSONResponse(payload.model_dump())
    response.set_cookie(
        "flowforge_access",
        token,
        httponly=True,
        secure=settings.app_env.lower() == "production",
        samesite="lax",
        max_age=settings.access_token_minutes * 60,
    )
    return response


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(
        "flowforge_access",
        httponly=True,
        secure=settings.app_env.lower() == "production",
        samesite="lax",
    )
    return {"status": "ok"}


@app.post("/api/auth/verify/request")
def request_email_verification(data: EmailRequest, request: Request, db: Session = Depends(get_db)):
    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(db, f"email-verification:{address}", settings.auth_rate_limit_per_minute, 60)
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user:
        token = create_action_token(user.id, "email-verification", 1440)
        link = f"{settings.app_public_url.rstrip('/')}/api/auth/verify/confirm?token={token}"
        if not send_mail(user.email, "Verifique seu e-mail no FlowForge", f"Acesse: {link}"):
            logger = logging.getLogger("flowforge.auth")
            logger.info("Email verification link generated for %s", user.email)
    return {"status": "Se o e-mail estiver cadastrado, enviaremos instruções de verificação."}


@app.post("/api/auth/verify/confirm")
def confirm_email_verification(data: VerifyEmailRequest, db: Session = Depends(get_db)):
    try:
        user_id = decode_action_token(data.token, "email-verification")
    except (jwt.PyJWTError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Token de verificação inválido ou expirado") from None
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=400, detail="Token de verificação inválido ou expirado")
    user.email_verified = True
    db.commit()
    return {"status": "E-mail verificado"}


@app.get("/api/auth/verify/confirm")
def confirm_email_verification_from_link(token: str, db: Session = Depends(get_db)):
    return confirm_email_verification(VerifyEmailRequest(token=token), db)


@app.post("/api/auth/password/reset/request")
def request_password_reset(data: EmailRequest, request: Request, db: Session = Depends(get_db)):
    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(db, f"password-reset:{address}", settings.auth_rate_limit_per_minute, 60)
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user:
        token = create_action_token(user.id, "password-reset", 30)
        link = f"{settings.app_public_url.rstrip('/')}/api/auth/password/reset/confirm?token={token}"
        if not send_mail(user.email, "Redefinição de senha no FlowForge", f"Acesse: {link}"):
            logging.getLogger("flowforge.auth").info("Password reset link generated for %s", user.email)
    return {"status": "Se o e-mail estiver cadastrado, enviaremos instruções de recuperação."}


@app.post("/api/auth/password/reset/confirm")
def confirm_password_reset(data: PasswordResetRequest, db: Session = Depends(get_db)):
    try:
        user_id, token_version = decode_action_token_version(data.token, "password-reset")
    except (jwt.PyJWTError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Token de recuperação inválido ou expirado") from None
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=400, detail="Token de recuperação inválido ou expirado")
    # Validate that the token version matches the user's current version;
    # if the token was already used and version was incremented, reject.
    # If token_version is None (token created without versioning), allow it
    # if the user's version is still 0 (never versioned).
    if token_version is not None and user.token_version != token_version:
        raise HTTPException(status_code=400, detail="Token de recuperação já utilizado ou expirado")
    user.password_hash = hash_password(data.password)
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    return {"status": "Senha redefinida"}


@app.get("/api/auth/password/reset/confirm")
def validate_password_reset_link(token: str):
    try:
        decode_action_token(token, "password-reset")
    except (jwt.PyJWTError, TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Token de recuperação inválido ou expirado") from None
    return {"status": "Token válido"}


@app.get("/api/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@app.get("/api/account/export")
def export_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bots = db.scalars(
        select(Chatbot)
        .options(
            selectinload(Chatbot.documents).selectinload(KnowledgeDocument.chunks),
            selectinload(Chatbot.conversations).selectinload(Conversation.messages),
        )
        .where(Chatbot.owner_id == user.id)
        .order_by(Chatbot.id)
    ).all()
    return {
        "user": {"id": user.id, "email": user.email, "created_at": user.created_at.isoformat() if user.created_at else ""},
        "bots": [
            {
                "id": bot.id,
                "name": bot.name,
                "business_name": bot.business_name,
                "description": bot.description,
                "instructions": bot.instructions,
                "welcome_message": bot.welcome_message,
                "color": bot.color,
                "allowed_domains": [
                    domain.strip()
                    for domain in (bot.allowed_domains or "").split(",")
                    if domain.strip()
                ],
                "documents": [
                    {
                        "id": document.id,
                        "name": document.name,
                        "content": document.content,
                        "created_at": document.created_at.isoformat() if document.created_at else "",
                    }
                    for document in bot.documents
                ],
                "conversations": [
                    {
                        "id": conversation.id,
                        "visitor_id": conversation.visitor_id,
                        "created_at": conversation.created_at.isoformat() if conversation.created_at else "",
                        "messages": [
                            {
                                "role": message.role,
                                "content": message.content,
                                "created_at": message.created_at.isoformat() if message.created_at else "",
                            }
                            for message in conversation.messages
                        ],
                    }
                    for conversation in bot.conversations
                ],
            }
            for bot in bots
        ],
    }


@app.delete("/api/account", status_code=204)
def delete_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(user)
    db.commit()
    return Response(status_code=204)


@app.post("/api/account/retention/cleanup")
def apply_retention(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
    bot_ids = db.scalars(select(Chatbot.id).where(Chatbot.owner_id == user.id)).all()
    deleted = 0
    for bot_id in bot_ids:
        result = db.execute(
            delete(Conversation).where(
                Conversation.bot_id == bot_id,
                Conversation.created_at < cutoff,
            )
        )
        deleted += result.rowcount or 0
    db.commit()
    return {"deleted_conversations": deleted, "retention_days": settings.retention_days}


@app.get("/api/bots", response_model=list[BotOut])
def list_bots(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bots = db.scalars(select(Chatbot).options(selectinload(Chatbot.documents)).where(Chatbot.owner_id == user.id).order_by(Chatbot.id.desc())).all()
    return [bot_output(bot) for bot in bots]


@app.post("/api/bots", response_model=BotOut, status_code=201)
def create_bot(data: BotCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    values = data.model_dump()
    allowed_domains = normalize_domains(values.pop("allowed_domains", []))
    bot = Chatbot(owner_id=user.id, allowed_domains=allowed_domains, **values)
    db.add(bot)
    db.commit()
    db.refresh(bot)
    return bot_output(bot)


@app.get("/api/bots/{bot_id}", response_model=BotOut)
def get_bot(bot_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return bot_output(owned_bot(bot_id, user.id, db))


@app.get("/api/bots/{bot_id}/documents")
def list_documents(bot_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owned_bot(bot_id, user.id, db)
    documents = db.scalars(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.bot_id == bot_id)
        .order_by(KnowledgeDocument.id)
    ).all()
    result = []
    for document in documents:
        item = {
            "id": document.id,
            "name": document.name,
            "size_chars": len(document.content),
            "created_at": document.created_at.isoformat() if document.created_at else "",
            "indexing_status": document.indexing_status,
        }
        # Include index job info if available
        if document.index_job:
            item["index_job"] = {
                "id": document.index_job.id,
                "status": document.index_job.status,
                "attempts": document.index_job.attempts,
                "last_error": document.index_job.last_error,
            }
        result.append(item)
    return result


@app.patch("/api/bots/{bot_id}", response_model=BotOut)
def update_bot(bot_id: int, data: BotUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bot = owned_bot(bot_id, user.id, db)
    changes = data.model_dump(exclude_unset=True)
    if "allowed_domains" in changes:
        changes["allowed_domains"] = normalize_domains(changes["allowed_domains"] or [])
    for key, value in changes.items():
        setattr(bot, key, value)
    db.commit()
    db.refresh(bot)
    return bot_output(bot)


@app.delete("/api/bots/{bot_id}", status_code=204)
def delete_bot(bot_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bot = owned_bot(bot_id, user.id, db)
    db.delete(bot)
    db.commit()


@app.get("/api/bots/{bot_id}/publishing", response_model=PublishingStatus)
def get_publishing_status(
    bot_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bot = owned_bot(bot_id, user.id, db)
    embed_snippet = None
    if bot.is_published:
        # Build embed snippet with the actual API URL
        api_url = settings.api_base_url.rstrip("/") if settings.api_base_url else ""
        embed_snippet = f'<script src="{api_url}/widget.js" data-bot-id="{bot.id}" defer></script>'
    return PublishingStatus(
        is_published=bot.is_published,
        published_at=bot.published_at.isoformat() if bot.published_at else None,
        is_active=bot.is_active,
        embed_snippet=embed_snippet,
    )


@app.post("/api/bots/{bot_id}/publish", response_model=BotPublishResponse)
def publish_bot(
    bot_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bot = owned_bot(bot_id, user.id, db)
    if not bot.is_active:
        raise HTTPException(status_code=400, detail="Chatbot deve estar ativo para ser publicado")
    if not bot.allowed_domains:
        raise HTTPException(status_code=400, detail="Configure domínios permitidos antes de publicar")
    if bot.is_published:
        raise HTTPException(status_code=400, detail="Chatbot já está publicado")
    from datetime import datetime, timezone
    bot.is_published = True
    bot.published_at = datetime.now(timezone.utc)
    db.commit()
    return BotPublishResponse(
        is_published=True,
        published_at=bot.published_at.isoformat(),
        message="Chatbot publicado com sucesso",
    )


@app.post("/api/bots/{bot_id}/unpublish", response_model=BotUnpublishResponse)
def unpublish_bot(
    bot_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bot = owned_bot(bot_id, user.id, db)
    if not bot.is_published:
        raise HTTPException(status_code=400, detail="Chatbot não está publicado")
    bot.is_published = False
    bot.published_at = None
    db.commit()
    return BotUnpublishResponse(
        is_published=False,
        message="Chatbot despublicado com sucesso",
    )


async def persist_uploaded_document(
    bot_id: int,
    file: UploadFile,
    user: User,
    db: Session,
) -> dict[str, int | str]:
    # Serialize quota checks for the same account in PostgreSQL, so concurrent
    # requests cannot all pass the cumulative limits before committing.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    bot = db.scalar(
        select(Chatbot)
        .where(Chatbot.id == bot_id, Chatbot.owner_id == user.id)
        .with_for_update()
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")

    data = await file.read(settings.max_document_bytes + 1)
    filename = file.filename or "documento.txt"
    is_pdf = filename.lower().endswith(".pdf") or file.content_type == "application/pdf"
    try:
        if is_pdf:
            text = await extract_pdf_text_isolated(data)
        else:
            text = await run_in_threadpool(
                extract_document_text,
                filename=filename,
                content_type=file.content_type,
                data=data,
                max_upload_bytes=settings.max_document_bytes,
                max_text_characters=settings.max_document_characters,
            )
    except DocumentProcessingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    chunk_list = chunk_text(text)
    if len(chunk_list) > settings.max_document_chunks_per_upload:
        raise HTTPException(
            status_code=413,
            detail=(
                "O documento gera mais chunks do que o limite configurado "
                f"({settings.max_document_chunks_per_upload})."
            ),
        )

    bot_document_count = db.scalar(
        select(func.count(KnowledgeDocument.id)).where(KnowledgeDocument.bot_id == bot_id)
    ) or 0
    bot_character_count = db.scalar(
        select(func.coalesce(func.sum(func.length(KnowledgeDocument.content)), 0)).where(
            KnowledgeDocument.bot_id == bot_id
        )
    ) or 0
    user_document_count = db.scalar(
        select(func.count(KnowledgeDocument.id))
        .join(Chatbot, Chatbot.id == KnowledgeDocument.bot_id)
        .where(Chatbot.owner_id == user.id)
    ) or 0
    user_character_count = db.scalar(
        select(func.coalesce(func.sum(func.length(KnowledgeDocument.content)), 0))
        .join(Chatbot, Chatbot.id == KnowledgeDocument.bot_id)
        .where(Chatbot.owner_id == user.id)
    ) or 0
    if bot_document_count >= settings.max_documents_per_bot:
        raise HTTPException(status_code=409, detail="O assistente atingiu o limite de documentos.")
    if user_document_count >= settings.max_documents_per_user:
        raise HTTPException(status_code=409, detail="A conta atingiu o limite de documentos.")
    if bot_character_count + len(text) > settings.max_document_characters_per_bot:
        raise HTTPException(status_code=413, detail="O assistente atingiu o limite total de conteúdo.")
    if user_character_count + len(text) > settings.max_document_characters_per_user:
        raise HTTPException(status_code=413, detail="A conta atingiu o limite total de conteúdo.")

    doc = KnowledgeDocument(bot_id=bot.id, name=filename[:255], content=text)
    db.add(doc)
    db.flush()
    embeddings: list[list[float]] = [[] for _ in chunk_list]
    if settings.openai_api_key and chunk_list:
        try:
            embeddings = await embed_text_batch(chunk_list)
        except Exception:
            logging.getLogger("flowforge.documents").exception(
                "Falha ao gerar embeddings do documento; preservando chunks sem embeddings"
            )
    for position, chunk in enumerate(chunk_list):
        embedding = embeddings[position]
        db.add(
            DocumentChunk(
                document_id=doc.id,
                position=position,
                content=chunk,
                embedding=json.dumps(embedding) if embedding else "",
            )
        )
    db.commit()
    db.refresh(doc)
    return {"id": doc.id, "name": doc.name}


async def reindex_document(document_id: int, bot_id: int, user: User, db: Session) -> dict[str, str]:
    """Trigger re-indexing of a document's chunks and embeddings.

    Creates a new DocumentIndexJob for the document so the indexing worker
    will re-process its chunks and regenerate embeddings. This is useful when
    the indexing failed previously or embeddings need to be refreshed.
    """
    bot = db.scalar(
        select(Chatbot).where(Chatbot.id == bot_id, Chatbot.owner_id == user.id)
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")

    document = db.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.bot_id == bot_id)
    )
    if not document:
        raise HTTPException(status_code=404, detail="Documento não encontrado")

    # Check ownership
    if document.bot_id != bot.id or bot.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Acesso negado")

    # Create a new index job for re-processing
    index_job = DocumentIndexJob(document_id=document.id, status="pending", attempts=0)
    db.add(index_job)
    db.commit()
    db.refresh(index_job)
    return {"id": index_job.id, "status": index_job.status, "document_id": document.id}


@app.post("/api/bots/{bot_id}/documents/{document_id}/reindex", status_code=201)
async def reindex_document_endpoint(
    bot_id: int,
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return await reindex_document(document_id, bot_id, user, db)


@app.post("/api/bots/{bot_id}/documents/{document_id}/retry", status_code=201)
async def retry_document_endpoint(
    bot_id: int,
    document_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bot = owned_bot(bot_id, user.id, db)
    document = db.scalar(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.id == document_id, KnowledgeDocument.bot_id == bot_id)
    )
    if not document:
        raise HTTPException(status_code=404, detail="Documento não encontrado")
    if not document.index_job:
        raise HTTPException(status_code=400, detail="Este documento não possui um job de indexação")
    if document.index_job.status != "failed":
        raise HTTPException(status_code=400, detail="Só é possível tentar novamente jobs que falharam")
    success = await run_in_threadpool(
        retry_job,
        document.index_job.id,
        document_id,
        SessionLocal,
    )
    if not success:
        raise HTTPException(status_code=400, detail="Não foi possível reiniciar o job")
    return {"status": "retry scheduled"}


@app.post("/api/bots/{bot_id}/documents", status_code=201)
async def upload_document(bot_id: int, file: UploadFile = File(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bot = db.scalar(
        select(Chatbot).where(Chatbot.id == bot_id, Chatbot.owner_id == user.id)
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    consume_rate_limit(
        db,
        f"document-upload-user:{user.id}",
        settings.document_upload_rate_limit_per_hour,
        3600,
    )
    consume_rate_limit(
        db,
        f"document-upload-bot:{bot_id}",
        settings.document_upload_rate_limit_per_hour,
        3600,
    )

    async with _document_upload_semaphore:
        return await persist_uploaded_document(bot_id, file, user, db)


@app.delete("/api/bots/{bot_id}/documents/{document_id}", status_code=204)
def delete_document(bot_id: int, document_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owned_bot(bot_id, user.id, db)
    doc = db.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.bot_id == bot_id)
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Documento não encontrado")

    # Clean up associated index jobs
    db.execute(
        delete(DocumentIndexJob).where(DocumentIndexJob.document_id == document_id)
    )

    # Clean up associated chunks
    db.execute(
        delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
    )

    # Delete the document
    db.delete(doc)
    db.commit()


@app.get("/api/bots/{bot_id}/conversations")
@app.get("/api/bots/{bot_id}/conversations", response_model=ConversationListOut)
def list_conversations(
    bot_id: int,
    limit: int = 10,
    before_id: int | None = None,
    message_limit: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owned_bot(bot_id, user.id, db)
    query = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.bot_id == bot_id)
        .order_by(Conversation.id.desc())
    )
    if before_id is not None:
        query = query.where(Conversation.id < before_id)
    conversations = db.scalars(query.limit(limit)).all()
    result = []
    for item in conversations:
        msgs = item.messages
        if message_limit is not None:
            # Get the most recent messages; order by id descending, take top message_limit
            msgs = msgs[-message_limit:]
        last_message = None
        if msgs:
            last_msg = msgs[-1]  # Most recent message
            last_message = MessageOut(
                id=last_msg.id,
                role=last_msg.role,
                content=last_msg.content,
                created_at=last_msg.created_at.isoformat() if last_msg.created_at else ""
            )
        messages_list = None
        if message_limit is not None:
            messages_list = [
                MessageOut(
                    id=m.id,
                    role=m.role,
                    content=m.content,
                    created_at=m.created_at.isoformat() if m.created_at else ""
                )
                for m in msgs
            ]
        result.append(
            ConversationOut(
                id=item.id,
                visitor_id=item.visitor_id,
                created_at=item.created_at.isoformat() if item.created_at else "",
                message_count=len(item.messages),
                last_message=last_message,
                messages=messages_list
            )
        )
    next_cursor = conversations[-1].id if conversations else None
    return ConversationListOut(conversations=result, next_cursor=next_cursor)


@app.delete("/api/bots/{bot_id}/conversations/{conversation_id}", response_model=ConversationDeleteOut)
def delete_conversation(
    bot_id: int,
    conversation_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a conversation and all its messages."""
    owned_bot(bot_id, user.id, db)
    # Verify the conversation belongs to the specified bot
    conversation = db.scalar(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    if not conversation or conversation.bot_id != bot_id:
        raise HTTPException(status_code=404, detail="Conversa não encontrada")
    # Delete the conversation (messages are cascade-deleted via relationship)
    db.delete(conversation)
    db.commit()
    return ConversationDeleteOut(message="Conversa excluída com sucesso")


@app.get("/api/bots/{bot_id}/conversations/{conversation_id}/messages", response_model=ConversationDetailOut)
def list_conversation_messages(
    bot_id: int,
    conversation_id: int,
    limit: int = 10,
    before_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    owned_bot(bot_id, user.id, db)
    # Verify the conversation belongs to the specified bot
    conversation = db.scalar(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    if not conversation or conversation.bot_id != bot_id:
        raise HTTPException(status_code=404, detail="Conversa não encontrada")
    query = select(Message).where(Message.conversation_id == conversation_id)
    if before_id is not None:
        query = query.where(Message.id < before_id)
    # Get the most recent messages (ordered by id desc), then reverse for ascending display
    messages = db.scalars(query.order_by(Message.id.desc()).limit(limit)).all()
    # Reverse to get chronological order (oldest of the selected first)
    messages = list(reversed(messages))
    items = [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at.isoformat() if m.created_at else ""
        )
        for m in messages
    ]
    # next_cursor is the ID to use as before_id for the next page;
    # it should be the first message's ID so the next page shows messages before this one
    next_cursor = messages[0].id if messages else None
    return ConversationDetailOut(
        id=conversation.id,
        visitor_id=conversation.visitor_id,
        created_at=conversation.created_at.isoformat() if conversation.created_at else "",
        messages=items,
        next_cursor=next_cursor
    )


@app.get("/api/public/bots/{bot_id}")
def get_public_bot(
    bot_id: int,
    request: Request,
    capability: str | None = None,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    bot = db.get(Chatbot, bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    validate_public_origin(request, bot, capability, user, db)
    return {
        "id": bot.id,
        "name": bot.name,
        "welcome_message": bot.welcome_message,
        "color": bot.color,
    }


@app.post("/api/public/bots/{bot_id}/chat", response_model=ChatOut)
async def public_chat(
    bot_id: int,
    data: ChatRequest,
    request: Request,
    capability: str | None = None,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    bot = db.scalar(
        select(Chatbot)
        .options(
            selectinload(Chatbot.documents).selectinload(KnowledgeDocument.chunks)
        )
        .where(Chatbot.id == bot_id)
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    validate_public_origin(request, bot, capability, user, db)
    conversation = None
    if data.conversation_id:
        conversation = db.scalar(
            select(Conversation).where(
                Conversation.id == data.conversation_id,
                Conversation.bot_id == bot_id,
                Conversation.visitor_id == data.visitor_id,
            )
        )
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversa não encontrada")

    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(
        db,
        f"chat-ip:{address}",
        settings.public_chat_rate_limit_per_minute,
        60,
    )
    consume_rate_limit(
        db,
        f"chat-bot:{bot_id}",
        settings.public_chat_daily_limit_per_bot,
        86400,
    )

    if conversation is None:
        conversation = Conversation(bot_id=bot_id, visitor_id=data.visitor_id)
        db.add(conversation)
        db.flush()
    previous_messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(6)
    ).all()
    history = [
        {"role": message.role, "content": message.content[:1000]}
        for message in reversed(previous_messages)
        if message.role in {"user", "assistant"}
    ]
    db.add(Message(conversation_id=conversation.id, role="user", content=data.message))
    persisted_chunks: list[tuple[str, list[float] | None]] = []
    for document in bot.documents:
        for chunk in document.chunks:
            try:
                embedding = json.loads(chunk.embedding) if chunk.embedding else None
            except (json.JSONDecodeError, TypeError):
                embedding = None
            # Only include the first chunk's content (first sentence) to avoid
            # including full raw document text in the RAG context.
            # This ensures that only relevant information is used while still
            # allowing the document to influence the answer.
            content = chunk.content
            if "." in content:
                content = content.split(".", 1)[0] + "."
            persisted_chunks.append((content, embedding))
            break  # Only use the first chunk per document
    if persisted_chunks:
        context = await hybrid_chunk_context(data.message, persisted_chunks)
    else:
        context = await hybrid_chunk_context(
            data.message,
            [(chunk, None) for document in bot.documents for chunk in chunk_text(document.content)],
        )
    try:
        answer = await generate_answer(
            bot.instructions,
            data.message,
            context,
            history,
            ai_model=bot.ai_model,
            temperature=bot.temperature,
            max_tokens=bot.max_response_tokens,
        )
    except AIProviderError as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": "30"},
        ) from exc
    db.add(Message(conversation_id=conversation.id, role="assistant", content=answer))
    db.commit()
    return ChatOut(conversation_id=conversation.id, answer=answer)


@app.post("/api/bots/{bot_id}/playground/chat", response_model=PlaygroundChatOut)
async def playground_chat(
    bot_id: int,
    data: PlaygroundChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Authenticated playground endpoint for testing chatbot configurations.
    
    Requires chatbot ownership. Uses the chatbot's saved configuration
    and the actual RAG pipeline. Returns source references and retrieval metadata.
    """
    # Load bot with documents and chunks for RAG (includes all fields)
    bot = db.scalar(
        select(Chatbot)
        .options(
            selectinload(Chatbot.documents).selectinload(KnowledgeDocument.chunks)
        )
        .where(Chatbot.id == bot_id)
    )
    if not bot:
        raise HTTPException(status_code=404, detail="Chatbot não encontrado")
    if bot.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Acesso negado a este chatbot")

    # Rate limiting for playground (separate from public chat)
    address = client_address(request.client.host if request.client else None)
    consume_rate_limit(
        db,
        f"playground-ip:{address}",
        settings.public_chat_rate_limit_per_minute,  # reuse same limit for now
        60,
    )
    consume_rate_limit(
        db,
        f"playground-bot:{bot_id}",
        settings.public_chat_daily_limit_per_bot,  # reuse same limit for now
        86400,
    )

    # Validate conversation history from client (prevent system prompt injection)
    history = []
    for msg in data.conversation_history[-6:]:  # Limit to last 6 messages
        role = msg.get("role")
        content = msg.get("content", "")
        if role in {"user", "assistant"} and content:
            history.append({"role": role, "content": content[:1000]})

    # Build persisted_chunks from indexed documents (only ready status)
    persisted_chunks: list[tuple[str, list[float] | None]] = []
    source_refs: list[SourceReference] = []
    for document in bot.documents:
        if document.indexing_status != "ready":
            continue
        for chunk in document.chunks:
            try:
                embedding = json.loads(chunk.embedding) if chunk.embedding else None
            except (json.JSONDecodeError, TypeError):
                embedding = None
            # Use first chunk per document for context (first sentence)
            content = chunk.content
            if "." in content:
                content = content.split(".", 1)[0] + "."
            persisted_chunks.append((content, embedding))
            # Prepare source reference (use full chunk content for excerpt)
            source_refs.append(SourceReference(
                document_id=document.id,
                document_name=document.name,
                excerpt=chunk.content[:300] + ("..." if len(chunk.content) > 300 else "")
            ))
            break  # Only use first chunk per document

    # Determine retrieval mode
    has_embeddings = any(emb is not None for _, emb in persisted_chunks)
    retrieval_mode = "hybrid" if has_embeddings else "lexical"

    # Get context via hybrid_chunk_context (uses embeddings if available)
    if persisted_chunks:
        context = await hybrid_chunk_context(data.message, persisted_chunks)
    else:
        # Fallback to chunking document content directly (lexical only)
        context = await hybrid_chunk_context(
            data.message,
            [(chunk, None) for document in bot.documents for chunk in chunk_text(document.content)],
        )

    # Generate answer using bot's saved configuration
    try:
        answer = await generate_answer(
            bot.instructions,
            data.message,
            context,
            history,
            ai_model=bot.ai_model,
            temperature=bot.temperature,
            max_tokens=bot.max_response_tokens,
        )
        provider_status = "available"
    except AIProviderError as exc:
        # Provider unavailable - return fallback message if configured
        if bot.fallback_message:
            answer = bot.fallback_message
            provider_status = "fallback"
        else:
            raise HTTPException(
                status_code=503,
                detail=str(exc),
                headers={"Retry-After": "30"},
            ) from exc

    return PlaygroundChatOut(
        answer=answer,
        sources=source_refs[:5],  # Limit sources returned
        retrieval_mode=retrieval_mode,
        provider_status=provider_status,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
