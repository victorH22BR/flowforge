"""Conversation retention with explicit message cleanup for all supported DBs."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Chatbot, Conversation, Message, SessionLocal


logger = logging.getLogger("flowforge.retention")


def cleanup_expired_conversations(
    db: Session,
    cutoff: datetime,
    owner_id: int | None = None,
) -> int:
    expired = select(Conversation.id).join(
        Chatbot, Chatbot.id == Conversation.bot_id
    ).where(Conversation.created_at < cutoff)
    if owner_id is not None:
        expired = expired.where(Chatbot.owner_id == owner_id)

    try:
        db.execute(delete(Message).where(Message.conversation_id.in_(expired)))
        deleted = db.execute(
            delete(Conversation).where(Conversation.id.in_(expired))
        ).rowcount or 0
        db.commit()
        return deleted
    except Exception:
        db.rollback()
        raise


def cleanup_expired_globally() -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
    with SessionLocal() as db:
        return cleanup_expired_conversations(db, cutoff)


async def retention_worker(stop: asyncio.Event) -> None:
    """Run idempotent cleanup using the application database, without a new service."""
    while not stop.is_set():
        try:
            await run_in_threadpool(cleanup_expired_globally)
        except Exception:
            logger.exception("Scheduled conversation retention failed")
        try:
            await asyncio.wait_for(
                stop.wait(),
                timeout=settings.retention_cleanup_interval_seconds,
            )
        except TimeoutError:
            pass

