"""Async chat orchestration around short synchronous persistence operations."""

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.ai import generate_answer, hybrid_chunk_context
from app.repositories.chat import (
    ChatSnapshot,
    PublicBotAccess,
    load_chat_snapshot,
    save_chat_exchange,
)
from app.schemas import ChatOut


async def answer_public_chat(
    db: Session,
    bot: PublicBotAccess,
    visitor_id: str,
    conversation_id: int | None,
    question: str,
) -> ChatOut:
    snapshot: ChatSnapshot = await run_in_threadpool(
        load_chat_snapshot,
        db,
        bot.id,
        visitor_id,
        conversation_id,
        question,
    )
    context = await hybrid_chunk_context(question, snapshot.chunks)
    answer = await generate_answer(
        bot.instructions,
        question,
        context,
        snapshot.history,
    )
    saved_conversation_id = await run_in_threadpool(
        save_chat_exchange,
        db,
        bot.id,
        visitor_id,
        conversation_id,
        question,
        answer,
    )
    return ChatOut(conversation_id=saved_conversation_id, answer=answer)

