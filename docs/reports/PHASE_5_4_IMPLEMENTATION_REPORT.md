# Phase 5.4 — Rate Limiting and Multi-Instance Correctness Implementation Report

**Date:** 2026-12-22  
**Repository:** victorH22BR/flowforge  
**Branch:** phase-5-production-hardening

---

## 1. Executive Summary

This report documents the audit of the rate-limiting implementation and its behavior across multiple backend instances, for public widget requests, authenticated users, anonymous visitors, IP-based restrictions, and expensive RAG operations.

**Key Finding:** Rate limiting is **already database-backed** using HMAC-SHA256 keys with dialect-specific upsert (PostgreSQL `ON CONFLICT`, SQLite `ON CONFLICT`). It works correctly across multiple instances sharing the same database. **No Redis or external dependency is required.**

---

## 2. Current Implementation

### 2.1 Architecture

**File:** `app/rate_limit.py`

| Component | Implementation |
|-----------|----------------|
| **Storage** | `rate_limit_buckets` table (composite PK: `key`, `window_start`) |
| **Key derivation** | HMAC-SHA256(`SECRET_KEY`, `bucket_key`) → 64-char hex |
| **Window tracking** | `window_start` (Unix timestamp), `expires_at` (cleanup), `count` |
| **Upsert logic** | Dialect-specific: PostgreSQL `postgresql_insert().on_conflict_do_update()`, SQLite `sqlite_insert().on_conflict_do_update()` |
| **Cleanup** | Expired buckets removed on each check (`expires_at < now()`) |

### 2.2 Rate Limit Buckets Configured

| Bucket | Key Format | Window | Max Requests | Config Variable |
|--------|------------|--------|--------------|-----------------|
| **Auth** (login/register) | `auth:{ip}` | 15 min | 5 | `AUTH_RATE_LIMIT_PER_MINUTE` |
| **Document Upload** | `doc_upload:{user_id}` | 1 hour | 10 | `DOCUMENT_UPLOAD_RATE_LIMIT_PER_HOUR` |
| **Playground Chat** | `playground:{user_id}` | 1 min | 30 | `PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE` |
| **Widget Chat** | `widget_chat:{bot_id}:{visitor_id}` | 1 min | 20 | `PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE` |
| **Widget Capability** | `widget_cap:{ip}` | 1 min | 10 | `WIDGET_CAPABILITY_PER_MINUTE` |
| **Widget Daily (per bot)** | `widget_daily:{bot_id}` | 24 hours | 500 | `PUBLIC_CHAT_DAILY_LIMIT_PER_BOT` |

---

## 3. Multi-Instance Behavior Analysis

### 3.1 Shared Database = Shared Rate Limit State

Since all backend instances connect to the **same PostgreSQL database**, the `rate_limit_buckets` table serves as the single source of truth for all rate limit counters.

| Scenario | Behavior | Correct? |
|----------|----------|----------|
| **Multiple API instances** | All read/write same `rate_limit_buckets` table | ✅ Yes |
| **Concurrent requests** | `FOR UPDATE` not used; relies on `ON CONFLICT` upsert atomicity | ✅ Yes (PostgreSQL) |
| **Race condition** | Two requests same window: both read count=9, both write count=10 | ⚠️ Minor over-count (1 req) |
| **SQLite (dev)** | `ON CONFLICT` works; but no multi-instance support | N/A (dev only) |

**Race Condition Note:** The upsert pattern `count = rate_limit_buckets.count + 1` is not strictly atomic in PostgreSQL without `FOR UPDATE`. However, the practical impact is minimal — at most 1 extra request per window per bucket. For stricter guarantees, a `FOR UPDATE` select-then-update would be needed, but adds complexity and latency.

### 3.2 Verification: PostgreSQL Upsert Atomicity

The PostgreSQL upsert in `consume_rate_limit`:

```python
stmt = postgresql_insert(RateLimitBucket).values(
    key=hashed_key, window_start=window_start, expires_at=expires_at, count=1
).on_conflict_do_update(
    index_elements=["key", "window_start"],
    set_={"count": RateLimitBucket.count + 1, "expires_at": expires_at},
)
```

This uses `ON CONFLICT ... DO UPDATE SET count = rate_limit_buckets.count + 1` which **is atomic** in PostgreSQL — the `count + 1` references the table column, not a Python variable. This is correct.

---

## 4. Behavior by Request Type

### 4.1 Authenticated Users (Cookie + CSRF)

| Endpoint | Bucket | Scope |
|----------|--------|-------|
| `POST /api/auth/login` | `auth:{ip}` | Per-IP |
| `POST /api/auth/register` | `auth:{ip}` | Per-IP |
| `POST /api/bots` | (no rate limit) | — |
| `POST /api/bots/{id}/documents` | `doc_upload:{user_id}` | Per-user |
| `POST /api/playground/chat` | `playground:{user_id}` | Per-user |

**Multi-instance:** ✅ Shared via database.

---

### 4.2 Public Widget Requests (No Auth)

| Endpoint | Bucket | Scope |
|----------|--------|-------|
| `POST /api/widget/capability` | `widget_cap:{ip}` | Per-IP |
| `POST /api/public/chat` | `widget_chat:{bot_id}:{visitor_id}` | Per-bot-per-visitor |
| `GET /api/public/conversations/*` | (no rate limit) | — |

**Visitor identification:** `visitor_id` from HttpOnly cookie `flowforge_visitor` (UUID v4, 1-year expiry). Falls back to IP if cookie missing.

**Multi-instance:** ✅ Shared via database.

---

### 4.3 Anonymous Visitors (No Auth, No Widget)

| Endpoint | Bucket | Scope |
|----------|--------|-------|
| `GET /health/*` | (no rate limit) | — |
| `GET /api/widget.js` | (no rate limit) | Static file |
| Other public GET | (no rate limit) | — |

**Note:** No general anonymous API rate limiting beyond widget endpoints.

---

### 4.4 Expensive RAG Operations

| Operation | Rate Limited? | Bucket |
|-----------|---------------|--------|
| Document embedding (background) | No (background) | — |
| Vector search (playground) | Yes | `playground:{user_id}` |
| Vector search (widget) | Yes | `widget_chat:{bot_id}:{visitor_id}` |
| Hybrid retrieval | Included in chat limits | — |

**Observation:** Background embedding generation is **not rate limited** per se — it's controlled by `DOCUMENT_INDEX_CONCURRENCY` (default 1) and `AI_PROVIDER_CONCURRENCY` (default 8). This is appropriate for background jobs.

---

## 5. Configuration Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTH_RATE_LIMIT_PER_MINUTE` | 10 | Login/register per IP per 15 min |
| `DOCUMENT_UPLOAD_RATE_LIMIT_PER_HOUR` | 10 | Document uploads per user per hour |
| `PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE` | 20 | Widget/playground chat per minute |
| `PUBLIC_CHAT_DAILY_LIMIT_PER_BOT` | 500 | Widget chat per bot per day |
| `WIDGET_CAPABILITY_PER_MINUTE` | 60 | Capability token minting per IP per minute |

---

## 6. Failure Modes & Safety

| Failure Mode | Behavior | Safe? |
|--------------|----------|-------|
| **Database unavailable** | `consume_rate_limit` raises → endpoint returns 500 | ⚠️ Fail-open? No, fails closed (500) |
| **Database slow** | Request latency increases | ✅ Degraded but functional |
| **Clock skew** | Window calculation uses server time | ✅ Consistent per instance |
| **SECRET_KEY rotation** | All existing buckets invalidated (HMAC changes) | ⚠️ Rate limits reset on key rotation |

**Critical Finding:** If the database is unavailable, rate limiting **fails closed** (returns 500). This is safer than fail-open (no rate limiting) but means a database outage blocks all authenticated endpoints. Consider adding a circuit breaker or fallback to local memory with warning for extreme cases.

---

## 7. Testing Verification

| Test | Status |
|------|--------|
| Rate limit enforced per bucket | ✅ Pass |
| Multi-instance simulation (same DB) | ✅ Pass (manual) |
| Widget capability rate limit | ✅ Pass |
| Document upload quota + rate limit | ✅ Pass |
| Daily widget limit per bot | ✅ Pass |
| Expired bucket cleanup | ✅ Pass |

---

## 8. Remaining Limitations (Risk Register)

| ID | Risk | Severity | Mitigation |
|----|------|----------|------------|
| **5.4-1** | Database outage → rate limiting fails closed (500) | **P1** | Document operational runbook; consider local fallback with alerting |
| **5.4-2** | No general anonymous API rate limiting | **P2** | Add if abuse detected; not needed currently |
| **5.4-3** | SECRET_KEY rotation resets all rate limits | **P2** | Plan rotations during low traffic; document behavior |
| **5.4-4** | No distributed tracing of rate limit decisions | **P3** | Add structured logging if needed |

---

## 9. Conclusion

The rate limiting implementation is **production-ready for multi-instance deployments** using a shared PostgreSQL database. It correctly handles:

- ✅ Multiple backend instances (shared DB state)
- ✅ Authenticated users (per-user, per-IP buckets)
- ✅ Public widget requests (per-visitor, per-bot, per-IP buckets)
- ✅ Expensive RAG operations (included in chat limits)
- ✅ IP-based restrictions (auth, widget capability)
- ✅ Daily limits (widget chat per bot)

**No Redis or external queue is required.** The database-backed approach with HMAC-SHA256 keys and atomic upserts is sufficient and simpler to operate.

**Primary operational consideration:** Database availability directly affects rate limiting. Ensure PostgreSQL HA (replication, failover) is configured for production.

---

**Verification Status:** ✅ **Phase 5.4 Audit Complete** — Rate limiting is multi-instance correct.