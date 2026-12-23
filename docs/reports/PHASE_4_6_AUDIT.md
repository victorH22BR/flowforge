# Phase 4.6 — Chat Playground Audit Report

**Date**: 2025-01-04  
**Repository**: `/home/victor/Documents/flowforge-2`  
**Phase**: 4.6 — Chat Playground Implementation  

---

## 1. Current Repository State

### Git Status
- Working tree clean (no uncommitted changes)
- All previous Phase 4.4 and 4.5 implementation committed
- 63 backend tests passing, 4 skipped
- 6 frontend tests passing
- Frontend production build successful

### Key Files Inspected

| File | Purpose | Status |
|------|---------|--------|
| `backend/app/ai.py` | AI provider abstraction, embeddings, chat completion | Complete |
| `backend/app/rag.py` | Vector retrieval, lexical fallback, RRF hybrid retrieval | Complete |
| `backend/app/main.py` | Public chat endpoint (`/api/public/bots/{bot_id}/chat`) | Complete |
| `backend/app/models.py` | `Chatbot`, `Conversation`, `Message`, `KnowledgeDocument`, `DocumentChunk` | Complete |
| `backend/app/schemas.py` | `ChatRequest`, `ChatOut`, `BotOut` (with config fields) | Complete |
| `backend/app/document_index.py` | Document indexing worker with job queue | Complete |
| `frontend/src/App.tsx` | Main React app with tabs (overview, knowledge, test, publish) | Partial — test tab is placeholder |
| `frontend/src/style.css` | Styling for all components | Complete |

---

## 2. Existing Chat Functionality Analysis

### 2.1 Public Chat Endpoint (`/api/public/bots/{bot_id}/chat`)
**Location**: `backend/app/main.py:1097-1188`

**Current Implementation**:
- **Authentication**: Optional (uses `get_optional_user`), validates public origin via capability
- **Rate Limiting**: IP-based (per-minute) and bot-based (daily)
- **Conversation Persistence**: Creates `Conversation` + `Message` records in database
- **History**: Loads last 6 messages from conversation
- **RAG Pipeline**: Uses `hybrid_chunk_context` with pre-loaded chunks from `bot.documents`
- **AI Generation**: Uses `generate_answer()` with bot's saved config (instructions, ai_model, temperature, max_response_tokens)
- **Error Handling**: Returns 503 on `AIProviderError` with `Retry-After: 30`

**Key Code Path**:
```python
# Load bot with documents and chunks
bot = db.scalar(
    select(Chatbot)
    .options(selectinload(Chatbot.documents).selectinload(KnowledgeDocument.chunks))
    .where(Chatbot.id == bot_id)
)

# Build persisted_chunks from first chunk per document
for document in bot.documents:
    for chunk in document.chunks:
        embedding = json.loads(chunk.embedding) if chunk.embedding else None
        content = chunk.content.split(".", 1)[0] + "." if "." in chunk.content else chunk.content
        persisted_chunks.append((content, embedding))
        break  # Only first chunk per document

# Get context via hybrid_chunk_context
context = await hybrid_chunk_context(data.message, persisted_chunks)

# Generate answer using bot config
answer = await generate_answer(
    bot.instructions,
    data.message,
    context,
    history,
    ai_model=bot.ai_model,
    temperature=bot.temperature,
    max_tokens=bot.max_response_tokens,
)
```

### 2.2 AI Provider Abstraction (`backend/app/ai.py`)

**Core Functions**:
- `AIProvider` base class with `generate_answer()` and `embed_text()`
- `OpenAIProvider` implementation
- `ProviderRegistry` for managing multiple providers
- `generate_answer()` — Direct OpenAI API call with system prompt, history, and context
- `hybrid_context()` / `hybrid_chunk_context()` — Lexical + vector RRF retrieval
- `embed_text()` / `embed_text_batch()` — Embedding generation with caching

**Configuration Used**:
- `bot.instructions` → system prompt
- `bot.ai_model` → model parameter (default: `settings.openai_model`)
- `bot.temperature` → temperature (default: 0.4)
- `bot.max_response_tokens` → max_tokens (default: `settings.ai_max_output_tokens`)

### 2.3 RAG Pipeline (`backend/app/rag.py`)

**Functions**:
- `retrieve_similar_chunks()` — Vector similarity search (L2 distance, Python fallback)
- `retrieve_lexical_chunks()` — ILIKE keyword search
- `retrieve_hybrid_chunks()` — Combines both via RRF
- `reciprocal_rank_fusion()` — RRF algorithm (k=60)

**Isolation**: All queries filter by `KnowledgeDocument.bot_id == chatbot_id` and `indexing_status == "ready"`

---

## 3. Frontend Analysis

### 3.1 Current Test Tab (`frontend/src/App.tsx:856-896`)
**Status**: Placeholder implementation using **public** chat endpoint

```tsx
const send = async (event: FormEvent) => {
  // Uses /api/public/bots/{selected.id}/chat
  const response = await fetch(`${API}/api/public/bots/${selected.id}/chat`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message: text, visitor_id: 'dashboard-test', conversation_id: conversation }),
  })
  // ...
}
```

**Issues**:
- Uses public endpoint (no ownership validation for authenticated user)
- Hardcoded `visitor_id: 'dashboard-test'`
- No source references display
- No retrieval metadata (mode, fallback status)
- No conversation reset confirmation
- Error handling shows error as assistant message

### 3.2 Tab Structure
Tabs available: `overview`, `knowledge`, `test`, `publish`
- `test` tab exists but is a visual prototype
- Need authenticated playground endpoint

---

## 4. Required Implementation for Phase 4.6

### 4.1 Backend — New Authenticated Playground Endpoint

**Suggested Endpoint**: `POST /api/bots/{bot_id}/playground/chat`

**Requirements**:
- Require authenticated user (use `get_current_user` dependency)
- Verify chatbot ownership (`bot.user_id == user.id`)
- Use chatbot's saved configuration (same as public chat)
- Invoke actual RAG pipeline (reuse `hybrid_chunk_context` or `retrieve_hybrid_chunks`)
- Return source references and retrieval metadata
- Handle conversation context (temporary, session-based)
- Apply rate limiting (separate from public limits)
- Handle all error cases gracefully

**Response Contract**:
```json
{
  "answer": "The company provides...",
  "sources": [
    {"document_id": 1, "document_name": "services.pdf", "excerpt": "..."}
  ],
  "retrieval_mode": "hybrid|lexical|vector",
  "provider_status": "available|unavailable|fallback"
}
```

### 4.2 Conversation Context Strategy

**Options**:
1. **In-memory per-session** (simplest): Store in frontend state, send full history each request
2. **Server-side temporary**: Redis or in-memory dict with TTL
3. **Reuse Conversation model**: Create temporary conversations with special `visitor_id` prefix

**Recommendation**: Option 1 (frontend-managed history) — matches existing pattern, no new storage needed. Backend validates history length and prevents system prompt injection.

### 4.3 Frontend — Playground Interface Enhancements

**Required Features**:
- ✅ Message history (already exists)
- ✅ User/assistant styling (already exists)
- ✅ Input + send button (already exists)
- ❌ Loading indicator (shows "Pensando…" but could improve)
- ❌ Error feedback (currently shows as assistant message)
- ❌ Conversation reset (exists but no confirmation)
- ❌ Source references display
- ❌ Retrieval metadata display (mode, fallback)
- ❌ Empty state (shows welcome message)
- ❌ Enter-to-send (form submit handles this)
- ❌ Disable send while busy
- ❌ Request failure behavior (preserve previous messages)

---

## 5. Security Considerations

### Current Protections (must preserve):
- HttpOnly cookie authentication (`credentials: 'include'`)
- CSRF protection via `CookieCSRFMiddleware`
- Chatbot ownership validation (must add for playground)
- Tenant isolation in RAG queries (`bot_id` filter)
- Rate limiting

### New Requirements:
- Playground endpoint must use `get_current_user` (not optional)
- Validate `conversation_history` — max length, no system role messages
- Sanitize source excerpts before returning
- Separate rate limit bucket for playground (e.g., `playground-ip:{ip}`, `playground-bot:{bot_id}`)

---

## 6. Testing Requirements

### Backend Tests Needed:
1. Authenticated playground access
2. Unauthenticated request rejection (401)
3. Chatbot ownership validation (403/404)
4. Actual RAG pipeline invocation
5. Saved chatbot configuration consumption
6. Conversation context preservation
7. Conversation reset
8. Empty message rejection (422)
9. Oversized message rejection (422)
10. Missing AI credentials (503)
11. Provider timeout (503)
12. Provider errors (503)
13. Lexical fallback when embeddings unavailable
14. Source reference serialization
15. Tenant isolation (cross-user access rejected)

### Frontend Tests Needed:
1. Message submission
2. Loading state
3. Error state (toast/notification, not as message)
4. Conversation reset
5. Source rendering
6. Empty message validation
7. Request failure behavior (preserve history)

---

## 7. Files to Modify

### Backend:
1. `backend/app/main.py` — Add `POST /api/bots/{bot_id}/playground/chat` endpoint
2. `backend/app/schemas.py` — Add `PlaygroundChatRequest`, `PlaygroundChatOut`, `SourceReference` schemas
3. `backend/app/ai.py` — Potentially enhance `generate_answer` to return sources (or add new function)

### Frontend:
1. `frontend/src/App.tsx` — Enhance `test` tab with full playground features
2. `frontend/src/style.css` — Add styles for sources, retrieval metadata, error toasts

### Tests:
1. `backend/tests/test_api.py` — Add playground endpoint tests
2. `frontend/src/App.test.tsx` — Add playground UI tests

---

## 8. Implementation Approach

### Phase 1: Backend Endpoint (Priority)
1. Add new schemas in `schemas.py`
2. Implement playground endpoint in `main.py` with:
   - Auth dependency (`get_current_user`)
   - Ownership check
   - Rate limiting (new buckets)
   - RAG + AI generation (reuse existing functions)
   - Source extraction and return
   - Error handling

### Phase 2: Frontend Enhancement
1. Update `send` function to use new `/playground/chat` endpoint
2. Add source references display
3. Add retrieval metadata badges
4. Improve error handling (toast notifications)
5. Add conversation reset confirmation
6. Enhance loading states

### Phase 3: Testing
1. Add backend tests
2. Add frontend tests
3. Run full test suite

---

## 9. Known Limitations / Open Questions

1. **Source Extraction**: Current `hybrid_chunk_context` returns concatenated string, not structured sources. Need to modify retrieval to return source metadata alongside content.

2. **Conversation Persistence**: Should playground conversations be persisted? Current public chat persists. For playground, temporary (frontend-managed) is simpler and matches requirements.

3. **Rate Limits**: Need to define appropriate limits for playground (separate from public widget limits).

4. **Provider Status**: How to detect "lexical fallback" vs "hybrid" mode? Can check if `query_embedding` is None in `retrieve_hybrid_chunks`.

5. **Streaming**: Current implementation is non-streaming. Phase 4.6 doesn't require streaming but it's a future consideration.

---

## 10. Acceptance Criteria Validation

| Criteria | Current Status |
|----------|----------------|
| Authenticated user can open playground | ✅ Tab exists |
| User can send message | ✅ Form exists (uses public endpoint) |
| Backend validates chatbot ownership | ❌ Public endpoint doesn't check ownership for authenticated users |
| Actual chatbot configuration loaded | ✅ Public endpoint uses bot config |
| RAG pipeline retrieves knowledge | ✅ Public endpoint uses hybrid_chunk_context |
| AI provider generates response | ✅ Public endpoint uses generate_answer |
| Sources returned | ❌ Not implemented |
| Multiple messages preserve context | ✅ Frontend sends conversation_id |
| User can reset conversation | ✅ Button exists |
| Provider failures handled | ✅ Returns 503 with Retry-After |
| Cross-tenant access rejected | ❌ Not validated for authenticated playground |
| Frontend/backend tests pass | ✅ Current tests pass, new tests needed |

---

## 11. Next Steps

1. ✅ Create this audit report
2. Implement backend playground endpoint with schemas
3. Enhance frontend test tab
4. Add comprehensive tests
5. Run full test suite
6. Create implementation and test reports