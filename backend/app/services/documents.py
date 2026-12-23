"""Document persistence and quota rules, independent of HTTP and file parsing."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import chunk_text
from app.config import settings
from app.models import (
    Chatbot,
    DocumentChunk,
    DocumentIndexJob,
    KnowledgeDocument,
    User,
)


class DocumentUploadError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def verify_upload_owner(db: Session, bot_id: int, owner_id: int) -> bool:
    try:
        return db.scalar(
            select(Chatbot.id).where(
                Chatbot.id == bot_id,
                Chatbot.owner_id == owner_id,
            )
        ) is not None
    finally:
        db.rollback()


def store_uploaded_document(
    db: Session,
    bot_id: int,
    owner_id: int,
    filename: str,
    text: str,
) -> dict[str, int | str]:
    """Recheck quotas and persist in one short transaction after all I/O."""
    try:
        db.scalar(select(User.id).where(User.id == owner_id).with_for_update())
        bot = db.scalar(
            select(Chatbot)
            .where(Chatbot.id == bot_id, Chatbot.owner_id == owner_id)
            .with_for_update()
        )
        if bot is None:
            raise DocumentUploadError(404, "Chatbot não encontrado")

        chunk_list = chunk_text(text)
        if len(chunk_list) > settings.max_document_chunks_per_upload:
            raise DocumentUploadError(
                413,
                "O documento gera mais chunks do que o limite configurado "
                f"({settings.max_document_chunks_per_upload})."
            )

        bot_document_count = db.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.bot_id == bot_id
            )
        ) or 0
        bot_character_count = db.scalar(
            select(func.coalesce(func.sum(func.length(KnowledgeDocument.content)), 0)).where(
                KnowledgeDocument.bot_id == bot_id
            )
        ) or 0
        user_document_count = db.scalar(
            select(func.count(KnowledgeDocument.id))
            .join(Chatbot, Chatbot.id == KnowledgeDocument.bot_id)
            .where(Chatbot.owner_id == owner_id)
        ) or 0
        user_character_count = db.scalar(
            select(func.coalesce(func.sum(func.length(KnowledgeDocument.content)), 0))
            .join(Chatbot, Chatbot.id == KnowledgeDocument.bot_id)
            .where(Chatbot.owner_id == owner_id)
        ) or 0

        if bot_document_count >= settings.max_documents_per_bot:
            raise DocumentUploadError(409, "O assistente atingiu o limite de documentos.")
        if user_document_count >= settings.max_documents_per_user:
            raise DocumentUploadError(409, "A conta atingiu o limite de documentos.")
        if bot_character_count + len(text) > settings.max_document_characters_per_bot:
            raise DocumentUploadError(413, "O assistente atingiu o limite total de conteúdo.")
        if user_character_count + len(text) > settings.max_document_characters_per_user:
            raise DocumentUploadError(413, "A conta atingiu o limite total de conteúdo.")

        should_index = bool(settings.openai_api_key and chunk_list)
        document = KnowledgeDocument(
            bot_id=bot.id,
            name=filename[:255],
            content=text,
            indexing_status="pending" if should_index else "ready",
        )
        db.add(document)
        db.flush()
        db.add_all(
            DocumentChunk(document_id=document.id, position=position, content=chunk)
            for position, chunk in enumerate(chunk_list)
        )
        if should_index:
            db.add(DocumentIndexJob(document_id=document.id, status="pending", attempts=0))

        db.commit()
        db.refresh(document)
        return {"id": document.id, "name": document.name}
    except Exception:
        db.rollback()
        raise

