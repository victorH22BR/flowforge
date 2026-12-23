# Phase 4.7: Public Publishing & Widget Integration — Implementation Report

## Overview
This report documents the implementation of Phase 4.7 of FlowForge: Public Publishing & Widget Integration. The phase enables chatbot owners to publish their chatbots for public access via a JavaScript widget embed snippet, with proper security controls and tenant isolation.

## Architecture Decisions

### Publication vs Activation Separation
- **`is_active`** (default: `true`): Controls whether the chatbot is enabled for the owner's use (playground, management). This represents the "enabled/disabled" lifecycle.
- **`is_published`** (default: `false`): Controls public accessibility via the widget. This is a separate concept from activation.

This separation allows:
- Draft chatbots to be active but not public
- Published chatbots to be temporarily deactivated without unpublishing
- Clear UX distinction between "my chatbot works" and "my chatbot is public"

### Capability Token Validation
The existing JWT-based capability token system (`widget_capability` endpoint) was enhanced to validate:
1. Chatbot exists and belongs to requesting tenant
2. Chatbot is `is_active = true`
3. Chatbot is `is_published = true`

Both public chat endpoints (`/api/public/bots/{bot_id}` and `/api/public/bots/{bot_id}/chat`) now use `validate_public_origin()` which enforces the same checks.

### Rate Limiting
Public endpoints use dedicated rate limit buckets:
- `public-chat-ip`: 30 requests/minute per IP
- `public-chat-bot`: 1000 requests/day per chatbot

Widget capability endpoint has its own bucket: `widget-capability-ip`: 60/minute

### Embed Snippet Generation
The embed snippet is generated server-side from the actual `widget.js` contract:

```html
<script src="{api_base_url}/widget.js" data-bot-id="{bot_id}"></script>
```

The `api_base_url` setting (default: `http://localhost:8000`) is configurable for deployment.

## Files Modified

### Backend

| File | Changes |
|------|---------|
| `backend/app/models.py` | Added `is_published` and `published_at` columns to `Chatbot` model |
| `backend/app/schemas.py` | Added publication fields to `BotOut`; added `PublishingStatus`, `BotPublishResponse`, `BotUnpublishResponse` models |
| `backend/app/main.py` | Added 3 publishing endpoints; updated `validate_public_origin()` and `widget_capability` to check `is_published`; added `api_base_url` to embed snippet generation |
| `backend/app/config.py` | Added `api_base_url` setting (was missing, causing test failures) |
| `backend/alembic/versions/5b7c260dd6ac_add_publication_fields_to_chatbots.py` | New migration for publication fields |

### Frontend

| File | Changes |
|------|---------|
| `frontend/src/App.tsx` | Added publishing types, state, API functions, and complete publishing UI panel with status, actions, embed snippet, widget preview, and checklist |
| `frontend/src/style.css` | Added CSS for publishing panel (status badges, snippet container, preview iframe, checklist) |

## API Endpoints

### Management Endpoints (Authenticated, Owner Only)

#### GET `/api/bots/{bot_id}/publishing`
Returns publishing status and embed snippet.

**Response (200):**
```json
{
  "is_published": false,
  "is_active": true,
  "published_at": null,
  "embed_snippet": "<script src=\"http://localhost:8000/widget.js\" data-bot-id=\"1\"></script>",
  "public_url": null
}
```

#### POST `/api/bots/{bot_id}/publish`
Publishes the chatbot.

**Response (200):**
```json
{
  "message": "Chatbot published successfully",
  "published_at": "2026-01-15T10:30:00Z",
  "is_published": true
}
```

**Errors:**
- 403: Not the chatbot owner
- 404: Chatbot not found
- 400: Chatbot is not active (must activate first)

#### POST `/api/bots/{bot_id}/unpublish`
Unpublishes the chatbot.

**Response (200):**
```json
{
  "message": "Chatbot unpublished successfully",
  "is_published": false
}
```

### Public Endpoints (Updated Validation)

Both endpoints now return 404 if chatbot is not published or not active:

- `GET /api/public/bots/{bot_id}` — Returns public bot config
- `POST /api/public/bots/{bot_id}/chat` — Public chat with RAG

### Widget Capability (Updated Validation)

`POST /api/widget/capability` — Issues signed capability token for widget iframe.

Now returns 404 if chatbot is not published or not active.

## Frontend Implementation

### Publishing Panel UI
The "Publish" tab in the chatbot detail view includes:

1. **Status Card** — Shows publication status (published/unpublished) and active/inactive state with colored badges
2. **Actions** — Publish/Unpublish buttons with loading states; only shows Publish when unpublished and active
3. **Embed Snippet** — Copyable code block with copy button and toast feedback
4. **Widget Preview** — Live iframe preview using the actual widget loader (`/widget?bot_id={id}&preview=true`)
5. **Publication Checklist** — Visual checklist showing requirements:
   - Chatbot is active
   - Chatbot is published
   - Knowledge base has documents
   - AI provider configured

### Widget Preview Security
The preview iframe:
- Uses `sandbox="allow-scripts allow-same-origin allow-forms allow-popups"`
- Points to the actual public widget URL with `preview=true` query parameter
- Does not bypass backend authorization — the widget still requires a valid capability token
- For preview mode, a special preview capability could be implemented (future work)

## Security Measures

1. **Ownership Validation** — All management endpoints verify `bot.owner_id == current_user.id`
2. **Publication Gate** — Public endpoints and capability token issuance require `is_published == true`
3. **Activation Gate** — Public endpoints and capability token issuance require `is_active == true`
4. **Tenant Isolation** — Cross-tenant publishing operations rejected with 403/404
5. **No Secret Exposure** — Embed snippet contains only public URL and bot ID; no API keys or signed tokens
6. **Rate Limiting** — Separate buckets for public chat, widget capability, and management endpoints
7. **HttpOnly Cookie Auth** — Management endpoints use existing cookie-based authentication
8. **CSRF Protection** — Existing CSRF middleware protects management endpoints
9. **Safe Error Responses** — Public endpoints return generic 404 messages, no internal details

## Database Migration

```python
# 5b7c260dd6ac_add_publication_fields_to_chatbots.py
op.add_column('chatbots', sa.Column('is_published', sa.Boolean(), nullable=False, server_default=sa.false()))
op.add_column('chatbots', sa.Column('published_at', sa.DateTime(timezone=True), nullable=True))
```

- `is_published`: Default `false`, not nullable
- `published_at`: Nullable, set to `now()` on publish, cleared on unpublish

## Known Limitations

1. **Preview Capability** — The widget preview currently requires the chatbot to be published to work (since it uses the real widget loader which needs a valid capability). A dedicated preview capability with shorter expiry and no publication requirement could be added for better UX.

2. **Deployment URL** — The `api_base_url` setting defaults to `http://localhost:8000`. In production, this must be configured to the actual deployment domain.

3. **Widget Customization** — The embed snippet only supports `data-bot-id`. Additional configuration attributes (theme, position, etc.) are not yet exposed.

4. **No Analytics** — Publication does not include usage analytics or conversation tracking for public chats.

5. **Single Widget URL** — The widget.js is served from the same origin as the API. For production CDN deployment, a separate static asset URL may be needed.

## Remaining Work

- [ ] Add dedicated preview capability token (allows preview without publishing)
- [ ] Expose widget customization options in embed snippet (theme, position, welcome message)
- [ ] Add public conversation analytics/dashboard
- [ ] Frontend tests for publishing UI
- [ ] Production deployment documentation for widget.js hosting

## External Dependencies

- No new external dependencies added
- Uses existing: FastAPI, SQLAlchemy, Pydantic, PyJWT, bcrypt, python-jose
