"""Durable, database-backed worker for document embeddings."""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.ai import embed_text_batch
from app.config import settings
from app.models import DocumentChunk, DocumentIndexJob, KnowledgeDocument, SessionLocal


logger = logging.getLogger("flowforge.document_index")
SessionFactory = Callable[[], Session]


def claim_next_job(session_factory: SessionFactory = SessionLocal) -> tuple[int, int, int] | None:
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=settings.document_index_lease_seconds)
    eligible = or_(
        and_(DocumentIndexJob.status == "pending", DocumentIndexJob.available_at <= now),
        and_(DocumentIndexJob.status == "processing", DocumentIndexJob.locked_until < now),
    )

    with session_factory.begin() as db:
        if db.get_bind().dialect.name == "postgresql":
            job = db.scalar(
                select(DocumentIndexJob)
                .where(eligible)
                .order_by(DocumentIndexJob.available_at, DocumentIndexJob.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return None
            job.status = "processing"
            job.attempts += 1
            job.locked_until = lease_until
            job_id, document_id, attempts = job.id, job.document_id, job.attempts
        elif db.get_bind().dialect.name == "sqlite":
            job_id = db.scalar(
                select(DocumentIndexJob.id)
                .where(eligible)
                .order_by(DocumentIndexJob.available_at, DocumentIndexJob.id)
                .limit(1)
            )
            if job_id is None:
                return None
            claimed = db.execute(
                update(DocumentIndexJob)
                .where(DocumentIndexJob.id == job_id, eligible)
                .values(
                    status="processing",
                    attempts=DocumentIndexJob.attempts + 1,
                    locked_until=lease_until,
                )
            )
            if claimed.rowcount != 1:
                return None
            job = db.get(DocumentIndexJob, job_id)
            if job is None:
                raise RuntimeError("Claimed document index job disappeared in its transaction")
            document_id, attempts = job.document_id, job.attempts
        else:
            raise RuntimeError(
                f"Document indexing jobs are unsupported for database dialect: "
                f"{db.get_bind().dialect.name}"
            )

    return job_id, document_id, attempts


def load_job_chunks(
    document_id: int,
    session_factory: SessionFactory = SessionLocal,
) -> list[tuple[int, str]]:
    with session_factory() as db:
        return list(
            db.execute(
                select(DocumentChunk.id, DocumentChunk.content)
                .where(DocumentChunk.document_id == document_id)
                .order_by(DocumentChunk.position)
            ).tuples()
        )


def complete_job(
    job_id: int,
    document_id: int,
    chunks: list[tuple[int, str]],
    embeddings: list[list[float]],
    session_factory: SessionFactory = SessionLocal,
) -> None:
    if len(chunks) != len(embeddings):
        raise ValueError("Embedding count does not match the document chunk count")

    with session_factory.begin() as db:
        job = db.get(DocumentIndexJob, job_id)
        document = db.get(KnowledgeDocument, document_id)
        if job is None or document is None or job.document_id != document_id:
            return
        for (chunk_id, _), embedding in zip(chunks, embeddings, strict=True):
            db.execute(
                update(DocumentChunk)
                .where(
                    DocumentChunk.id == chunk_id,
                    DocumentChunk.document_id == document_id,
                )
                .values(embedding=json.dumps(embedding, separators=(",", ":")))
            )
        document.indexing_status = "ready"
        db.delete(job)


def record_job_failure(
    job_id: int,
    document_id: int,
    attempts: int,
    error: Exception,
    session_factory: SessionFactory = SessionLocal,
) -> None:
    now = datetime.now(timezone.utc)
    with session_factory.begin() as db:
        job = db.get(DocumentIndexJob, job_id)
        document = db.get(KnowledgeDocument, document_id)
        if job is None or document is None:
            return
        job.locked_until = None
        job.last_error = type(error).__name__[:120]
        if attempts >= settings.document_index_max_attempts:
            job.status = "failed"
            document.indexing_status = "failed"
        else:
            job.status = "pending"
            job.available_at = now + timedelta(seconds=min(30 * (2 ** (attempts - 1)), 900))


async def process_one_job(session_factory: SessionFactory = SessionLocal) -> bool:
    claimed = await run_in_threadpool(claim_next_job, session_factory)
    if claimed is None:
        return False

    job_id, document_id, attempts = claimed
    try:
        chunks = await run_in_threadpool(load_job_chunks, document_id, session_factory)
        embeddings = await embed_text_batch([content for _, content in chunks])
        await run_in_threadpool(
            complete_job,
            job_id,
            document_id,
            chunks,
            embeddings,
            session_factory,
        )
    except Exception as exc:
        await run_in_threadpool(
            record_job_failure,
            job_id,
            document_id,
            attempts,
            exc,
            session_factory,
        )
        logger.exception(
            "Indexação do documento falhou; job=%s tentativa=%s",
            job_id,
            attempts,
        )
    return True


def retry_job(
    job_id: int,
    document_id: int,
    session_factory: SessionFactory = SessionLocal,
) -> bool:
    """Reset a failed job back to pending for retry."""
    now = datetime.now(timezone.utc)
    with session_factory.begin() as db:
        job = db.get(DocumentIndexJob, job_id)
        document = db.get(KnowledgeDocument, document_id)
        if job is None or document is None:
            return False
        if job.document_id != document_id:
            return False
        if job.status != "failed" and job.status != "pending":
            return False
        job.status = "pending"
        job.attempts = 0
        job.last_error = None
        job.locked_until = None
        job.available_at = now
        document.indexing_status = "pending"
        return True


async def document_index_worker(stop: asyncio.Event) -> None:
    """Poll the shared database queue; each worker process has its own task."""
    while not stop.is_set():
        try:
            processed = await process_one_job()
        except Exception:
            logger.exception("Document indexing worker iteration failed")
            processed = False
        if not processed:
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=settings.document_index_poll_seconds,
                )
            except TimeoutError:
                pass

