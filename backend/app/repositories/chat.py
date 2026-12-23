"""Synchronous persistence operations used by the async chat orchestration."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chatbot, Conversation, Message
from app.repositories.chunk_search import search_chunk_candidates


class ChatbotNotFound(Exception):
    pass


class ConversationNotFound(Exception):
    pass


@dataclass(frozen=True)
class PublicBotAccess:
    id: int
    owner_id: int
    instructions: str
    allowed_domains: str


@dataclass(frozen=True)
class ChatSnapshot:
    conversation_id: int | None
    history: list[dict[str, str]]
    chunks: list[tuple[str, list[float] | None]]


def load_public_bot_access(db: Session, bot_id: int) -> PublicBotAccess:
    try:
        bot = db.get(Chatbot, bot_id)
        if bot is None:
            raise ChatbotNotFound
        return PublicBotAccess(
            id=bot.id,
            owner_id=bot.owner_id,
            instructions=bot.instructions,
            allowed_domains=bot.allowed_domains or "",
        )
    finally:
        db.rollback()


def load_chat_snapshot(
    db: Session,
    bot_id: int,
    visitor_id: str,
    conversation_id: int | None,
    question: str,
) -> ChatSnapshot:
    try:
        if conversation_id is not None:
            conversation_exists = db.scalar(
                select(Conversation.id).where(
                    Conversation.id == conversation_id,
                    Conversation.bot_id == bot_id,
                    Conversation.visitor_id == visitor_id,
                )
            )
            if conversation_exists is None:
                raise ConversationNotFound

        history: list[dict[str, str]] = []
        if conversation_id is not None:
            messages = db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id.desc())
                .limit(6)
            ).all()
            history = [
                {"role": message.role, "content": message.content[:1000]}
                for message in reversed(messages)
                if message.role in {"user", "assistant"}
            ]

        chunks = search_chunk_candidates(db, bot_id, question)
        return ChatSnapshot(conversation_id, history, chunks)
    finally:
        db.rollback()


def save_chat_exchange(
    db: Session,
    bot_id: int,
    visitor_id: str,
    conversation_id: int | None,
    question: str,
    answer: str,
) -> int:
    try:
        if db.get(Chatbot, bot_id) is None:
            raise ChatbotNotFound

        conversation = None
        if conversation_id is not None:
            conversation = db.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.bot_id == bot_id,
                    Conversation.visitor_id == visitor_id,
                )
            )
            if conversation is None:
                raise ConversationNotFound
        else:
            conversation = Conversation(bot_id=bot_id, visitor_id=visitor_id)
            db.add(conversation)
            db.flush()

        db.add_all(
            [
                Message(conversation_id=conversation.id, role="user", content=question),
                Message(conversation_id=conversation.id, role="assistant", content=answer),
            ]
        )
        db.commit()
        return conversation.id
    except Exception:
        db.rollback()
        raise

