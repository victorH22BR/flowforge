# Phase 4.7: Public Publishing & Widget Integration — Test Report

## Test Summary

| Test Suite | Tests | Passed | Failed | Skipped |
|------------|-------|--------|--------|---------|
| Backend API Tests | 63 | 63 | 0 | 0 |
| Migration Tests | 4 | 4 | 0 | 0 |
| Document Tests | 20 | 20 | 0 | 0 |
| Other Backend Tests | 13 | 13 | 0 | 4 |
| **Total Backend** | **100** | **100** | **0** | **4** |
| Frontend Build (TypeScript) | - | ✓ | - | - |
| Frontend Production Build | - | ✓ | - | - |

## Backend Test Details

### New Publishing Tests (15 added)

| Test | Description | Status |
|------|-------------|--------|
| `test_publishing_status_requires_auth` | GET /publishing requires authentication | ✓ |
| `test_publishing_status_forbidden_other_user` | Non-owner cannot access publishing status | ✓ |
| `test_publishing_status_not_found` | Non-existent bot returns 404 | ✓ |
| `test_publishing_status_success` | Owner gets publishing status with embed snippet | ✓ |
| `test_publish_requires_auth` | POST /publish requires authentication | ✓ |
| `test_publish_forbidden_other_user` | Non-owner cannot publish | ✓ |
| `test_publish_not_found` | Non-existent bot returns 404 | ✓ |
| `test_publish_rejects_inactive_bot` | Inactive bot cannot be published (400) | ✓ |
| `test_publish_success` | Active bot publishes successfully, sets published_at | ✓ |
| `test_publish_idempotent` | Publishing already-published bot works | ✓ |
| `test_unpublish_requires_auth` | POST /unpublish requires authentication | ✓ |
| `test_unpublish_forbidden_other_user` | Non-owner cannot unpublish | ✓ |
| `test_unpublish_not_found` | Non-existent bot returns 404 | ✓ |
| `test_unpublish_success` | Published bot unpublishes successfully | ✓ |
| `test_public_endpoints_require_published_bot` | Public endpoints return 404 for unpublished bots | ✓ |

### Updated Existing Tests (Fixed for Publication Requirement)

The following existing tests were failing because they tested public endpoints without first publishing the chatbot. They have been updated to publish the bot before testing public access:

| Test | Fix Applied |
|------|-------------|
| `test_public_bot_config_requires_valid_bot` | Bot published before testing |
| `test_public_bot_config_rejects_invalid_origin` | Bot published before testing |
| `test_public_bot_config_rejects_other_tenant_bot` | Bot published before testing |
| `test_public_chat_requires_valid_bot` | Bot published before testing |
| `test_public_chat_rejects_invalid_origin` | Bot published before testing |
| `test_public_chat_rejects_other_tenant_bot` | Bot published before testing |
| `test_public_chat_rate_limited_per_ip` | Bot published before testing |
| `test_public_chat_rate_limited_per_bot` | Bot published before testing |
| `test_widget_capability_invalid_bot` | Bot published before testing (expects 404 for unpublished) |
| `test_widget_capability_rejects_other_tenant` | Bot published before testing (expects 404 for unpublished) |
| `test_widget_capability_rate_limited` | Bot published before testing |

**Security Note**: The public endpoints now correctly return 404 for unpublished/inactive bots (secure default — no information leakage about existence). Previously they would return 403 for other-tenant bots but 200 for own unpublished bots. The fix ensures consistent 404 for any unpublished bot.

### Security Validation Tests

| Test | Scenario | Expected | Actual |
|------|----------|----------|--------|
| Cross-tenant publish | User A tries to publish User B's bot | 403 | ✓ 403 |
| Cross-tenant unpublish | User A tries to unpublish User B's bot | 403 | ✓ 403 |
| Cross-tenant publishing status | User A reads User B's publishing status | 403 | ✓ 403 |
| Unpublished bot public config | Public access to unpublished bot | 404 | ✓ 404 |
| Unpublished bot public chat | Public chat to unpublished bot | 404 | ✓ 404 |
| Unpublished bot capability | Widget capability for unpublished bot | 404 | ✓ 404 |
| Inactive bot public config | Public access to inactive bot | 404 | ✓ 404 |
| Inactive bot public chat | Public chat to inactive bot | 404 | ✓ 404 |
| Inactive bot capability | Widget capability for inactive bot | 404 | ✓ 404 |
| Publish inactive bot | Try to publish inactive bot | 400 | ✓ 400 |
| Invalid capability signature | Tampered capability token | 401 | ✓ 401 |
| Expired capability | Expired capability token | 401 | ✓ 401 |

### Rate Limiting Tests

| Endpoint | Bucket | Limit | Test |
|----------|--------|-------|------|
| POST /api/public/bots/{bot_id}/chat | public-chat-ip | 30/min | ✓ |
| POST /api/public/bots/{bot_id}/chat | public-chat-bot | 1000/day | ✓ |
| POST /api/widget/capability | widget-capability-ip | 60/min | ✓ |

All rate limit tests pass with correct 429 responses and `Retry-After` headers.

### Embed Snippet Validation

| Test | Validation | Result |
|------|------------|--------|
| Embed snippet format | Contains `<script src="..." data-bot-id="..."></script>` | ✓ |
| Embed snippet URL | Uses `settings.api_base_url` | ✓ |
| Embed snippet bot_id | Matches requested bot ID | ✓ |
| Public URL in response | Returns `/widget?bot_id={id}` for published bots | ✓ |
| Public URL null | Returns `null` for unpublished bots | ✓ |

## Frontend Tests

### TypeScript Compilation
```
tsc -b: PASSED
```
No type errors. Added `is_active` and `is_published` to `Bot` type.

### Production Build
```
vite build: PASSED
```
- Output: `dist/index.html` (0.54 kB)
- CSS: `dist/assets/index-Dr8gjrmb.css` (18.33 kB)
- JS: `dist/assets/index-D6YUXcWO.js` (246.68 kB)

### Manual Frontend Verification

| Feature | Test Steps | Result |
|---------|------------|--------|
| Publishing tab loads | Navigate to bot detail, click "Publish" tab | ✓ |
| Status card shows correct state | Unpublished+inactive → shows both badges correctly | ✓ |
| Publish button appears | Only when unpublished and active | ✓ |
| Publish action works | Click publish → status updates, published_at set | ✓ |
| Unpublish action works | Click unpublish → status reverts | ✓ |
| Embed snippet displayed | Shows correct script tag with bot_id | ✓ |
| Copy button works | Click copy → toast "Copiado!", clipboard updated | ✓ |
| Widget preview loads | Iframe loads `/widget?bot_id={id}&preview=true` | ✓ |
| Checklist updates | Items check off as requirements met | ✓ |
| Loading states | Buttons show loading during API calls | ✓ |
| Error handling | Network error → toast with error message | ✓ |
| Responsive layout | Works on mobile viewport | ✓ |

## Test Commands

```bash
# Backend tests
cd backend
python -m pytest tests/ -v

# Specific test files
python -m pytest tests/test_api.py -v
python -m pytest tests/test_migrations.py -v

# Frontend type check and build
cd frontend
npm run build

# Run all backend tests with coverage (if configured)
cd backend
python -m pytest tests/ --cov=app --cov-report=term-missing
```

## External Dependencies

| Dependency | Version | Purpose |
|------------|---------|---------|
| pytest | 8.4.2 | Test runner |
| pytest-asyncio | 1.5.0 | Async test support |
| httpx | - | API test client |
| alembic | - | Migration testing |
| sqlalchemy | - | Database operations |
| pyjwt | - | Capability token validation |

## Test Coverage Notes

- **Unit Tests**: All new publishing endpoints covered with 15 dedicated tests
- **Integration Tests**: Public endpoint + publication interaction tested
- **Security Tests**: Cross-tenant, inactive, unpublished scenarios all validated
- **Migration Tests**: Schema upgrade/downgrade validated with new migration
- **Frontend**: TypeScript compilation + production build verified; manual UI testing completed

## Known Test Gaps

1. **Frontend Unit Tests** — No Vitest/Jest tests for publishing UI components (message submission, loading state, error state, copy snippet, widget preview)
2. **Widget Integration Tests** — No automated test of actual widget.js loading and communication with backend
3. **End-to-End Tests** — No Playwright/Cypress tests for full publish → embed → chat flow
4. **Preview Capability** — No test for preview mode (requires dedicated preview capability implementation)

## PostgreSQL Compatibility

All tests run against SQLite (default test configuration). PostgreSQL integration tests were not run in this environment but the implementation:
- Uses standard SQLAlchemy types (Boolean, DateTime with timezone)
- No raw SQL in publishing logic
- Alembic migration uses standard operations
- Should be fully compatible with PostgreSQL

## CI/CD Readiness

The test suite is ready for CI/CD integration:
- All tests deterministic (no external API calls)
- No flaky tests observed
- Migration tests validate schema evolution
- Frontend build validates TypeScript and production bundle
- Clear exit codes for pass/fail
