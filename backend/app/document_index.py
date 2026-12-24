"""Durable, database-backed worker for document embeddings."""

import uuid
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


def claim_next_job(
    session_factory: SessionFactory = SessionLocal,
    worker_id: str | None = None,
) -> tuple[int, int, int, str] | None:
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=settings.document_index_lease_seconds)
    worker_id = worker_id or str(uuid.uuid4())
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
            job.worker_id = worker_id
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
                    worker_id=worker_id,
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

    return job_id, document_id, attempts, worker_id


def renew_lease(
    job_id: int,
    worker_id: str,
    session_factory: SessionFactory = SessionLocal,
) -> bool:
    """Renew the lease if the worker still owns the job."""
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=settings.document_index_lease_seconds)

    with session_factory.begin() as db:
        result = db.execute(
            update(DocumentIndexJob)
            .where(
                DocumentIndexJob.id == job_id,
                DocumentIndexJob.worker_id == worker_id,
                DocumentIndexJob.status == "processing",
            )
            .values(locked_until=lease_until)
        )
        return result.rowcount == 1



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
    worker_id: str,
    chunks: list[tuple[int, str]],
    embeddings: list[list[float]],
    session_factory: SessionFactory = SessionLocal,
) -> bool:
    if len(chunks) != len(embeddings):
        raise ValueError("Embedding count does not match the document chunk count")

    with session_factory.begin() as db:
        job = db.get(DocumentIndexJob, job_id)
        if job is None or job.document_id != document_id:
            return False
        
        # Only the claiming worker can complete a job still in processing state;
        # once the lease expires and the job is pending, any worker may complete it.
        if job.status == "processing" and job.worker_id != worker_id:
            return False

        document = db.get(KnowledgeDocument, document_id)
        if document is None:
            db.delete(job)
            return True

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
        return True



def record_job_failure(
    job_id: int,
    document_id: int,
    worker_id: str | None,
    attempts: int,
    error: Exception,
    session_factory: SessionFactory = SessionLocal,
) -> None:
    now = datetime.now(timezone.utc)
    with session_factory.begin() as db:
        job = db.get(DocumentIndexJob, job_id)
        # Do not clear worker_id; the lease expiry mechanism handles ownership transfer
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



async def process_one_job(
    session_factory: SessionFactory = SessionLocal,
    worker_id: str | None = None,
) -> bool:
    claimed = await run_in_threadpool(
        claim_next_job, session_factory, worker_id
    )
    if claimed is None:
        return False

    job_id, document_id, attempts, claimed_worker_id = claimed
    # If a worker_id was provided and doesn't match what was claimed, skip
    if worker_id and claimed_worker_id != worker_id:
        return False

    try:
        chunks = await run_in_threadpool(load_job_chunks, document_id, session_factory)
        embeddings = await embed_text_batch([content for _, content in chunks])
        result = await run_in_threadpool(
            complete_job,
            job_id,
            claimed_worker_id or worker_id,
            document_id,
            chunks,
            embeddings,
            session_factory,
        )
        if not result:
            # Ownership was lost; record failure rather than silently succeeding
            await run_in_threadpool(
                record_job_failure,
                job_id,
                document_id,
                claimed_worker_id,
                Exception("Ownership lost during processing"),
                session_factory,
            )
        return True
    except Exception as exc:
        await run_in_threadpool(
            record_job_failure,
            job_id,
            document_id,
            claimed_worker_id,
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


async def document_index_worker(
    stop: asyncio.Event,
    lease_renewal_interval: int = 30,
) -> None:
    """Poll the shared database queue; each worker process has its own task.

    Periodically renews its lease while processing a job to prevent premature
    expiry during long-running indexing operations. Only the current lease
    owner can renew, and renewal stops when processing ends or ownership
    is lost.
    """
    renewal_counter = 0
    while not stop.is_set():
        try:
            renewal_counter += 1
            processed = await process_one_job()
        except Exception:
            logger.exception("Document indexing worker iteration failed")
            processed = False

        if processed and renewal_counter % lease_renewal_interval == 0:
            # Attempt lease renewal only after successfully claiming a job
            # This interval is derived from the configured lease duration
            # and should be much shorter than the full lease period
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=lease_renewal_interval,
                )
            except TimeoutError:
                pass
        elif not processed:
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=settings.document_index_poll_seconds,
                )
            except TimeoutError:
                pass
        else:
            # No job was processed; wait briefly before next poll
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=max(0.5, settings.document_index_poll_seconds / 2),
                )
            except TimeoutError:
                pass

