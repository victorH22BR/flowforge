"""Memory-bounded JSON streaming for an account's data export."""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chatbot, Conversation, KnowledgeDocument, Message


PAGE_SIZE = 50


def _json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        default=_json_default,
        separators=(",", ":"),
    )


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Unsupported export value: {type(value).__name__}")


def _fetch_page(db: Session, statement) -> list[dict[str, Any]]:
    rows = [dict(row) for row in db.execute(statement).mappings().all()]
    db.rollback()
    return rows


def _stream_documents(db: Session, bot_id: int) -> Iterator[str]:
    cursor = 0
    first = True
    while True:
        rows = _fetch_page(
            db,
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.name,
                KnowledgeDocument.content,
                KnowledgeDocument.created_at,
            )
            .where(KnowledgeDocument.bot_id == bot_id, KnowledgeDocument.id > cursor)
            .order_by(KnowledgeDocument.id)
            .limit(PAGE_SIZE),
        )
        if not rows:
            break
        for row in rows:
            cursor = row["id"]
            if not first:
                yield ","
            first = False
            yield _json(row)


def _stream_messages(db: Session, conversation_id: int) -> Iterator[str]:
    cursor = 0
    first = True
    while True:
        rows = _fetch_page(
            db,
            select(Message.role, Message.content, Message.created_at, Message.id)
            .where(
                Message.conversation_id == conversation_id,
                Message.id > cursor,
            )
            .order_by(Message.id)
            .limit(PAGE_SIZE),
        )
        if not rows:
            break
        for row in rows:
            cursor = row.pop("id")
            if not first:
                yield ","
            first = False
            yield _json(row)


def _stream_conversations(db: Session, bot_id: int) -> Iterator[str]:
    cursor = 0
    first = True
    while True:
        rows = _fetch_page(
            db,
            select(Conversation.id, Conversation.visitor_id, Conversation.created_at)
            .where(Conversation.bot_id == bot_id, Conversation.id > cursor)
            .order_by(Conversation.id)
            .limit(PAGE_SIZE),
        )
        if not rows:
            break
        for row in rows:
            cursor = row["id"]
            if not first:
                yield ","
            first = False
            yield _json(
                {
                    "id": row["id"],
                    "visitor_id": row["visitor_id"],
                    "created_at": row["created_at"],
                }
            )[:-1]
            yield ',"messages":['
            yield from _stream_messages(db, row["id"])
            yield ']}'


def stream_account_export(db: Session, user: dict[str, Any]) -> Iterator[str]:
    """Yield the existing export JSON shape while querying bounded pages."""
    yield '{"user":'
    yield _json(user)
    yield ',"bots":['

    bot_cursor = 0
    first_bot = True
    while True:
        bots = _fetch_page(
            db,
            select(
                Chatbot.id,
                Chatbot.name,
                Chatbot.business_name,
                Chatbot.description,
                Chatbot.instructions,
                Chatbot.welcome_message,
                Chatbot.color,
                Chatbot.allowed_domains,
                Chatbot.created_at,
            )
            .where(Chatbot.owner_id == user["id"], Chatbot.id > bot_cursor)
            .order_by(Chatbot.id)
            .limit(PAGE_SIZE),
        )
        if not bots:
            break
        for bot in bots:
            bot_cursor = bot["id"]
            if not first_bot:
                yield ","
            first_bot = False
            domains = [
                domain.strip()
                for domain in (bot["allowed_domains"] or "").split(",")
                if domain.strip()
            ]
            bot_data = {
                "id": bot["id"],
                "name": bot["name"],
                "business_name": bot["business_name"],
                "description": bot["description"],
                "instructions": bot["instructions"],
                "welcome_message": bot["welcome_message"],
                "color": bot["color"],
                "allowed_domains": domains,
            }
            yield _json(bot_data)[:-1]
            yield ',"documents":['
            yield from _stream_documents(db, bot["id"])
            yield '],"conversations":['
            yield from _stream_conversations(db, bot["id"])
            yield ']}'
    yield ']}'

