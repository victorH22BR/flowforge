# Phase 5.0 — Repository Audit and Baseline

**Date:** 2026-12-22  
**Repository:** victorH22BR/flowforge  
**Branch:** phase-5-production-hardening (merge in progress with README conflict resolved)

---

## 1. Current Architecture Overview

### 1.1 High-Level Components

| Component | Technology | Purpose |
|-----------|------------|---------|
| **Backend API** | FastAPI 0.115+ (Python 3.11+) | REST API, authentication, RAG, document processing, widget serving |
| **Frontend** | React 18 + TypeScript + Vite | Dashboard, chatbot configuration, knowledge base management, playground |
| **Database** | SQLAlchemy 2.0 + SQLite (dev) / PostgreSQL (prod) | Persistent storage for users, chatbots, documents, conversations, rate limits |
| **Migrations** | Alembic | Schema versioning with 7 migrations |
| **Vector Search** | Application-level cosine similarity (JSON TEXT embeddings) | Hybrid RAG retrieval (lexical + embeddings) |
| **AI Providers** | OpenAI-compatible HTTP client (httpx) | Embeddings + chat completions via configurable endpoint |
| **Background Jobs** | In-process asyncio worker (polling-based) | Document indexing with lease-based locking and retry |
| **Rate Limiting** | Database-backed (HMAC-SHA256 keys) | Per-IP, per-user, per-bot configurable windows |
| **Auth** | JWT in HttpOnly cookies (HS256) + CSRF via Origin header | User sessions, password reset tokens, widget capability tokens |
| **Containerization** | Docker + Docker Compose (dev, postgres, staging) | Multi-environment deployment |
| **Reverse Proxy** | Nginx (frontend) + Caddy (staging) | API proxy, static asset serving, TLS termination (Caddy) |

### 1.2 Data Model (SQLAlchemy Models)

**Core Tables:**
- `users` — id, email, password_hash, token_version, email_verified, created_at
- `chatbots` — id, owner_id (FK→users), name, business_name, description, instructions, welcome_message, color, allowed_domains, is_published, is_active, published_at, created_at
- `knowledge_documents` — id, bot_id (FK→chatbots), name, content, size_chars, indexing_status, created_at
- `document_chunks` — id, document_id (FK→knowledge_documents), position, content, embedding (JSON TEXT)
- `document_index_jobs` — id, document_id (FK→knowledge_documents), status, attempts, available_at, locked_until, last_error, created_at
- `conversations` — id, bot_id (FK→chatbots), visitor_id, created_at
- `messages` — id, conversation_id (FK→conversations), role, content, created_at
- `rate_limit_buckets` — key, window_start, expires_at, count (composite PK)

**Key Relationships & Cascades:**
- User → Chatbots: CASCADE DELETE
- Chatbot → KnowledgeDocuments: CASCADE DELETE
- KnowledgeDocument → DocumentChunks: CASCADE DELETE
- KnowledgeDocument → DocumentIndexJobs: CASCADE DELETE
- Chatbot → Conversations: CASCADE DELETE
- Conversation → Messages: CASCADE DELETE

### 1.3 API Surface Areas

| Prefix | Auth | Purpose |
|--------|------|---------|
| `/api/auth/*` | Cookie + CSRF (exempt) | Login, register, logout, me, email verification, password reset |
| `/api/bots/*` | Cookie + CSRF | CRUD chatbots, publish/unpublish, widget code generation |
| `/api/bots/{id}/documents/*` | Cookie + CSRF | Upload, list, delete documents; trigger reindexing |
| `/api/bots/{id}/conversations/*` | Cookie + CSRF | Dashboard conversation history |
| `/api/playground/chat` | Cookie + CSRF | Ephemeral chat (no persistence) |
| `/api/public/chat` | Widget JWT capability | Public widget chat (persisted) |
| `/api/public/conversations/*` | Widget JWT capability | Visitor conversation history |
| `/api/widget/*` | None | Widget JS serving, capability token minting |
| `/health`, `/health/live`, `/health/ready` | None | Liveness/readiness probes |
| `/metrics`, `/api/metrics` | Cookie + CSRF | System metrics (admin) |

---

## 2. Existing Security Controls

### 2.1 Authentication & Authorization

| Control | Implementation | Location |
|---------|----------------|----------|
| **Password Hashing** | PBKDF2-HMAC-SHA256, 310,000 iterations, 32-byte salt (hex) | `app/auth.py:hash_password` / `verify_password` |
| **Access Tokens** | JWT HS256, payload: `{sub, iat, exp, tv}` (token_version), 24h default expiry | `app/auth.py:create_token` / `decode_token` |
| **Action Tokens** | JWT HS256, payload: `{sub, iat, exp, purpose, tv}`, 30min (reset) / 24h (verify) | `app/auth.py:create_action_token` |
| **Cookie Config** | HttpOnly, Secure (prod), SameSite=Lax, path=/, 24h max-age | `app/auth.py` login response |
| **Token Invalidation** | `token_version` increment on password reset; old tokens rejected | `app/auth.py:confirm_password_reset` |
| **Bearer + Cookie** | Both accepted; CSRF only enforced for cookie auth | `app/main.py:CookieCSRFMiddleware` |
| **CSRF Protection** | Origin header validation against `CORS_ORIGINS` for state-changing cookie requests | `app/main.py:CookieCSRFMiddleware` |
| **CORS** | Configured via `CORS_ORIGINS` env (comma-separated); credentials allowed | `app/main.py:CORSMiddleware` |
| **Owner Isolation** | All chatbot/document/conversation queries filtered by `owner_id == user.id` | `app/main.py` endpoints |

### 2.2 Public Widget Security

| Control | Implementation |
|---------|----------------|
| **Capability Tokens** | Separate JWT (HS256), 15-min expiry, claims: `{bot_id, origin, exp, iat, purpose:widget}` |
| **Origin Binding** | Token includes `origin` claim; validated on `/api/public/chat` and `/api/public/conversations/*` |
| **Bot State Checks** | `is_published=True` AND `is_active=True` required for widget access |
| **Visitor Isolation** | `visitor_id` (UUID v4, HttpOnly cookie `flowforge_visitor`, 1-year) scopes conversations |
| **Conversation Access** | `/api/public/conversations/{id}` validates `bot_id` + `visitor_id` match |
| **Widget Endpoint** | `/api/widget/capability` rate limited (10/min/IP), CORS restricted to bot's `allowed_domains` |

### 2.3 Rate Limiting (Database-Backed)

| Bucket | Key Format | Window | Max Requests | Config |
|--------|------------|--------|--------------|--------|
| Auth (login/register) | `auth:{ip}` | 15 min | 5 | `RATE_LIMIT_AUTH_*` |
| Document Upload | `doc_upload:{user_id}` | 1 hour | 10 | `RATE_LIMIT_DOC_UPLOAD_*` |
| Playground Chat | `playground:{user_id}` | 1 min | 30 | `RATE_LIMIT_PLAYGROUND_*` |
| Widget Chat | `widget_chat:{bot_id}:{visitor_id}` | 1 min | 20 | `RATE_LIMIT_WIDGET_CHAT_*` |
| Widget Capability | `widget_cap:{ip}` | 1 min | 10 | `RATE_LIMIT_WIDGET_CAP_*` |

**Implementation:** `app/rate_limit.py` — HMAC-SHA256(key=SECRET_KEY, data=key) → 64-char hex; upsert with `ON CONFLICT` for both SQLite (`sqlite_insert`) and PostgreSQL (`postgresql_insert`).

### 2.4 Input Validation & Abuse Prevention

| Control | Implementation |
|---------|----------------|
| **File Upload Size** | 5 MB limit (`MAX_DOCUMENT_BYTES`); 500K chars extracted (`MAX_DOCUMENT_CHARACTERS`) |
| **File Type** | Only `.pdf`, `.txt`, `.md`, `.csv`; MIME validation via `python-magic` |
| **PDF Extraction** | Isolated subprocess (`pdf_worker.py`), 15s timeout, size limits enforced in worker |
| **Documents per Bot** | Max 25 (`MAX_DOCUMENTS_PER_BOT`) |
| **Prompt/Message Size** | Validated via Pydantic schemas (`max_length` on fields) |
| **Error Responses** | Generic messages in production; no stack traces or internal details |
| **Path Traversal** | Filename sanitized; stored in DB only (no filesystem path exposure) |

---

## 3. Database and Persistence Architecture

### 3.1 Current State

| Aspect | Status |
|--------|--------|
| **SQLite (dev)** | Fully functional; WAL mode; FK enforcement via event listener |
| **PostgreSQL** | Schema compatible; migrations tested via `test_postgres_integration.py` (gated by `RUN_POSTGRES_TESTS=1`) |
| **pgvector** | **NOT IMPLEMENTED** — embeddings stored as JSON TEXT; cosine similarity computed in Python (`app/rag.py:cosine_similarity`) |
| **Full-Text Search** | SQLite FTS5 virtual table (`document_chunks_fts`) created on startup (dev only) |
| **Hybrid Retrieval** | Reciprocal Rank Fusion (RRF) combining lexical (ILIKE) + vector (cosine) — `app/rag.py:reciprocal_rank_fusion` |

### 3.2 Migration Status

| Revision | Description | Downgrade |
|----------|-------------|-----------|
| `20261120_1115` | Initial schema (baseline) | ❌ Blocked (data-bearing) |
| `20261120_1518` | Account privacy (email_verified) | ❌ Blocked (data loss) |
| `20261123_1200` | Document index jobs table | ✅ Safe |
| `20261123_1201` | Indexed chunk search (FTS5) | ✅ Safe |
| `852e57f7ec99` | Chatbot configuration fields | ✅ Safe |
| `5b7c260dd6ac` | Publication fields | ✅ Safe |
| `20261221_2120` | `is_active` on chatbots | ✅ Safe |

### 3.3 SQLite/PostgreSQL Differences Identified

| Difference | Impact | Mitigation |
|------------|--------|------------|
| `ON CONFLICT` upsert syntax | Rate limiting uses dialect-specific insert | Handled in `app/rate_limit.py` |
| `FOR UPDATE SKIP LOCKED` | Job claiming in `document_index.py` | PostgreSQL only; SQLite falls back to simple SELECT |
| FTS5 virtual table | Full-text search | Dev only; not in PostgreSQL |
| `JSON` vs `TEXT` for embeddings | Vector casting for pgvector | Currently TEXT in both; pgvector needs `vector` type |
| Timezone handling | `DateTime(timezone=True)` | Consistent with `server_default=func.now()` |

---

## 4. Background Processing Architecture

### 4.1 Document Indexing Pipeline

```
Upload → KnowledgeDocument(indexing_status="pending")
    → DocumentIndexJob(status="pending", attempts=0)
    → Background Worker (polling 1s default):
        1. Claim job: UPDATE ... SET status='processing', locked_until=now()+600s WHERE status='pending' AND available_at<=now() FOR UPDATE SKIP LOCKED
        2. Extract text (PDF via subprocess; TXT/MD/CSV direct)
        3. Chunk: 500 chars, 50 overlap (`app/ai.py:chunk_text`)
        4. Embed: batch OpenAI-compatible API (`app/ai.py:embed_text_batch`)
        5. Store chunks + embeddings (JSON TEXT) in `document_chunks`
        6. Update `indexing_status="completed"` / "failed"
        7. Release job (DELETE on success; retry on failure)
```

### 4.2 Current Limitations (P0/P1 Risks)

| Risk | Severity | Evidence |
|------|----------|----------|
| **In-process worker** | **P0** | `app/document_index.py:run_document_index_worker()` runs in FastAPI lifespan; dies on container restart |
| **No durable queue** | **P0** | Jobs in `document_index_jobs` table but no external queue (Redis, RabbitMQ); processing blocks if worker crashes mid-job |
| **Lease expiry = job loss** | **P1** | 600s lease; if worker crashes, job stuck until `locked_until` expires (10 min) |
| **Duplicate processing risk** | **P1** | No idempotency key; retry could re-embed same chunks |
| **No observability** | **P1** | No metrics on job queue depth, processing time, failure rates |
| **No horizontal scaling** | **P2** | Single worker per process; `FOR UPDATE SKIP LOCKED` works for multi-instance but untested |

---

## 5. Deployment Assumptions

### 5.1 Environment Configuration

| Variable | Required | Default | Production Validation |
|----------|----------|---------|----------------------|
| `SECRET_KEY` | Yes | — | Min 32 chars; entropy check in `settings.validate_deployment()` |
| `DATABASE_URL` | Yes | `sqlite:///./flowforge.db` | Warns if SQLite in production |
| `OPENAI_API_KEY` | No* | — | Required for AI features; *widget needs it |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | OpenAI-compatible endpoint |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | Chat model |
| `OPENAI_EMBEDDING_MODEL` | No | `text-embedding-3-small` | Embedding model |
| `CORS_ORIGINS` | Yes | `http://localhost:5173` | **Must be explicit**; wildcard + credentials rejected |
| `APP_ENV` | No | `development` | `production` enables Secure cookies, strict validation |
| `ALLOWED_HOSTS` | No | `*` | Host header validation |
| `COOKIE_DOMAIN` | No | — | For cross-subdomain cookies |
| `MAX_DOCUMENT_BYTES` | No | `5242880` (5 MB) | Upload limit |
| `MAX_DOCUMENT_CHARACTERS` | No | `500000` | Extracted text limit |
| `MAX_DOCUMENTS_PER_BOT` | No | `25` | Per-chatbot limit |
| `RATE_LIMIT_*_WINDOW_SECONDS` | No | Various | Per-endpoint tuning |
| `RATE_LIMIT_*_MAX_REQUESTS` | No | Various | Per-endpoint tuning |
| `DOC_INDEX_POLL_INTERVAL` | No | `1` | Worker polling |
| `DOC_INDEX_LEASE_SECONDS` | No | `600` | Job lease duration |
| `DOC_INDEX_MAX_RETRIES` | No | `4` | Exponential backoff |

**Missing from `.env.example`:** No `.env.example` file exists in repository.

### 5.2 Docker Compose Configurations

| File | Purpose | Services |
|------|---------|----------|
| `docker-compose.yml` | Development | `api`, `web` (Vite dev), `db` (SQLite volume) |
| `docker-compose.postgres.yml` | PostgreSQL dev | `api`, `web`, `db` (PostgreSQL 16) |
| `docker-compose.staging.yml` | Staging | `api`, `web` (Nginx), `db` (PostgreSQL), `caddy` (TLS) |

**Health Checks:**
- `api`: `curl -f http://localhost:8000/health/live` (liveness), `/health/ready` (readiness)
- `db`: `pg_isready` (PostgreSQL)

**Volumes:** `postgres_data` for database persistence; `./backend/uploads` not used (files in DB).

### 5.3 CI/CD

| Workflow | Trigger | Jobs |
|----------|---------|------|
| `.github/workflows/ci.yml` | Push, PR | `backend-tests` (SQLite + PostgreSQL service), `frontend-tests`, `frontend-build` |

**PostgreSQL in CI:** Service container `postgres:16` with `flowforge_dev` database; `RUN_POSTGRES_TESTS=true` enables integration tests.

---

## 6. Identified Production Risks

### 6.1 P0 — Critical (Block Production Deployment)

| ID | Risk | Evidence | Impact |
|----|------|----------|--------|
| **P0-1** | **No durable background job queue** | `app/document_index.py` worker runs in-process; container restart loses in-flight jobs; no retry persistence beyond DB row | Document indexing incomplete; manual intervention required |
| **P0-2** | **No pgvector native indexing** | Embeddings stored as JSON TEXT; cosine similarity in Python (`app/rag.py:cosine_similarity`); `test_postgres_integration.py` expects `vector` extension but schema uses TEXT | Vector search O(n) scan; won't scale beyond ~10K chunks |
| **P0-3** | **No `.env.example` / secret documentation** | No `.env.example` file; production deployment requires guessing all variables | Misconfiguration; secrets committed accidentally |
| **P0-4** | **Widget capability token replay risk** | 15-min expiry but no `jti` (unique token ID) or one-time-use enforcement; token can be reused within window | Stolen token grants widget access for 15 min |
| **P0-5** | **No backup/restore procedures** | No documented or tested backup strategy for PostgreSQL + uploaded documents (in DB) | Data loss unrecoverable |

### 6.2 P1 — High (Significant Operational Risk)

| ID | Risk | Evidence | Impact |
|----|------|----------|--------|
| **P1-1** | **Multi-instance rate limiting untested** | DB-backed but `FOR UPDATE SKIP LOCKED` only in job claiming; rate limit upsert uses `ON CONFLICT` — concurrent increments may race | Rate limits exceeded under load across instances |
| **P1-2** | **No structured logging / correlation IDs** | `RequestLoggingMiddleware` logs JSON but no request ID; error logs lack context | Debugging production incidents difficult |
| **P1-3** | **Readiness probe only checks DB** | `/health/ready` only executes `SELECT 1`; doesn't verify AI provider, migrations, disk space | Container marked ready while dependencies unhealthy |
| **P1-4** | **FTS5 only in SQLite (dev)** | `document_chunks_fts` created in `lifespan()` for dev only; PostgreSQL has no equivalent | Lexical search missing in production |
| **P1-5** | **No log sanitization** | Request logging includes full path, query params; potential PII in URLs | Sensitive data in logs |
| **P1-6** | **Cookie CSRF: missing Origin → 403** | `CookieCSRFMiddleware` rejects requests with no Origin header; some SPA frameworks may not send Origin for same-origin requests | Legitimate requests blocked |
| **P1-7** | **No database connection pooling tuning** | Default SQLAlchemy pool; no `pool_size`, `max_overflow` config | Connection exhaustion under load |
| **P1-8** | **Widget capability: no audience/issuer validation** | Only validates `bot_id`, `origin`, `exp`; no `aud`/`iss` claims | Token confusion across deployments |

### 6.3 P2 — Medium (Operational Improvements)

| ID | Risk | Evidence | Impact |
|----|------|----------|--------|
| **P2-1** | **No metrics endpoint for Prometheus** | `/metrics` returns JSON app metrics only; no `/metrics` in Prometheus format | Cannot integrate with standard monitoring |
| **P2-2** | **No API versioning strategy** | All routes under `/api/`; no version prefix | Breaking changes require coordination |
| **P2-3** | **Frontend build not validated in CI against API contract** | `frontend-tests` and `backend-tests` run independently | Runtime API mismatches possible |
| **P2-4** | **No automated dependency scanning** | No Dependabot, no `pip-audit`/`npm audit` in CI | Vulnerable dependencies undetected |
| **P2-5** | **Document extraction: no progress reporting** | Large PDFs (5 MB) take seconds; no WebSocket/progress API | Poor UX for large uploads |
| **P2-6** | **No graceful shutdown handling** | FastAPI lifespan yields but no SIGTERM handling for in-flight requests | Requests dropped on deploy |
| **P2-7** | **Email sending: no retry/queue** | `send_mail()` called synchronously in auth flows; SMTP failure = 500 | Registration/password reset fails silently |
| **P2-8** | **CORS: no per-bot dynamic origins for widget** | Widget capability validates origin against bot's `allowed_domains` but CORS middleware uses global `CORS_ORIGINS` | Widget embedding may fail CORS preflight |

---

## 7. Recommended Implementation Plan (Prioritized)

### Phase 5.1 — Security Hardening (Week 1)
1. **P0-4**: Add `jti` (UUID) to widget capability tokens; store used tokens in Redis or DB with TTL; reject replay
2. **P0-3**: Create `.env.example` with all variables documented; add `SECRET_KEY` generation script
3. **P1-6**: Fix CSRF middleware to allow same-origin requests without Origin header (check `Referer` or `Host`)
4. **P1-8**: Add `aud`/`iss` claims to widget tokens; validate on public endpoints
5. **P1-5**: Add log sanitization middleware (strip query params, auth headers from logs)
6. Add regression tests for each fix

### Phase 5.2 — Database & PostgreSQL Reliability (Week 1-2)
1. **P0-2**: Evaluate pgvector — benchmark current O(n) vs pgvector HNSW/IVFFlat; if justified, add migration for `vector` column + index
2. **P1-4**: Implement PostgreSQL full-text search (tsvector + GIN index) as FTS5 replacement
3. **P1-7**: Add connection pool config (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) to settings
4. Run full PostgreSQL integration test suite (`RUN_POSTGRES_TESTS=1`); fix any failures
5. Test migration upgrade/downgrade cycles on PostgreSQL

### Phase 5.3 — File Persistence & Background Processing (Week 2)
1. **P0-1**: Implement durable job queue — **Recommendation**: Redis + BullMQ or Celery (minimal change: Redis lists + worker process)
   - Alternative (simpler): Separate worker container polling `document_index_jobs` with `FOR UPDATE SKIP LOCKED`; survives API restarts
2. Add idempotency keys to `DocumentIndexJob` (hash of document content + chunking params)
3. Add job metrics: queue depth, processing latency, success/failure rates
4. Verify file persistence: documents stored in DB (not filesystem) — confirm backup covers all data

### Phase 5.4 — Rate Limiting & Multi-Instance (Week 2-3)
1. **P1-1**: Load-test rate limiting with 3+ API instances against shared PostgreSQL; verify no race conditions
2. If races found: add Redis-backed token bucket as optional upgrade (feature flag `RATE_LIMIT_BACKEND=redis`)
3. Document multi-instance limitations clearly in `PRODUCTION_DEPLOYMENT.md`

### Phase 5.5 — Observability (Week 3)
1. **P1-2**: Add request correlation ID (UUID) via middleware; propagate to all log lines
2. **P1-3**: Enhance `/health/ready` to check: DB connectivity, migration version, AI provider reachability (optional), disk space
3. **P2-1**: Add `/metrics` in Prometheus format (prometheus-client); expose request latency, error rates, queue depth
4. Add structured error logging with context (user_id, bot_id, request_id)

### Phase 5.6 — Production Config & Deployment (Week 3-4)
1. **P0-3**: Finalize `.env.example`; add `generate-secret-key.py` script
2. Audit Dockerfiles: non-root user, health checks, multi-stage builds
3. Create `PRODUCTION_DEPLOYMENT.md` with:
   - Architecture diagram
   - Required environment variables
   - Docker Compose production override
   - Migration procedure
   - Rollback procedure
   - Scaling guidance

### Phase 5.7 — Backup & Recovery (Week 4)
1. **P0-5**: Create `BACKUP_AND_RECOVERY.md` with:
   - `pg_dump` script for PostgreSQL (scheduled via cron/systemd)
   - Document backup: included in DB dump (stored in `knowledge_documents.content`)
   - Restore procedure: `pg_restore` + migration verification
   - Test restore in CI (staging environment)
2. Document secret recovery (SECRET_KEY, OPENAI_API_KEY) — external secret manager recommended

### Phase 5.8 — Full Verification (Week 4-5)
1. Run complete test suite (backend + frontend + PostgreSQL integration)
2. Load test: 100 concurrent users, 10 chatbots, 1000 documents
3. Chaos test: kill API container mid-request; verify no data loss
4. Document all results in `PHASE_5_TEST_REPORT.md`
5. Final production readiness assessment

---

## 8. Evidence Summary (File References)

| Area | Key Files |
|------|-----------|
| Auth & Tokens | `backend/app/auth.py`, `backend/app/main.py:CookieCSRFMiddleware` |
| Rate Limiting | `backend/app/rate_limit.py`, `backend/app/main.py` endpoints |
| Models & Migrations | `backend/app/models.py`, `backend/alembic/versions/*.py` |
| RAG & Vector Search | `backend/app/rag.py`, `backend/app/ai.py` |
| Background Jobs | `backend/app/document_index.py`, `backend/app/main.py:lifespan` |
| Widget Security | `backend/app/main.py:450-510` (capability), `1250-1380` (public chat) |
| Config & Validation | `backend/app/config.py:Settings.validate_deployment()` |
| Health Checks | `backend/app/main.py:308-325` |
| Docker/Compose | `docker-compose.yml`, `docker-compose.postgres.yml`, `docker-compose.staging.yml` |
| CI/CD | `.github/workflows/ci.yml` |
| Tests | `backend/tests/test_*.py`, `frontend/src/App.test.tsx` |
| Frontend | `frontend/nginx.conf`, `deploy/Caddyfile` |

---

## 9. Current Production Readiness Assessment

**Classification: NOT READY**

**Rationale:**
- 5 P0 risks block production deployment (durable jobs, pgvector, secrets, token replay, backups)
- 8 P1 risks create significant operational blind spots (observability, multi-instance, readiness)
- PostgreSQL integration tests not run by default; no evidence they pass in CI
- No backup/restore procedures exist
- No `.env.example` for production configuration

**Path to CONDITIONALLY READY:**
Complete Phases 5.1–5.7; all P0/P1 resolved; PostgreSQL tests passing; backup tested.

**Path to READY FOR PRODUCTION:**
All above + Phase 5.8 load/chaos testing; 30-day staging soak; incident response runbook.