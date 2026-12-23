# Phase 4.7 Audit: Public Publishing & Widget Integration

## Executive Summary

This audit documents the current state of FlowForge's public publishing and widget infrastructure before implementing Phase 4.7. Phase 4.6 (Chat Playground) is complete with all tests passing. The audit covers existing publication fields, public widget endpoints, signed capability implementation, rate limiting, and widget loader contract.

---

## 1. Current Publication State

### Database Model (Chatbot)

**File**: `backend/app/models.py` - `Chatbot` class (lines 43-67)

**Current Fields**:
```python
is_active: Mapped[bool] = mapped_column(Boolean, default=True)
# NO publication fields exist:
# - is_published: Mapped[bool] = mapped_column(Boolean, default=False)
# - published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
# - publication_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
```

**Key Finding**: The `Chatbot` model has `is_active` (default `True`) which controls whether a chatbot is enabled/disabled, but **no publication fields exist**. Publication is a separate lifecycle concept from activation.

### Schemas

**File**: `backend/app/schemas.py` - `BotOut` class (lines 104-124)

**Current Response Fields**: Includes `is_active: bool = False` but no `is_published`, `published_at`, or publication status fields.

---

## 2. Existing Public Endpoints

### Public Chatbot Info
**File**: `backend/app/main.py` - Lines 430-480
```python
@app.get("/api/public/bots/{bot_id}")
async def public_chatbot_info(
    bot_id: int,
    request: Request,
    capability: str | None = Query(None),
    db: Session = Depends(get_db),
) -> PublicChatbotOut:
```
- Requires valid signed capability token
- Validates origin against `bot.allowed_domains`
- Returns: `id`, `name`, `welcome_message`, `color`
- **Does not check publication status** (no `is_published` field exists)

### Public Chat
**File**: `backend/app/main.py` - Lines 485-580
```python
@app.post("/api/public/bots/{bot_id}/chat")
async def public_chat(
    bot_id: int,
    data: ChatRequest,
    request: Request,
    capability: str | None = Query(None),
    db: Session = Depends(get_db),
) -> ChatOut:
```
- Creates/reuses `Conversation` with `visitor_id`
- Invokes `answer_public_chat` service (RAG pipeline)
- **Does not check publication status**

### Widget Capability Token
**File**: `backend/app/main.py` - Lines 585-620
```python
@app.post("/api/widget/capability")
async def widget_capability(
    bot_id: int = Query(...),
    origin: str = Query(...),
    db: Session = Depends(get_db),
):
```
- Generates JWT with 15-minute expiry
- Claims: `sub=bot_id`, `origin`, `exp`, `iat`
- Validates origin against `bot.allowed_domains`
- **Does not check publication status or `is_active`**

### Widget HTML Page (iframe)
**File**: `backend/app/widget_page.py` - `WIDGET_HTML` constant
- Served at `/widget` endpoint
- Loaded by `widget.js` with `bot_id` and `capability` params
- Fetches `/api/public/bots/{bot_id}` for config
- Sends messages to `/api/public/bots/{bot_id}/chat`

### Widget Loader Script
**File**: `backend/app/widget.js`
```javascript
// Embed snippet format:
<script src="https://your-domain/widget.js" data-bot-id="CHATBOT_ID" defer></script>
```
- Fetches capability from `/api/widget/capability`
- Creates iframe with `/widget?bot_id=...&capability=...`
- Adds toggle button (bottom-right)

---

## 3. Capability Token Architecture

### Token Generation (`main.py:600-615`)
```python
capability = jwt.encode(
    {
        "sub": str(bot.id),
        "origin": origin.lower().rstrip("/"),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        "iat": datetime.now(timezone.utc),
    },
    settings.secret_key,
    algorithm="HS256",
)
```

### Token Validation (`main.py:264-290`)
```python
def validate_public_origin(
    request: Request,
    bot: Chatbot,
    capability: str | None = None,
    authenticated_user: User | None = None,
) -> None:
    # 1. Check allowed_domains
    # 2. Skip if owner authenticated
    # 3. Require capability token
    # 4. Verify JWT signature, exp, sub, origin
    # 5. Match origin against allowed_domains
```

**Security Properties**:
- ✅ Origin validation
- ✅ 15-minute expiry
- ✅ HMAC-SHA256 signature
- ✅ Bot ID binding (`sub` claim)
- ❌ **No publication status check**
- ❌ **No `is_active` check**

---

## 4. Rate Limiting

### Public Chat Limits
**File**: `backend/app/main.py` - Lines 520-540
```python
# Per-IP per-minute
consume_rate_limit(db, f"public-chat-ip:{address}", settings.public_chat_rate_limit_per_minute, 60)

# Per-bot daily
consume_rate_limit(db, f"public-chat-bot:{bot_id}", settings.public_chat_daily_limit_per_bot, 86400)
```

### Settings (`backend/app/config.py`)
```python
public_chat_rate_limit_per_minute: int = 30
public_chat_daily_limit_per_bot: int = 1000
```

---

## 5. Public Chat Service

**File**: `backend/app/services/chat.py` - `answer_public_chat` (lines 40-120)

Key behaviors:
- Creates/retrieves `Conversation` by `visitor_id`
- Loads bot with documents and chunks
- Hybrid retrieval via `hybrid_chunk_context`
- Generates answer via `generate_answer`
- Persists messages to database
- **Does not check publication status**

---

## 6. Frontend Publishing Tab (Placeholder)

**File**: `frontend/src/App.tsx` - Lines 1200-1300

Current state:
- Tab exists: "Publicar"
- Shows static embed snippet template
- Checklist: name, welcome_message, instructions configured
- **No actual publication state from backend**
- **No publish/unpublish actions**
- **No widget preview**
- **No copy-to-clipboard functionality**

---

## 7. Migration History

**Current Chain** (valid):
```
20261120_1115_initial.py
20261120_1518_account_privacy.py
20261123_1200_document_index_jobs.py
20261123_1201_indexed_chunk_search.py
20261221_2120_add_is_active_chatbots.py
852e57f7ec99_add_chatbot_configuration_fields.py
```

**No migration exists for publication fields.**

---

## 8. Gap Analysis

| Requirement | Current State | Gap |
|-------------|---------------|-----|
| `is_published` field | ❌ Missing | Need to add to model + migration |
| `published_at` timestamp | ❌ Missing | Need to add to model + migration |
| Publication status API | ❌ Missing | Need `GET /api/bots/{bot_id}/publishing` |
| Publish action | ❌ Missing | Need `POST /api/bots/{bot_id}/publish` |
| Unpublish action | ❌ Missing | Need `POST /api/bots/{bot_id}/unpublish` |
| Publication check in public endpoints | ❌ Missing | Add to `public_chatbot_info`, `public_chat`, `widget_capability` |
| Publication check in capability token | ❌ Missing | Validate `is_published` and `is_active` before issuing |
| Widget embed snippet generator | ❌ Partial | Frontend has template, needs dynamic generation |
| Widget preview | ❌ Missing | Need preview using actual widget loader |
| Frontend publish UI | ❌ Placeholder | Need real status, actions, preview, copy |
| Tests for publication | ❌ Missing | Need backend + frontend tests |

---

## 9. Security Verification Requirements

Per Phase 4.7 requirements, must verify:
1. ✅ Signed capabilities (JWT HS256, 15-min expiry) - **Implemented**
2. ✅ Existing rate limiting - **Implemented**
3. ✅ Public chatbot access validation - **Implemented but missing publication check**
4. ❌ Chatbot activation checks (`is_active`) - **Missing in public endpoints**
5. ❌ Publication checks (`is_published`) - **Missing entirely**
6. ✅ Expiration and signature validation - **Implemented**
7. ✅ Cross-tenant isolation - **Implemented via ownership checks**
8. ✅ Safe public error responses - **Implemented**

**Critical gaps**: Public endpoints and capability token issuance must validate both `is_active` AND `is_published` before allowing access.

---

## 10. Widget Loader Contract

### Embed Snippet Format
```html
<script src="{API_URL}/widget.js" data-bot-id="{BOT_ID}" defer></script>
```

### Loader Flow
1. Script loads, reads `data-bot-id`
2. POST to `{API_URL}/api/widget/capability?bot_id={BOT_ID}&origin={PARENT_ORIGIN}`
3. On success: iframe src = `{API_URL}/widget?bot_id={BOT_ID}&capability={TOKEN}`
4. On failure: iframe src = `{API_URL}/widget?bot_id={BOT_ID}&denied=1`

### Iframe Content (`widget_page.py`)
- Fetches `/api/public/bots/{bot_id}?capability={TOKEN}` for config
- Shows welcome message
- Sends messages to `/api/public/bots/{bot_id}/chat?capability={TOKEN}`
- Uses `visitor_id` from localStorage for conversation persistence

---

## 11. Implementation Plan

### Phase 1: Database & Models
1. Add `is_published`, `published_at` to `Chatbot` model
2. Create Alembic migration
3. Update `BotOut` schema with publication fields

### Phase 2: Backend API
1. Add publication check to `validate_public_origin`
2. Add publication check to `widget_capability` endpoint
3. Implement `GET /api/bots/{bot_id}/publishing`
4. Implement `POST /api/bots/{bot_id}/publish`
5. Implement `POST /api/bots/{bot_id}/unpublish`

### Phase 3: Frontend
1. Fetch publication status in publish tab
2. Implement publish/unpublish actions
3. Generate dynamic embed snippet with correct URL
4. Add copy-to-clipboard
5. Implement widget preview (using actual widget loader)

### Phase 4: Tests
1. Backend tests for publishing lifecycle
2. Backend tests for publication validation in public endpoints
3. Frontend tests for publish UI
4. Integration test: widget loads and communicates

---

## 12. Dependencies & Constraints

- **Alembic**: Required for schema migration
- **Existing RAG pipeline**: Must be preserved
- **Playground functionality**: Must be preserved
- **HttpOnly cookie auth**: Must be preserved
- **CSRF protection**: Must be preserved
- **Tenant isolation**: Must be preserved
- **SQLite & PostgreSQL compatibility**: Must be preserved
- **No secrets exposure**: Must be preserved

---

## 13. Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| Migration conflicts | Low | High | Test on fresh DB |
| Public endpoint regression | Medium | High | Comprehensive tests |
| Widget loader breaking | Medium | High | Test against actual contract |
| Cross-tenant leakage | Low | Critical | Validate ownership in all endpoints |

---

*Report generated for Phase 4.7 Pre-Implementation Audit*