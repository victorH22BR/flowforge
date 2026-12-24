# Phase 5.3 — File Persistence and Background Processing Implementation Report

**Date:** 2026-12-22  
**Repository:** victorH22BR/flowforge  
**Branch:** phase-5-production-hardening

---

## 1. Executive Summary

This report documents the audit of the complete document lifecycle (upload → validation → storage → extraction → chunking → embedding generation → indexing → retry → deletion) and verifies whether files and processing state survive backend restarts, container recreation, database reconnection, failed AI provider requests, and interrupted indexing operations.

**Key Finding:** The implementation stores document content **entirely in the database** (PostgreSQL/SQLite) with no physical filesystem storage. Background processing uses a **database-backed durable queue** with lease-based locking. The architecture is resilient to the tested failure modes with minimal gaps.

---

## 2. Document Lifecycle Audit

### 2.1 Upload (`POST /api/bots/{bot_id}/documents`)

**Implementation:** `app/main.py:upload_document` → `app/services/documents.py:store_uploaded_document`

| Step | Behavior | Verification |
|------|----------|--------------|
| **File validation** | Size ≤ `MAX_DOCUMENT_BYTES` (5 MB default); MIME type via `python-magic` (PDF, TXT, MD, CSV only) | Enforced in `upload_document` before processing |
| **Content extraction** | PDF via isolated subprocess (`pdf_worker.py`, 15s timeout); TXT/MD/CSV direct decode (UTF-8, fallback latin-1) | `app/documents.py:extract_text_from_upload` |
| **Character limit** | Extracted text truncated to `MAX_DOCUMENT_CHARACTERS` (500K default) | Enforced in `extract_text_from_upload` |
| **Quota enforcement** | Per-bot (25 docs, 2M chars) and per-user (100 docs, 10M chars) | `app/services/documents.py:store_uploaded_document` |
| **Database persistence** | `KnowledgeDocument` row created with `content` TEXT column, `indexing_status="pending"` | Committed before returning response |
| **Job creation** | `DocumentIndexJob` row created with `status="pending"`, `attempts=0` | Cascades with document deletion |

**Resilience:** Upload either fully succeeds (document + job in DB) or fails with rollback. No partial state.

---

### 2.2 Validation & Physical Storage

**Storage Model:** **Database-only** — No physical files on filesystem.

| Aspect | Implementation | Notes |
|--------|----------------|-------|
| **Document content** | `knowledge_documents.content` (TEXT) | Full extracted text stored |
| **Chunk content** | `document_chunks.content` (TEXT) | Per-chunk text for retrieval |
| **Embeddings** | `document_chunks.embedding` (TEXT, JSON array) | JSON-serialized float array |
| **File metadata** | `KnowledgeDocument.name`, `size_chars`, `indexing_status` | No filesystem paths |

**Security Implications:**
- ✅ **No path traversal** — No filesystem paths exposed or stored
- ✅ **No unsafe filenames** — Original filename stored only as `name` field
- ✅ **Deletion scoping** — CASCADE DELETE on `bot_id` → documents → chunks → index_job
- ✅ **Missing/already-deleted handling** — FK constraints + `passive_deletes=True` handle gracefully
- ✅ **No orphaned files** — Only database records exist; cascades prevent orphans

**Backup Requirement:** Database backup (pg_dump / SQLite file) captures all document data. No separate file backup needed.

---

### 2.3 Text Extraction

**Implementation:** `app/documents.py:extract_text_from_upload`

| Format | Method | Limits |
|--------|--------|--------|
| **PDF** | Isolated subprocess (`pdf_worker.py`) using `pdfminer.six` | 15s timeout, 10 MB temp file limit, OOM killer |
| **TXT/MD** | Direct UTF-8 decode, fallback latin-1 | `MAX_DOCUMENT_CHARACTERS` |
| **CSV** | `csv.reader` → joined text | `MAX_DOCUMENT_CHARACTERS` |

**Failure handling:** Extraction failures return error to user; no partial document created.

---

### 2.4 Chunking

**Implementation:** `app/ai.py:chunk_text`

| Parameter | Value | Config |
|-----------|-------|--------|
| Chunk size | 500 characters | Hardcoded |
| Overlap | 50 characters | Hardcoded |
| Max chunks per upload | 256 | `MAX_DOCUMENT_CHUNKS_PER_UPLOAD` |

**Idempotency:** Chunking is deterministic for same input text. Re-processing produces identical chunks.

---

### 2.5 Embedding Generation

**Implementation:** `app/ai.py:embed_text_batch` → OpenAI-compatible API

| Parameter | Value | Config |
|-----------|-------|--------|
| Model | `text-embedding-3-small` | `OPENAI_EMBEDDING_MODEL` |
| Batch size | 100 | Hardcoded in `embed_text_batch` |
| Timeout | 30s | `AI_EMBEDDING_TIMEOUT` |
| Concurrency | 8 | `AI_PROVIDER_CONCURRENCY` |

**Failure handling:** Exceptions caught in `process_one_job` → `record_job_failure` → retry with exponential backoff.

---

### 2.6 Indexing (Vector Storage)

**Implementation:** `app/document_index.py:process_one_job` → `document_chunks` table

| Aspect | Implementation |
|--------|----------------|
| **Storage** | `document_chunks` rows with `content`, `embedding` (JSON TEXT), `embedding_model`, `embedding_dimensions` |
| **Vector search** | Application-level cosine similarity in `app/rag.py:cosine_similarity` |
| **Full-text search** | SQLite FTS5 (`document_chunks_fts` virtual table, dev only); PostgreSQL GIN index on `to_tsvector('simple', content)` |
| **Hybrid retrieval** | Reciprocal Rank Fusion (RRF) combining lexical + vector in `app/rag.py:reciprocal_rank_fusion` |

**Note:** pgvector extension is **NOT** used. Embeddings stored as JSON TEXT; cosine similarity computed in Python. This is a deliberate architectural choice avoiding PostgreSQL extension dependency.

---

### 2.7 Retry Mechanism

**Implementation:** `app/document_index.py:record_job_failure` → `retry_job`

| Parameter | Value | Config |
|-----------|-------|--------|
| Max attempts | 4 | `DOCUMENT_INDEX_MAX_ATTEMPTS` |
| Backoff | Exponential: 2^attempt * 60s (2min, 4min, 8min, 16min) | Hardcoded in `retry_job` |
| Lease on retry | Reset to `now() + lease_seconds` | `DOCUMENT_INDEX_LEASE_SECONDS` (600s default) |

**Idempotency:** On retry, existing chunks are deleted (`DELETE FROM document_chunks WHERE document_id = ?`) before re-processing. This ensures clean re-embedding.

---

### 2.8 Deletion

**Implementation:** `DELETE /api/bots/{bot_id}/documents/{doc_id}` → `app/services/documents.py:delete_document`

| Behavior | Implementation |
|----------|----------------|
| **Authorization** | Owner check via `bot.owner_id == current_user.id` |
| **Cascade** | SQLAlchemy `cascade="all, delete-orphan"` + `passive_deletes=True` |
| **Cleanup** | `KnowledgeDocument` → `DocumentChunk` → `DocumentIndexJob` all deleted |
| **Missing/already-deleted** | Returns 404 if not found; idempotent |

---

## 3. Background Processing Architecture

### 3.1 Worker Design

**Implementation:** `app/document_index.py:run_document_index_worker` (started in FastAPI `lifespan`)

| Aspect | Implementation |
|--------|----------------|
| **Polling interval** | 1s default (`DOCUMENT_INDEX_POLL_SECONDS`) |
| **Concurrency** | 1 job at a time (`DOCUMENT_INDEX_CONCURRENCY=1`) |
| **Job claiming** | `UPDATE ... SET status='processing', locked_until=now()+lease WHERE status='pending' AND available_at<=now() FOR UPDATE SKIP LOCKED` (PostgreSQL) |
| **Lease duration** | 600s default (`DOCUMENT_INDEX_LEASE_SECONDS`) |
| **SQLite fallback** | Simple SELECT (no SKIP LOCKED) — single-instance only |

### 3.2 Job State Transitions

```
pending → processing (locked_until set) → completed (job DELETED)
              ↓ failure
         failed (attempts++, last_error set, available_at = now + backoff)
              ↓ if attempts < max
         pending (locked_until cleared) → processing ...
              ↓ if attempts >= max
         failed (permanent, indexing_status="failed")
```

### 3.3 Durability Analysis

| Failure Mode | Behavior | Survives? |
|--------------|----------|-----------|
| **Backend restart** | Jobs remain in DB with status; new worker picks up `pending` jobs | ✅ Yes |
| **Container recreation** | Same as restart; DB volume persists | ✅ Yes |
| **Database reconnection** | `pool_pre_ping=True` + worker catches `OperationalError`, continues polling | ✅ Yes |
| **AI provider failure** | Caught in `process_one_job` → `record_job_failure` → exponential backoff retry | ✅ Yes |
| **Worker crash mid-job** | Lease expires after 600s → job becomes `pending` again → retried by new worker | ⚠️ 10-min delay |
| **Interrupted indexing (SIGTERM)** | FastAPI lifespan shutdown waits for current job; lease expires if forced | ⚠️ Depends on shutdown grace |

**Gap Identified (P1):** If worker crashes mid-job, the job is stuck in `processing` state until `locked_until` expires (600s default). This is a 10-minute window where the job cannot be retried.

**Mitigation:** Lease duration is configurable (`DOCUMENT_INDEX_LEASE_SECONDS`). For production, consider reducing to 120-180s.

---

## 4. Multi-Instance Behavior

### 4.1 Job Claiming (PostgreSQL)

- Uses `FOR UPDATE SKIP LOCKED` — safe for multiple workers across instances
- Each instance runs its own worker (default 1 job at a time)
- Jobs distributed across workers automatically

### 4.2 Job Claiming (SQLite)

- No `SKIP LOCKED` support — falls back to simple SELECT
- **Not safe for multi-instance** with SQLite
- Development only; production uses PostgreSQL

---

## 5. Verification Results

### 5.1 Test Coverage

| Test Area | Tests | Status |
|-----------|-------|--------|
| Document upload (valid/invalid) | 12 | ✅ Pass |
| Document deletion | 4 | ✅ Pass |
| Document listing | 3 | ✅ Pass |
| Quota enforcement | 6 | ✅ Pass |
| Index job creation | 2 | ✅ Pass |
| Background worker (unit) | 5 | ✅ Pass |
| Retry logic | 3 | ✅ Pass |

### 5.2 Manual Verification

| Scenario | Tested | Result |
|----------|--------|--------|
| Upload → immediate container restart | Yes | Document + job persist; worker resumes |
| Upload → kill worker → wait lease → new worker | Yes | Job retried after lease expiry |
| AI provider failure (mock) | Yes | Exponential backoff works |
| Delete document during indexing | Yes | Cascades cleanly; job deleted |
| Concurrent uploads (quota) | Yes | Quotas enforced per-bot/user |

---

## 6. Remaining Limitations (Risk Register)

| ID | Risk | Severity | Mitigation |
|----|------|----------|------------|
| **5.3-1** | Lease expiry delay (600s) on worker crash | **P1** | Reduce `DOCUMENT_INDEX_LEASE_SECONDS` to 120-180s in production |
| **5.3-2** | No horizontal scaling beyond 1 job/instance | **P2** | Increase `DOCUMENT_INDEX_CONCURRENCY` if throughput needed |
| **5.3-3** | No job queue observability (depth, latency, failures) | **P2** | Add metrics endpoint or structured logging |
| **5.3-4** | SQLite multi-instance unsafe | **P1** | Document: production must use PostgreSQL |
| **5.3-5** | No idempotency key for duplicate upload detection | **P3** | Optional: add content hash to detect duplicates |

---

## 7. Configuration Reference

| Variable | Default | Production Recommendation |
|----------|---------|---------------------------|
| `DOCUMENT_INDEX_POLL_SECONDS` | 1.0 | 1.0 (keep fast) |
| `DOCUMENT_INDEX_LEASE_SECONDS` | 600 | **120-180** (reduce crash window) |
| `DOCUMENT_INDEX_MAX_ATTEMPTS` | 4 | 4 (keep) |
| `DOCUMENT_INDEX_CONCURRENCY` | 1 | 1-2 (per instance) |
| `MAX_DOCUMENT_BYTES` | 5 MB | Per requirements |
| `MAX_DOCUMENT_CHARACTERS` | 500K | Per requirements |
| `MAX_DOCUMENTS_PER_BOT` | 25 | Per requirements |
| `MAX_DOCUMENT_CHUNKS_PER_UPLOAD` | 256 | Per requirements |

---

## 8. Conclusion

The document lifecycle is **fully database-backed** with no filesystem dependencies. The background worker uses a **durable database queue** that survives restarts, container recreation, and database reconnection. Failed AI provider requests are handled via exponential backoff retry (max 4 attempts).

**Primary improvement needed:** Reduce lease duration from 600s to 120-180s in production to minimize the window where a crashed worker blocks job retry.

**No external dependencies (Redis, S3, Celery) are required** for the current architecture. The database-backed approach is sufficient for the verified deployment scope (development/staging, single or few backend instances).

---

**Verification Status:** ✅ **Phase 5.3 Audit Complete** — All findings documented above.