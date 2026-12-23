import base64
import binascii
import hashlib
import hmac
import logging
import secrets
import smtplib
from email.message import EmailMessage
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi import Cookie, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SessionLocal, User

bearer = HTTPBearer(auto_error=False)


def optional_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    access_token_cookie: str | None = Cookie(default=None, alias="flowforge_access"),
) -> str | None:
    if credentials:
        return credentials.credentials
    if settings.app_env.lower() == "production":
        return access_token_cookie
    return access_token_cookie


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{binascii.hexlify(salt).decode()}${binascii.hexlify(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_text, digest_text = stored.split("$", 1)
        if len(salt_text) == 32 and len(digest_text) == 64:
            salt = binascii.unhexlify(salt_text)
            expected = binascii.unhexlify(digest_text)
        else:
            salt = base64.b64decode(salt_text, altchars=b"-_", validate=True)
            expected = base64.b64decode(digest_text, altchars=b"-_", validate=True)
    except (ValueError, TypeError, binascii.Error):
        return False
    if not salt or len(expected) != hashlib.sha256().digest_size:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return hmac.compare_digest(candidate, expected)


def create_token(user_id: int, token_version: int = 0) -> str:
    return jwt.encode(
        {
            "sub": str(user_id),
            "ver": token_version,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes),
        },
        settings.secret_key,
        algorithm="HS256",
    )


def create_action_token(
    user_id: int,
    purpose: str,
    minutes: int,
    token_version: int | None = None,
) -> str:
    claims = {
        "sub": str(user_id),
        "purpose": purpose,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes),
    }
    if token_version is not None:
        claims["ver"] = token_version
    return jwt.encode(claims, settings.secret_key, algorithm="HS256")


def _decode_action_claims(token: str, purpose: str) -> dict:
    claims = jwt.decode(
        token,
        settings.secret_key,
        algorithms=["HS256"],
        options={"require": ["exp", "sub", "purpose"]},
    )
    if claims["purpose"] != purpose:
        raise jwt.InvalidTokenError("Purpose mismatch")
    return claims


def decode_action_token(token: str, purpose: str) -> int:
    return int(_decode_action_claims(token, purpose)["sub"])


def decode_action_token_version(token: str, purpose: str) -> tuple[int, int | None]:
    claims = _decode_action_claims(token, purpose)
    version = int(claims["ver"]) if "ver" in claims else None
    return int(claims["sub"]), version


def send_mail(to_email: str, subject: str, body: str) -> bool:
    if not settings.smtp_host:
        return False
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password or "")
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        logging.getLogger("flowforge.mail").error(
            "Email delivery failed (%s)", type(exc).__name__
        )
        return False


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    access_token_cookie: str | None = Cookie(default=None, alias="flowforge_access"),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Autenticação necessária",
        headers={"WWW-Authenticate": "Bearer"},
    )
    token = access_token_cookie
    if credentials:
        token = credentials.credentials
    if not token:
        raise unauthorized
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user = db.get(User, int(claims["sub"]))
        token_version = int(claims.get("ver", 0))
    except (jwt.PyJWTError, TypeError, ValueError, KeyError):
        raise unauthorized from None
    if user is None or token_version != user.token_version:
        raise unauthorized
    return user


def get_optional_user(
    token: str | None = Depends(optional_bearer_token),
    db: Session = Depends(get_db),
) -> User | None:
    if not token:
        return None
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user = db.get(User, int(claims["sub"]))
        if user is None or int(claims.get("ver", 0)) != user.token_version:
            return None
        return user
    except (jwt.PyJWTError, TypeError, ValueError, KeyError):
        return None
