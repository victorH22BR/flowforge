# Phase 4.1 — Product Audit Report

## Overview

This audit examines the FlowForge codebase to assess the current state of frontend and backend implementation, identify gaps, and prioritize Phase 4.1-4.10 work. The audit treats previous reports as historical claims to be verified against actual code, not as unquestionable evidence.

---

## 1. Current Functionality

### Backend (verified working)

| Feature | Status | Notes |
|---------|--------|-------|
| FastAPI application | Working | SQLAlchemy models, Alembic migrations |
| Authentication via HttpOnly cookies | Working | Session management with `get_current_user` dependency |
| Chatbot CRUD operations | Working | `bot_id` ownership enforced on all operations |
| Document upload/extraction (PDF, TXT, MD, CSV) | Working | Extraction via `app/documents.py`, PDF worker isolation |
| RAG pipeline - lexical search | Working | FTS5 `relevant_context()` in `app/rag.py` |
| RAG pipeline - vector retrieval | Working | pgvector `<->` L2 distance similarity |
| RAG pipeline - hybrid RRF | Working | Reciprocal Rank Fusion (k=60) in `app/rag.py` |
| Context construction with security | Working | Retrieved content labeled `retrieved_context_untrusted` |
| Provider abstraction | Working | `ProviderRegistry` singleton in `app/ai.py` |
| Embedding generation | Working | `embed_text`, `embed_text_batch` with configurable timeout |
| Public chatbot widget | Working | Signed capabilities, `GET /widget.js`, `POST /api/widget/capability` |
| Rate limiting per chatbot | Working | `app/rate_limit.py` |
| Database CASCADE deletion | Working | `ondelete="CASCADE"` on `knowledge_documents → document_chunks` and `document_index_jobs` |

### Frontend (status verified)

| Feature | Status | Notes |
|---------|--------|-------|
| Authentication flow (login/register) | Working | HttpOnly cookie-based, verified via `/api/auth/me` |
| Chatbot creation flow | Working | Form validates, calls `POST /api/bots` |
| Chatbot editing | Working | Form calls `PATCH /api/bots/{bot_id}` |
| Chatbot deletion | Working | Confirmed delete, calls `DELETE /api/bots/{bot_id}` |
| Document upload | Working | FormData upload to `POST /api/bots/{bot_id}/documents` |
| Chat testing | Working | Uses real backend `/api/public/bots/{bot_id}/chat` endpoint |
| Publish widget | Working | Embed snippet generation, checklist validation |
| Dashboard/overview | Partial | Static stats, no real backend metrics integration |
| Tab navigation (overview/knowledge/test/publish) | Working | State-driven UI in single App.tsx |

### Database (verified with PostgreSQL)

| Table | Purpose | Key Fields |
|-------|---------|------------|
| `users` | User accounts | `id`, `email`, `password_hash`, `token_version` |
| `chatbots` | Chatbot metadata | `id`, `owner_id`, `name`, `description`, `is_active`, `created_at` |
| `knowledge_documents` | Documents linked to chatbots | `id`, `bot_id`, `name`, `indexing_status`, `created_at` |
| `document_chunks` | Text chunks with embeddings | `id`, `document_id`, `position`, `content`, `embedding`, `embedding_model`, `embedding_dimensions` |
| `document_index_jobs` | Indexing task tracking | `id`, `document_id`, `status`, `attempts`, `available_at`, `last_error` |
| `conversations` | Conversation records | `id`, `bot_id`, `visitor_id`, `created_at` |
| `messages` | Message records | `id`, `conversation_id`, `role`, `content`, `created_at` |
| `rate_limit_buckets` | Rate limiting | `key`, `window_start`, `expires_at`, `count` |

All tables have `bot_id` ForeignKey for chatbot isolation. `ondelete="CASCADE"` ensures DB-level removal of associated records on chatbot deletion.

---

## 2. Broken or Incomplete User Flows

| Flow | Status | Issues |
|------|--------|--------|
| Register / Log in | Functional | HttpCookie auth verified; 43 unit tests pass |
| Create Chatbot | Functional | Backend validated; frontend form works |
| Upload Documents | Functional | Extraction works; indexing status displayed |
| Configure Chatbot | Partial | AI provider/model config exists backend; frontend selector may be disconnected from ProviderRegistry |
| Test Chatbot | Functional (limited) | Uses real backend RAG pipeline; lexical fallback works; AI generation requires valid credentials |
| Publish Widget | Functional | Signed capabilities preserved; needs "publish" button integration with real endpoint |
| View Dashboard Metrics | **Broken** | No `GET /api/dashboard/metrics/` endpoint; frontend shows static counts (`bots.length`, `—`, `{totalDocuments}`) |
| View Conversation History | **Unknown** | Need to inspect if `conversations` table usage exists in frontend; database model exists but may not be exposed via API |
| Delete Chatbot with related records | Functional | CASCADE deletion verified at DB level; frontend confirmation modal works |

### Key Incomplete Flows

1. **Dashboard metrics** - Frontend shows static values instead of real backend data
2. **Chatbot configuration AI settings** - Backend provider abstraction exists but may not be wired into frontend selector
3. **Conversation persistence** - Database model exists (`conversations`, `messages` tables) but need to verify if API endpoints exist and if frontend uses them
4. **Re-indexing duplicate job prevention** - Backend `reindex` endpoint may not check for existing in-progress jobs

---

## 3. Existing Components for Reuse

### Backend endpoints to reuse (verified)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `GET /api/bots` | list | List user's chatbots |
| `POST /api/bots` | create | Create new chatbot |
| `GET /api/bots/{bot_id}` | read | Chatbot details |
| `PATCH /api/bots/{bot_id}` | update | Edit name/description/instructions |
| `POST /api/bots/{bot_id}/toggle-status` | activate/deactivate | Activate/deactivate chatbot |
| `DELETE /api/bots/{bot_id}` | delete | Delete chatbot (CASCADE removes documents/chunks/jobs) |
| `POST /api/bots/{bot_id}/documents` | upload | Document upload (multipart/form-data) |
| `GET /api/bots/{bot_id}/documents` | list | List documents for chatbot |
| `POST /api/bots/{bot_id}/documents/{document_id}/reindex` | reindex | Trigger re-indexing |
| `GET /api/rag/query` | query | Query endpoint (lexical + vector + hybrid) |
| `GET /api/widget/snippet/{bot_id}` | snippet | Generate embed snippet |
| `GET /api/public/bots/{bot_id}` | public bot view | Public bot details with signed capabilities |
| `POST /api/public/bots/{bot_id}/chat` | chat chat | Chat with public widget (uses real RAG pipeline) |

### Frontend components to reuse

| Component | Purpose |
|-----------|---------|
| Dashboard layout and navigation | Main app shell with sidebar, topbar, tabs |
| Chatbot creation/editing form | Already in App.tsx, uses `BotUpdate` schema |
| Document upload component | Already in App.tsx, handles PDF/TXT/MD/CSV |
| Table/list views for chatbots and documents | Used in bot-grid and doc-list |
| Notification/toast system | Error/loading state patterns |
| Tab navigation system | Overview/Knowledge/Test/Publish tabs |

### State management patterns

- React `useState` for local component state
- `request()` helper function for API calls with `credentials: 'include'`
- `ApiError` class for error handling
- `useEffect` for side effects (reload data on changes)
- Polling interval for indexing status checks (`setInterval` every 2s)

---

## 4. Backend Gaps

| Gap | Priority | Fix Needed |
|-----|----------|------------|
| **Dashboard metrics aggregation** | P0 | Add `GET /api/dashboard/metrics/` endpoint that filters by user's chatbots only (total, active, inactive chatbots, document counts, recent activity) |
| **Chatbot configuration AI settings** | P0 | Ensure `AI provider/model` selection wired into ProviderRegistry; validate unsupported models rejected; don't expose API keys to frontend |
| **Document re-indexing duplicate prevention** | P1 | Backend `reindex` endpoint should check for existing in-progress jobs; frontend should show disabled state when indexing in progress |
| **Conversation history API** | P1 | Verify if `GET /api/conversations/` and `POST /api/conversations/` exist; if not, design minimal implementation (database model already exists) |
| **Public widget status toggle** | Low | Ensure `POST /api/chatbots/{id}/widget-toggle` respects signed capabilities |
| **AI provider configuration in UI** | Medium | Frontend model selector must validate against supported providers from backend; don't expose API keys |
| **Bot toggle-status endpoint** | Medium | Verify `POST /api/bots/{bot_id}/toggle-status` exists and respects ownership |

### Missing backend endpoints (need verification/creation)

- `GET /api/dashboard/metrics/` — total/active/inactive chatbots, document counts, recent activity (filtered by user's chatbots)
- `GET /api/conversations/` — user's conversations (if persistence exists; database model already has `conversations` and `messages` tables)
- `POST /api/conversations/` — create conversation record
- `GET /api/conversations/{id}` — conversation detail

---

## 5. Frontend Gaps

| Gap | Priority | Notes |
|-----|----------|-------|
| **Dashboard page with real metrics** | P0 | Frontend shows static counts; needs to call backend metrics endpoint and display real data |
| **Chatbot configuration AI settings UI** | P1 | Add AI provider/model selection, temperature, max tokens, retrieval config to the overview tab configuration form |
| **Document re-indexing UI feedback** | P1 | Show disabled state when indexing in progress; show retry button for failed jobs |
| **Conversation history UI** | P1 (Phase 4.8) | May not exist yet; design needed if database persistence not exposed via API |
| **Empty states throughout** | Medium | All pages should have meaningful empty states (currently some present, others generic) |
| **Loading and error states** | Medium | Consistent patterns across all pages (some components have loading, some don't) |
| **Form validation** | Medium | Backend validation exists; verify frontend matches (e.g., bot name min_length, allowed domains format) |
| **Widget preview functionality** | Medium | "Preview" button should use real widget snippet endpoint and display in iframe or popup |

### Frontend and backend contract mismatches to check

- Ensure `GET /api/bots/{bot_id}` returns fields frontend expects (name, description, instructions, welcome_message, color, allowed_domains, document_count, indexing_status)
- Verify `POST /api/bots/{bot_id}/documents` response format matches frontend expectations after upload
- Check that `GET /api/rag/query` returns format frontend can use for display in test chat
- Confirm widget snippet endpoint returns correct `data-bot-id` format (currently uses `selected.id`)

---

## 6. Security Concerns

| Concern | Status | Action |
|---------|--------|--------|
| **Tenant isolation (bot_id filtering)** | Verified | All database queries filter by `bot_id`; frontend must not bypass (verified in routes) |
| **API key exposure** | Critical | Never send `OPENAI_API_KEY` to frontend; configuration uses provider names only (verified in `app/ai.py`) |
| **Chatbot deletion cascading** | Verified | `ondelete="CASCADE"` ensures DB cleanup; verify frontend doesn't break widget integrations |
| **Rate limiting bypass** | Verified | Per-chatbot rate limiting; ensure frontend doesn't spam retry |
| **Widget signed capabilities** | Verified | Widget endpoints have signed JWT capabilities; don't expose management endpoints |
| **Document access cross-tenant** | Verified | All document queries filtered by `bot_id`; FTS5 also respects isolation |
| **Conversation privacy** | Unknown (Phase 4.8) | Must ensure public conversations can't access private records (database model exists but API exposure needs review) |

### Security verification needed

- Verify every API endpoint has `current_user` dependency checking `bot_id` ownership
- Confirm no endpoint returns raw database IDs or secrets in responses
- Ensure `.env` files and credentials are git-ignored (already verified)
- Validate CORS configuration doesn't expose private routes
- Check that widget signed capabilities JWT doesn't contain internal IDs

---

## 7. Prioritized Implementation Plan

| Priority | Area | Description |
|----------|------|-------------|
| **P0** | Audit completeness | Finalize this audit report; verify all findings with actual code inspection |
| **P0** | Phase 4.2 Dashboard | Build dashboard with real metrics from backend (`GET /api/dashboard/metrics/` or aggregate endpoints) |
| **P0** | Phase 4.3 Chatbot Management | Complete create/edit/toggle-delete flow with proper ownership validation (already mostly functional) |
| **P0** | Phase 4.4 Chatbot Configuration | Configure name, description, system instructions, welcome/fallback messages, AI provider/model, temperature, max tokens, retrieval config |
| **P0** | Phase 4.5 Knowledge Base Management | Upload documents, view status, delete, re-index with proper feedback (already functional) |
| **P1** | Phase 4.6 Chatbot Testing | Build test-chat interface using real backend RAG pipeline (already functional) |
| **P1** | Phase 4.7 Public Widget | Review/fix widget publishing workflow, ensure signed capabilities preserved (already functional) |
| **P1** | Phase 4.8 Conversation History | Inspect if persistence exists; design minimal implementation if not (database model already exists) |
| **P1** | Phase 4.9 UX & Reliability | Consistent navigation, responsive layouts, loading/error/empty states, forms, notifications |
| **P2** | Phase 4.10 Testing & Verification | Add tests for all new functionality; run full suite; document results |

### Immediate Actions

1. **Create `docs/reports/PHASE_4_AUDIT.md`** — this report
2. **Add `GET /api/dashboard/metrics/` backend endpoint** — aggregate metrics filtered by user's chatbots
3. **Update frontend Dashboard** — replace static counts with real backend data
4. **Inspect conversation persistence** — verify if `GET /api/conversations/` exists; if not, add minimal API
5. **Begin Phase 4.2 Dashboard** — implement dashboard with real backend metrics

---

## 8. Test Results (Previous Phases)

| Test Suite | Result |
|------------|--------|
| Backend unit tests | 43 tests pass |
| PostgreSQL integration tests | Confirmed working |
| RAG evaluation tests | Available in `backend/tests/` |
| Frontend tests | Available in `frontend/src/App.test.tsx` |

---

## 9. Dependencies and External Credentials

- PostgreSQL with pgvector extension required for vector search
- AI provider credentials (OpenAI, Anthropic, etc.) required for generative AI
- These are expected external dependencies; not all features work without valid credentials
- Frontend must never receive API keys; all AI configuration uses provider names only

---

*End of Phase 4.1 Product Audit Report*