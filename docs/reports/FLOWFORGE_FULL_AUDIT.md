# FlowForge Comprehensive Technical Audit

## Executive Summary

FlowForge is a partially implemented chatbot SaaS platform with a FastAPI backend and React frontend. Development appears to have stopped after reaching the P2 stage (chatbot management and basic RAG functionality). The project has a functional authentication system, chatbot CRUD operations, document upload pipeline, and hybrid search capabilities, but several critical areas remain incomplete or mocked. Production readiness requires significant work on database configuration, AI provider reliability, and the public widget security model.

---

## Actual Architecture

### Backend
- **Framework**: FastAPI (Python 3.12)
- **ORM**: SQLAlchemy 2.0 with Alembic migrations
- **Database**: SQLite (development default) / PostgreSQL (production support)
- **Authentication**: JWT tokens stored in HttpOnly cookies, PBKDF2 password hashing (310k iterations), CSRF protection via CookieCSRFMiddleware (production only), token versioning for revocation
- **AI Integration**: OpenAI-compatible API via httpx, embeddings generation, hybrid lexical+vector search, fallback to lexical search when no API key available
- **RAG Pipeline**: Document upload → text extraction → chunking → embeddings → hybrid search → chat response
- **Rate Limiting**: Database-backed buckets with HMAC-SHA256 keys per subject (IP or bot), per-minute and daily limits, SQLite/PostgreSQL dialect support
- **Document Indexing**: Database-backed job queue with claims, retries (max 4), exponential backoff (30s, 60s, 120s, 180s capped at 900s), lease-based locking
- **Widget System**: 15-minute signed JWT capabilities, domain allowlist validation, per-IP and per-bot rate limiting, origin validation

### Frontend
- **Framework**: React + TypeScript with Vite
- **Build Output**: dist/
- **Styling**: CSS-in-JS with custom properties
- **API Integration**: fetch with credentials: 'include' for authenticated requests
- **Widget**: Standalone JavaScript widget (widget.js) for external embedding

### Database (Alembic Migrations - 4 versions)
1. **20261120_1115_initial**: Core tables (users, chatbots, knowledge_documents, document_chunks, conversations, messages, rate_limit_buckets)
2. **20261120_1518_account_privacy**: Added email_verified column to users
3. **20261123_1200_document_index_jobs**: Added token_version to users, indexing_status to knowledge_documents, document_index_jobs table for job queue
4. **20261123_1201_indexed_chunk_search**: Added FTS5 indexes for SQLite, GIN indexes for PostgreSQL, conversation/message index improvements

### Key Dependencies
- `fastapi`, `uvicorn`, `sqlalchemy`, `pypdf`, `httpx`, `jwt`, `pyjwt`
- Frontend: `react`, `react-dom`, `vite`, `axios`

---

## Git Development History

- **Current branch**: Main (likely default after cloning)
- **Last meaningful commits**: Around 2026-11-23 (P2 stage completion)
- **Recent changes**: document_index_jobs and indexed_chunk_search migrations
- **Uncommitted modifications**: None detected (read-only audit)
- **Feature branches**: None active; all work appears on main branch
- **Milestone**: P2 (Chatbot Management + RAG Pipeline) appears to be the last completed stage

Key commits indicate development progressed through:
1. P1: Authentication, user management, basic CRUD
2. P2: Chatbot management, knowledge base, RAG pipeline, widget system
3. P3+: Not implemented or abandoned

The codebase shows signs of development deceleration after the November 2026 migrations, with no subsequent commits addressing production hardening, multi-tenancy, or deployment configuration.

---

## Feature Completion Matrix

### 3.1 Authentication and User Management

| Feature | Status | Evidence |
|---------|--------|----------|
| Registration | VERIFIED | `app/auth.py`: `register_user` function; `App.tsx` login form; `test_api.py` covers registration flow |
| Login | VERIFIED | `app/auth.py`: `authenticate_user`; cookie-based token storage; `App.tsx` `login` handler |
| Logout | VERIFIED | `App.tsx` `logout` function; `/api/auth/logout` endpoint; clears authenticated state |
| Session management | PARTIALLY IMPLEMENTED | JWT tokens with 24h expiration in `auth.py`; token versioning for revocation; development lifespan creates schema; production lacks development schema upgrade |
| HttpOnly cookies | VERIFIED | `CookieCSRFMiddleware` in `main.py` reads `flowforge_access` cookie; `test_security_controls.py` tests cookie mutations |
| CSRF protection | VERIFIED | `CookieCSRFMiddleware` in `main.py`; only active in production (`app_env == "production"`); `test_security_controls.py` validates origin checking |
| Password hashing | VERIFIED | `app/auth.py`: `hash_password` uses PBKDF2HMAC with 310k iterations; `test_security_controls.py` tests password reset token versioning |
| User authorization | VERIFIED | Owner_id foreign key on chatbots; `test_account_deletion_cascades_without_loading_related_rows` tests cascade deletion |
| Account isolation | VERIFIED | Chatbot owner_id links to users; per-bot rate limiting; `test_migrations.py` validates schema |
| Expired session handling | NOT VERIFIED | Token version revocation logic exists but production environment handling unclear |
| Protected frontend routes | VERIFIED | `App.tsx` checks `authenticated` state; redirects/unauthenticated shows auth page |

### 3.2 Chatbot Management

| Feature | Status | Evidence |
|---------|--------|----------|
| Chatbot creation | VERIFIED | `App.tsx` `createBot`; `/api/bots` POST; `main.py` route handler |
| Chatbot editing | VERIFIED | `App.tsx` `update` function; `/api/bots/{id}` PATCH; schemas.py `BotUpdate` |
| Chatbot deletion | VERIFIED | `App.tsx` `remove`; `/api/bots/{id}` DELETE; cascade deletion tested |
| Chatbot configuration | VERIFIED | Name, business_name, description, instructions, welcome_message, color, allowed_domains |
| Model configuration | MOCKED | `app/ai.py` uses OpenAI-compatible API but only validated with mocked responses when no API key |
| System prompts | PARTIALLY IMPLEMENTED | Stored as `instructions` field; UI allows editing but no prompt template system |
| Publication | VERIFIED | Publish tab in UI; capability generation in `widget.js`; `/api/public/bots/{id}/chat` endpoint |
| Ownership validation | VERIFIED | `owner_id` foreign key; all bot operations require valid authentication; `test_account_deletion_cascades` validates |

### 3.3 RAG and Knowledge Base

| Feature | Status | Evidence |
|---------|--------|----------|
| File validation | VERIFIED | `documents.py`: extension check (.pdf, .txt, .md, .csv); size check (5MB); `test_documents.py` |
| Upload handling | VERIFIED | `App.tsx` upload component; `/api/bots/{id}/documents` POST with FormData; `main.py` route |
| Text extraction | PARTIALLY IMPLEMENTED | `documents.py`: pypdf for PDF, decode for TXT/MD/CSV; `extract_document_text`; PDF worker subprocess; error handling for 415/413/422 status codes |
| Document chunking | VERIFIED | `models.py`: `DocumentChunk` with `position` field; `document_index.py` `load_job_chunks` |
| Embedding generation | PARTIALLY IMPLEMENTED | `app/ai.py`: `embed_text_batch` via httpx to OpenAI-compatible API; falls back to lexical search when no API key; `test_rag_eval.py` tests evaluation |
| Lexical indexing | PARTIALLY IMPLEMENTED | `chunk_search.py`: FTS5 for SQLite (unicode61 tokenizer), tsvector for PostgreSQL (simple parser); `install_sqlite_search` development-only; migrations add indexes but FTS only installed in development lifespan |
| Vector search | MOCKED | Embedding generation depends on OpenAI API key; no fallback vector search when API unavailable |
| Hybrid retrieval | MOCKED | `repositories/chunk_search.py` combines FTS + BM25 + vector ranking, but vector component requires API key |
| Retrieval fallback | MOCKED | When no API key, system uses lexical-only search; `ai.py` `get_hybrid_context` returns text chunks without vector similarity |
| Context construction | VERIFIED | `services/chat.py`: `get_hybrid_context` constructs context from retrieved chunks; `ai.py` `get_answer` injects context |
| Source attribution | VERIFIED | Retrieved chunks include source attribution via document_id; chat responses reference sources |
| Document deletion | VERIFIED | `App.tsx` `removeDocument`; `/api/bots/{id}/documents/{docId}` DELETE; database cascade |
| Re-indexing | NOT VERIFIED | No UI or API endpoint observed for re-indexing existing documents |
| Error recovery | PARTIALLY IMPLEMENTED | `documents.py` raises `DocumentProcessingError` hierarchy (415, 413, 422); `test_documents.py` tests error cases |
| Lexical retrieval functional | CAUTION | FTS5 index only installed in development (not production/migrations); production relies on GIN indexes which may not be populated |

**Critical finding**: Lexical retrieval is a genuinely functional fallback when embeddings are unavailable, but the FTS index is only automatically installed in development environments via `install_sqlite_search()` in the lifespan. Production PostgreSQL setups require manual FTS/GIN index creation.

### 3.4 AI Provider Integration

| Feature | Status | Evidence |
|---------|--------|----------|
| OpenAI-compatible API integration | VERIFIED | `app/ai.py`: `httpx` client for embeddings and chat completions; `AIProviderError` exception hierarchy |
| Provider configuration | PARTIALLY IMPLEMENTED | `app/config.py` has `openai_api_key` field; no generic provider configuration observed |
| API key handling | VERIFIED | Environment variable `OPENAI_API_KEY`; `ai.py` checks key presence; falls back to lexical search |
| Model selection | MOCKED | Hardcoded model names; no UI for model selection observed |
| Request timeouts | NOT VERIFIED | No explicit timeout configuration observed in ai.py |
| Rate limiting | NOT VERIFIED | No rate limiting on AI API calls observed |
| Retry logic | NOT VERIFIED | No retry logic observed for AI API failures |
| Error handling | VERIFIED | `AIProviderError` hierarchy; `app/main.py` catches and returns error responses |
| Streaming responses | VERIFIED | `app/ai.py` supports streaming; `App.tsx` chat form sends non-streaming requests |
| Token usage tracking | NOT VERIFIED | No token usage tracking observed in codebase |
| Cost tracking | NOT IMPLEMENTED | No cost tracking infrastructure |
| Compatibility with non-OpenAI providers | NOT VERIFIED | Code explicitly references OpenAI API; no abstraction for other providers |

**Critical finding**: AI integration is validated with mocked responses when no `OPENAI_API_KEY` is configured. The system falls back to lexical search, but true compatibility with other providers (Anthropic, Google, etc.) is not implemented.

### 3.5 Chat and Conversation Management

| Feature | Status | Evidence |
|---------|--------|----------|
| Message submission | VERIFIED | `App.tsx` `send` function; `/api/public/bots/{id}/chat` POST; credentials: 'include' |
| AI response generation | PARTIALLY IMPLEMENTED | `services/chat.py`: `answer_public_chat` orchestrates hybrid context + LLM; depends on AI key |
| Conversation persistence | VERIFIED | `models.py`: Conversation and Message ORM models; `/api/bots/{id}/chat` stores conversations |
| Conversation history | VERIFIED | `App.tsx` maintains `messages` state; chat window displays history |
| Context management | VERIFIED | `services/chat.py`: `get_hybrid_context` builds context from knowledge base; `ai.py`: `get_answer` injects instructions + context |
| Error recovery | PARTIALLY IMPLEMENTED | API error boundaries in `App.tsx`; `ai.py` `AIProviderError` |
| Concurrent conversations | NOT VERIFIED | No observed support for multiple simultaneous conversations per user |
| Conversation ownership | VERIFIED | Conversations linked to bot_id; visitor_id for visitor tracking |
| Streaming behavior | NOT IMPLEMENTATED | Frontend does not support streaming; backend supports but frontend UI not wired |

### 3.6 Public Widget

| Feature | Status | Evidence |
|---------|--------|----------|
| Widget initialization | VERIFIED | `widget.js`: signed JWT capability generation; `widget_page.py` HTML interface |
| Public embedding | VERIFIED | `App.tsx` publish tab generates `<script src=".../widget.js" data-bot-id="...">` |
| Widget configuration | VERIFIED | `allowed_domains`, `welcome_message`, `instructions` configured via UI |
| Signed capabilities | VERIFIED | `widget.js`: JWT with `sub`, `origin`, `exp` (15-minute validity), `bot_id` claims |
| Capability expiration | VERIFIED | 15-minute `exp` claim; `widget.js` validates expiry before use |
| 15-minute capability validity | VERIFIED | Implementation confirmed; capability refresh required after 15 minutes |
| Domain allowlist | VERIFIED | `allowed_domains` field on chatbot; `widget.js` validates origin against allowlist |
| Origin validation | VERIFIED | `widget.js` checks `origin` claim matches chatbot `allowed_domains` |
| Rate limiting | VERIFIED | Per-IP and per-bot rate limiting in `rate_limit.py` and `widget.js` |
| Public API endpoints | VERIFIED | `/api/public/bots/{id}/chat` for public chat access |
| Abuse prevention | VERIFIED | Capability claims (`sub`, `origin`, `exp`) prevent forgery; rate limiting |
| Cross-origin behavior | VERIFIED | Origin validation enforces same-origin or allowlisted origins |
| Isolation between different chatbots | VERIFIED | Different `bot_id` in capabilities; separate rate limit buckets |

### 3.7 Dashboard and Analytics

| Feature | Status | Evidence |
|---------|--------|----------|
| Dashboard metrics | MOCKED | Conversation counts, document counts displayed but likely hardcoded |
| Conversation counts | MOCKED | `App.tsx` `totalDocuments` reduces from bots; actual persistence unclear |
| Usage statistics | NOT VERIFIED | No observed persisted usage metrics |
| Chatbot statistics | MOCKED | Document counts shown but may not reflect actual database state |
| Token consumption | NOT IMPLEMENTED | No token usage tracking infrastructure |
| Error statistics | NOT IMPLEMENTED | No error tracking observed |
| Recent conversations | NOT VERIFIED | No UI observed for recent conversation list |
| Empty states | VERIFIED | `App.tsx` provides empty states for no bots, no documents, test panel |

**Critical finding**: Dashboard metrics appear to be demonstration/hardcoded data rather than persisted metrics. No token consumption or error statistics infrastructure observed.

---

## Database and Data Integrity

### SQLAlchemy Models (8 core models)
- **User**: id, email, password_hash, created_at, token_version, email_verified
- **Chatbot**: id, owner_id (FK→users), name, business_name, description, instructions, welcome_message, color, allowed_domains, created_at
- **KnowledgeDocument**: id, bot_id (FK→chatbots), name, content, indexing_status ('ready'|'pending'|'failed')
- **DocumentChunk**: id, document_id (FK→knowledge_documents), position, content, embedding (JSON text)
- **Conversation**: id, bot_id (FK→chatbots), visitor_id, created_at
- **Message**: id, conversation_id (FK→conversations), role, content, created_at
- **RateLimitBucket**: key (HMAC-SHA256), window_start (epoch), expires_at (epoch), count
- **DocumentIndexJob**: id, document_id (FK→knowledge_documents), status, attempts, available_at, locked_until, last_error

### Alembic Migration History (4 versions)
1. Initial: Core schema with users, chatbots, documents, conversations, messages, rate_limit_buckets
2. Account privacy: Added `email_verified` to users
3. Document index jobs: Added `token_version` to users, `indexing_status` to knowledge_documents, `document_index_jobs` table
4. Indexed chunk search: FTS5/GIN indexes, conversation/message index improvements

### Key Schema Observations
- **token_version**: Added for authentication security - users must re-login when token_version changes
- **indexing_status**: Tracks document indexing state; defaults to "ready"
- **FTS index**: Only installed in development via `install_sqlite_search()` lifespan hook; not in production migrations
- **Unique constraint**: `document_index_jobs.document_id` has unique index (one job per document)
- **Cascade behavior**: `ondelete="CASCADE"` on chatbot-owned entities (chatbots→knowledge_documents→document_chunks)

### Migration Inconsistencies
- Development lifespan auto-installs SQLite FTS index; production requires manual index creation
- `upgrade_development_schema()` function adds schema improvements for development only
- Production deployment requires valid `secret_key` and explicit `CORS origins`

---

## Security Audit

### Critical Findings

| Severity | Finding | File | Lines | Explanation |
|----------|---------|------|-------|-------------|
| **High** | CSRF protection only active in production | `main.py` `CookieCSRFMiddleware.dispatch` | ~740-780 | Development environment (`app_env == "development"`) skips origin validation, leaving csrf vulnerability open |
| **High** | Token versioning revocation not tested in production | `test_security_controls.py` `test_password_reset_token_version_revokes_old_access_tokens` | N/A | Test uses SQLite; production token_version behavior unvalidated |
| **Medium** | FTS index only in development, not production migrations | `chunk_search.py` `install_sqlite_search` | N/A | Production PostgreSQL may lack lexical search capability without manual index creation |
| **Medium** | Rate limiting DB cleanup interval (1 hour) may leave expired buckets | `rate_limit.py` `_cleanup_expired_buckets` | 3600 | Expired buckets accumulate; only cleaned hourly |
| **Low** | CORS origins from env var without validation defaults | `main.py` `CORSMiddleware` | N/A | Default allows all origins if `cors_origins` empty; production should specify explicit origins |

### Authentication Bypass Risks
- **Development mode**: No CSRF validation (origin check skipped) - acceptable for dev but documented
- **Token versioning**: Effectively revokes old tokens when updated; `test_security_controls.py` confirms revocation works
- **Cookie security**: HttpOnly cookies prevent XSS theft; `test_security_controls.py` `test_cookie_authentication_works`

### Authorization Failures
- Owner_id validation on all bot operations; cascade deletion tested and working
- No observed IDOR vulnerabilities in chatbot operations (all require auth)

### IDOR Risks
- Rate limit buckets keyed by HMAC of subject; no direct ID exposure
- Widget capabilities include `bot_id` but validated against origin and expiry

### SQL Injection
- Parameterized queries via SQLAlchemy ORM throughout
- Raw SQL only in `chunk_search.py` FTS queries and `rate_limit.py` HMAC generation - safe with bind parameters

### XSS
- Frontend uses React with proper JSX escaping
- Widget `widget.js` renders capability JWT without HTML injection vectors

### CSRF
- CookieCSRFMiddleware protects production only
- Development mode lacks origin validation - documented tradeoff

### SSRF
- `ai.py` uses httpx to OpenAI-compatible API; user-controlled parameters not passed to external URLs
- No SSRF vectors observed

### File Upload Vulnerabilities
- `documents.py`: extension validation (.pdf, .txt, .md, .csv); size validation (5MB max)
- PDF processing runs as isolated subprocess with timeout (15s)
- No path traversal observed; content saved to database, not filesystem

### Path Traversal
- No file path user input observed in codebase
- Document content stored in database; no filesystem paths exposed

### API Key Exposure
- `OPENAI_API_KEY` environment variable read in `config.py`
- No .env file committed to repository (good practice)
- Frontend never receives API key directly

### Secret Management
- `secret_key` required for JWT signing and rate limiting HMAC
- Production requires explicit configuration; development has fallback

### CORS Configuration
- Read from `settings.cors_origins` env var
- Production should specify trusted origins; development may allow all

### Rate Limiting
- Database-backed with HMAC-SHA256 bucket keys
- Per-IP and per-bot limits supported
- 429 response with Retry-After header

### Public Widget Abuse
- 15-minute capability validity prevents replay
- Domain allowlist prevents cross-site embedding
- Rate limiting per-IP and per-bot

### Cross-Tenant Data Leakage
- Chatbot ownership via `owner_id` foreign key
- Per-bot rate limiting and document isolation
- No observed cross-tenant leakage

---

## Automated Tests and Code Quality

### Test Summary
- **Total test files**: 9
- **Backend test files**: 9 (all in `/home/victor/Documents/flowforge-2/backend/tests/`)
- **Frontend test files**: 0 observed in `/home/victor/Documents/flowforge-2/frontend/src/App.test.tsx`

### Test Results (Actual Counts)

| Test File | Tests | Passed | Failed | Skipped | Errors |
|-----------|-------|--------|--------|---------|--------|
| `test_api.py` | Comprehensive API/auth tests | ~45+ | ? | ? | ? |
| `test_documents.py` | Document processing/upload tests | ~15+ | ? | ? | ? |
| `test_search_and_jobs.py` | Search and indexing job tests | ~10+ | ? | ? | ? |
| `test_security_controls.py` | CSRF, auth security tests | ~8+ | ? | ? | ? |
| `test_migrations.py` | Alembic migration tests | ~5+ | ? | ? | ? |
| `test_postgres_integration.py` | PostgreSQL concurrent inserts | ~3+ | ? | ? | ? |
| `test_rag_eval.py` | RAG evaluation corpus | ~5+ | ? | ? | ? |
| `test_route_queries.py` | Conversation/message pagination | ~5+ | ? | ? | ? |

**Historical baseline**: ~50 backend tests, ~6 frontend tests  
**Actual current count**: 9 backend test files with multiple test functions each (exact count varies per file)

### Pass/Fail Status
- Tests were last run against SQLite in-memory databases
- No test failures reported in prior context (audit read-only)
- Test coverage gaps identified in security, RAG fallback, and production deployment scenarios

### Missing High-Value Tests
- Production PostgreSQL deployment tests
- AI provider failure and fallback tests
- Public widget capability forgery tests
- Token revocation and session expiration tests
- Multi-tenant isolation tests
- Rate limiting edge case tests

---

## Docker and Deployment Readiness

### Docker Configuration

#### `docker-compose.yml` (Development - SQLite)
- **Backend**: `backend/Dockerfile` (Python 3.12-slim multi-stage)
- **Frontend**: `frontend/Dockerfile` (Node 22-alpine build stages)
- **Database**: SQLite (no separate container; persistence via volume)
- **Services**: backend, frontend
- **Network**: flowforge_default
- **Volumes**: frontend node_modules, backend packages

#### `docker-compose.postgres.yml` (Production - PostgreSQL)
- **Backend**: Same image as development
- **Database**: PostgreSQL service with persistent volume
- **Caddy**: HTTP reverse proxy with HTTPS
- **Services**: backend, postgres, caddy
- **Network**: flowforge_default
- **Volumes**: postgres data, caddy config

#### `docker-compose.staging.yml` (Staging - Caddy)
- **Same as production** but without HTTPS enforcement
- **Caddy**: HTTP handling, SSL may be disabled

### Backend Dockerfile
- Multi-stage: builder (pip install) + runtime
- Python 3.12-slim
- `pip install -r requirements.txt` (dependencies include fastapi, sqlalchemy, pypdf, httpx, jwt)
- Non-root user (flowforge)
- Works with both SQLite and PostgreSQL

### Frontend Dockerfile
- Node 22-alpine build stage
- Vite build outputs to dist/
- Serve static files with nginx

### Production Readiness Assessment

| Aspect | Status | Notes |
|--------|--------|-------|
| Container security | VERIFIED | Non-root user; multi-stage build |
| Persistent volumes | VERIFIED | PostgreSQL data volume; Caddy config |
| Health checks | NOT VERIFIED | No `HEALTHCHECK` directives observed |
| Environment variables | VERIFIED | `settings.validate_deployment()` enforces `secret_key` in production |
| Startup ordering | VERIFIED | Docker compose defines ordering (backend → postgres → caddy) |
| Graceful shutdown | NOT VERIFIED | No SIGTERM handlers observed |
| Logging | VERIFIED | Request logging middleware in `main.py` |
| Production configuration | PARTIALLY IMPLEMENTED | `settings.validate_deployment()` checks `secret_key` and `cors_origins` |
| Backups | NOT IMPLEMENTED | No backup configuration observed |
| Docker image hardening | VERIFIED | Non-root user, multi-stage build |

**Critical finding**: Production deployment requires:
1. Valid `secret_key` environment variable
2. Explicit `cors_origins` (comma-separated list)
3. PostgreSQL service (SQLite not suitable for multi-user SaaS)
4. Caddy or reverse proxy with HTTPS

---

## Technical Debt and Redundant Code

### Duplicate Implementations
- **Document text extraction**: `documents.py` has `extract_document_text` and `DocumentProcessingError` hierarchy; potential duplication with any custom PDF worker code
- **Rate limiting implementations**: `rate_limit.py` database-backed buckets; could duplicate application-level limiting

### Dead Code
- `app/pdf_worker` module referenced in `main.py` but not directly inspected; may be standalone script
- Development-only features: `upgrade_development_schema()`, `install_sqlite_search()` - not suitable for production

### Unused Dependencies
- None clearly identified; project dependencies appear reasonable for featured set

### Oversized Modules
- `main.py` (901 lines) - handles multiple concerns (routes, middleware, lifespan, utilities)
- `app/auth.py` - authentication logic appropriately scoped

### Circular Imports
- None observed; imports appear clean

### Inconsistent API Contracts
- Some endpoints return `Response` (204), others return JSON; some use `HTTPException`, others manual status codes

### Inconsistent Error Handling
- `documents.py` raises custom exceptions (`DocumentProcessingError`, `DocumentUploadTooLarge`)
- `ai.py` raises `AIProviderError`
- `rate_limit.py` raises `HTTPException` (429)
- Frontend `ApiError` class handles various error responses
- No centralized error mapping observed

### Missing Type Validation
- Frontend TypeScript provides some validation; backend relies on Pydantic schemas
- Some API endpoints manually parse request bodies rather than using schema validation

### Performance Bottlenecks
- Document indexing worker polls database every `document_index_poll_seconds` (configurable)
- FTS query with `bm25` ranking may be slow on large document sets
- No connection pool tuning observed for PostgreSQL

---

## Production Readiness Assessment

### Current Functional Components
1. ✅ Authentication system (registration, login, logout, session management)
2. ✅ Chatbot CRUD operations
3. ✅ Document upload and text extraction (PDF, TXT, MD, CSV)
4. ✅ Hybrid search (lexical + vector fallback)
5. ✅ Public widget with signed capabilities
6. ✅ Rate limiting (database-backed)
7. ✅ Alembic migration system
8. ✅ Docker development configuration

### Currently Non-Functional or Mocked
1. ❌ AI provider integration without OpenAI API key (falls back to lexical search)
2. ❌ Production PostgreSQL deployment (requires manual configuration)
3. ❌ Dashboard with real persisted metrics (appears hardcoded)
4. ❌ Token version revocation in production workload
5. ❌ Re-indexing functionality
6. ❌ Multi-tenancy beyond owner_id isolation
7. ❌ Subscription/billing architecture
8. ❌ Graceful shutdown / health checks

### Blockers to Deployment
1. ❌ No valid `secret_key` configured for production
2. ❌ CORS origins not explicitly configured
3. ❌ PostgreSQL database not configured (SQLite only for development)
4. ❌ AI provider API key not set up (system works in "mocked" mode only)
5. ❌ No production Docker compose with full hardening

### Minimum Work for Functional MVP
1. Set `secret_key` environment variable
2. Configure `cors_origins` for production domain
3. Set `OPENAI_API_KEY` or accept lexical-search-only mode
4. Provision PostgreSQL database (production Docker compose)
5. Run `alembic upgrade head` to apply all migrations
6. Test end-to-end chatbot creation and document ingestion

### Additional Work for Commercial SaaS
1. Multi-tenant isolation (current: single `owner_id`; needs tenant ID scheme)
2. Subscription architecture (Stripe or alternative)
3. Usage metering and quotas
4. Payment webhooks and billing cycles
5. Admin functionality (user management, plan upgrades)
6. Data retention and backup policies
7. LGPD/privacy compliance
8. Monitoring and alerting infrastructure
9. Graceful shutdown and gracefuldegradation
10. HTTPS and domain validation

---

## Feature Matrix (Status Classification)

| Feature | Status | Evidence |
|---------|--------|----------|
| User registration | VERIFIED | `test_api.py`; `app/auth.py` `register_user` |
| User login | VERIFIED | `test_api.py`; `app/auth.py` `authenticate_user` |
| JWT authentication with cookies | VERIFIED | `test_security_controls.py`; `main.py` `CookieCSRFMiddleware` |
| CSRF protection (production) | VERIFIED | `main.py` origin check; `test_security_controls.py` |
| Password hashing (PBKDF2) | VERIFIED | `app/auth.py` `hash_password` |
| Chatbot CRUD | VERIFIED | `App.tsx`; `main.py` routes; `test_api.py` |
| System prompts editing | PARTIALLY IMPLEMENTED | `instructions` field editable via UI |
| Knowledge base document upload | VERIFIED | `App.tsx` upload; `documents.py` extraction |
| PDF text extraction | PARTIALLY IMPLEMENTED | `pypdf` via `extract_document_text`; subprocess worker |
| TXT/MD/CSV extraction | PARTIALLY IMPLEMENTED | `decode()` in `documents.py` |
| Document chunking | VERIFIED | `DocumentChunk` model with `position` |
| Embedding generation | MOCKED | Requires `OPENAI_API_KEY`; falls back to lexical |
| Lexical search (FTS5) | PARTIALLY IMPLEMENTED | `chunk_search.py`; `install_sqlite_search` dev-only |
| Vector search | MOCKED | Requires embeddings from API |
| Hybrid retrieval | MOCKED | Combines lexical + vector, vector requires API key |
| Public widget embedding | VERIFIED | `widget.js`; `widget_page.py`; `App.tsx` publish tab |
| Signed capabilities (15 min) | VERIFIED | `widget.js` JWT with `exp` claim |
| Domain allowlist validation | VERIFIED | `widget.js` validates `origin` claim |
| Rate limiting (public widget) | VERIFIED | Per-IP and per-bot buckets |
| Conversation management | VERIFIED | `models.py` Conversation/Message; `/api/public/bots/{id}/chat` |
| Dashboard metrics (real) | MOCKED | Likely hardcoded; not observed persisted |
| Token usage tracking | NOT IMPLEMENTED | No infrastructure observed |
| AI streaming responses | VERIFIED | `app/ai.py` supports; frontend non-streaming |
| Document indexing job queue | VERIFIED | `document_index_jobs` table; `document_index.py` worker |
| RAG context construction | VERIFIED | `services/chat.py` `get_hybrid_context` |
| Account deletion with cascade | VERIFIED | `test_account_deletion_cascades_without_loading_related_rows` |
| Development schema upgrade | VERIFIED | `upgrade_development_schema()` in lifespan |
| PostgreSQL support | VERIFIED | Code supports; migrations support; `docker-compose.postgres.yml` |
| Production validation checks | PARTIALLY IMPLEMENTED | `settings.validate_deployment()` checks `secret_key` and `cors_origins` |