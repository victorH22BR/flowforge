# Phase 5.9 Initial Audit — Production Readiness Gap Closure

**Date**: 2025-01-15
**Repository**: victorH22BR/flowforge
**Branch**: main
**Commit**: (current working tree)

---

## Summary

This audit inspects the current implementation against the four outstanding conditions identified in the Phase 5 report:

1. **PostgreSQL port binding needs production review** — `docker-compose.postgres.yml` exposes PostgreSQL on all interfaces (`5432:5432`)
2. **Document indexing lease duration needs review** — 600-second lease may delay recovery after worker crash
3. **Observability improvements remain incomplete** — Structured JSON logging, correlation IDs, and enhanced health endpoints not fully implemented
4. **Monthly backup/restore drills must become an operational procedure** — Scripts exist but monthly drill checklist not documented

---

## 1. PostgreSQL Network Exposure

### Current Implementation

**File**: `docker-compose.postgres.yml` (lines 18-21)
```yaml
ports:
  - "5432:5432"
```

**Behavior**: Binds PostgreSQL port 5432 to all host interfaces (0.0.0.0:5432). This exposes the database to the entire host network, which is a security risk in production.

### Comparison with Staging Configuration

**File**: `docker-compose.staging.yml` (no port mapping for postgres service)

**Behavior**: PostgreSQL is only accessible via internal Docker network (`postgres:5432`). The backend connects using the internal hostname.

### Evidence

- Staging compose uses `networks: database: internal: true` — database network is internal
- Backend in staging connects via `postgresql+psycopg://...@postgres:5432/...` (internal hostname)
- Development compose (`docker-compose.dev.yml`) also exposes port 5432 for local access
- The `docker-compose.postgres.yml` file appears to be the legacy "production" postgres config but has the port exposure issue

### Required Fix

Update `docker-compose.postgres.yml` to use loopback-only binding:
```yaml
ports:
  - "127.0.0.1:5432:5432"
```

Or remove port mapping entirely (recommended for production) and rely on internal Docker networking like staging.

---

## 2. Document Indexing Lease Reliability

### Current Implementation

**File**: `backend/app/document_index.py`

**Lease Duration**: 600 seconds (10 minutes) — `DOCUMENT_INDEX_LEASE_SECONDS` default

**Lease Mechanism**:
- Jobs claimed via `SELECT ... FOR UPDATE SKIP LOCKED` (PostgreSQL)
- `locked_until` timestamp set to `now() + lease_seconds`
- Worker processes job, then calls `complete_job()` or `record_job_failure()`
- No heartbeat/lease renewal mechanism exists

### Lease Acquisition Code (claim_next_job)
```python
job = await db.execute(
    select(DocumentIndexJob)
    .where(
        DocumentIndexJob.status == "pending",
        DocumentIndexJob.available_at <= func.now(),
        or_(
            DocumentIndexJob.locked_until.is_(None),
            DocumentIndexJob.locked_until <= func.now(),
        ),
    )
    .with_for_update(skip_locked=True)
    .limit(1)
)
```

### Identified Gaps

| Gap | Risk | Evidence |
|-----|------|----------|
| No lease renewal/heartbeat | Worker crash → 10 min delay before job recoverable | `locked_until` only set at claim time, never updated |
| No ownership verification on completion | Another worker could complete job after lease expires | `complete_job()` only checks `job.status == "processing"` |
| No duplicate execution prevention | Expired lease + new worker = potential duplicate work | No idempotency key or ownership token |
| Long embeddings may exceed lease | OpenAI embedding calls can take >10 min for large docs | No progress reporting or lease extension |

### Required Implementation

1. **Lease renewal/heartbeat**: Background task in worker that updates `locked_until` periodically while processing
2. **Ownership token**: Add `worker_id` column to `DocumentIndexJob`, verify on completion
3. **Configurable lease duration**: Reduce default from 600s to 180s (3 min) with renewal every 60s
4. **Completion ownership check**: Verify `job.worker_id == current_worker_id` before completing

---

## 3. Observability Improvements

### Current Implementation

#### Health Endpoints (`backend/app/main.py`)

| Endpoint | Purpose | Dependencies |
|----------|---------|--------------|
| `GET /health` | Basic status | None |
| `GET /health/live` | Liveness probe | None (returns `{"status": "alive"}`) |
| `GET /health/ready` | Readiness probe | Database connectivity test |

**Liveness**: Correctly does not depend on PostgreSQL
**Readiness**: Checks database with `SELECT 1`

#### Request Logging Middleware (`backend/app/main.py` lines 150-230)

- Logs: method, path (sanitized), status_code, duration_ms, client_ip
- Sanitizes URLs (redacts tokens, passwords, UUIDs, long IDs, base64url tokens)
- **Missing**: Correlation ID, structured JSON format, request/response size, user agent

#### Logging Configuration

- Uses Python standard `logging` module
- No structured JSON formatter configured
- Log level from `LOG_LEVEL` env (default INFO)

### Missing Features (from Phase 5.5 design)

| Feature | Status | Required |
|---------|--------|----------|
| Structured JSON logging | ❌ Not implemented | Yes |
| Request correlation IDs | ❌ Not implemented | Yes |
| Request ID in response headers | ❌ Not implemented | Yes |
| DB pool visibility in readiness | ❌ Not implemented | Nice-to-have |
| AI provider failure visibility | ❌ Not implemented | Nice-to-have |
| RAG operation diagnostics | ❌ Not implemented | Nice-to-have |
| Background job failure visibility | ❌ Not implemented | Nice-to-have |
| Error logging with stack traces | ⚠️ Partial (std logging) | Yes |

### Required Implementation

1. **Correlation ID middleware**: Generate/accept `X-Request-ID`, attach to request state, log with all entries, return in response header
2. **Structured JSON logging**: Configure `python-json-logger` or custom formatter with fields: timestamp, level, logger, correlation_id, method, path, status, duration, error
3. **Enhanced readiness**: Include DB pool stats, check AI provider reachability (lightweight)
4. **Background job metrics endpoint**: `/metrics/workers` showing job queue depth, processing rate, failure rate

---

## 4. Backup and Restore Operational Readiness

### Current Implementation

**Scripts in**: `docs/backup-scripts/`

| Script | Purpose | Tested |
|--------|---------|--------|
| `backup_database.sh` | pg_dump custom format | ✅ Yes (via Docker) |
| `backup_config.sh` | Backup .env and compose files | ✅ Yes |
| `backup_volume.sh` | Backup Docker volumes | ✅ Yes |
| `restore_database.sh` | Safe restore to new DB | ✅ Yes (via Docker) |
| `restore_database_production.sh` | Production restore with safeguards | ⚠️ Not tested in prod |
| `verify_restore.sh` | Post-restore integrity checks | ✅ Yes |

### Documentation

**File**: `docs/BACKUP_AND_RECOVERY.md` — Comprehensive guide with procedures

### Missing: Monthly Drill Checklist

The documentation has procedures but lacks a specific monthly operational drill checklist with:
- Step-by-step execution commands
- Expected duration tracking
- Issue recording template
- Success/failure criteria

### Required Implementation

Add monthly drill checklist section to `docs/BACKUP_AND_RECOVERY.md` with:
1. Pre-drill notification
2. Backup creation with timestamp
3. Backup integrity verification
4. Restore to isolated environment (separate container/namespace)
4. Post-restore verification (schema, data, API health)
5. Duration recording
6. Issue documentation
7. Cleanup

---

## Current Test Status (Verified)

| Suite | Collected | Passed | Failed | Skipped |
|-------|-----------|--------|--------|---------|
| Backend (PostgreSQL) | 108 | 108 | 0 | 0 |
| Backend (SQLite) | 108 | 104 | 0 | 4 (PostgreSQL-specific) |
| Frontend | 6 | 6 | 0 | 0 |
| TypeScript Check | - | Passed | - | - |
| Production Build | - | Passed | - | - |
| Docker Compose Validation | 4 files | All valid | - | - |

---

## Risk Register

| ID | Risk | Severity | Status |
|----|------|----------|--------|
| P5.9-1 | PostgreSQL exposed on all interfaces in docker-compose.postgres.yml | **P0** | Open |
| P5.9-2 | 600s lease delay on worker crash | **P1** | Open |
| P5.9-3 | No lease renewal → stuck jobs after crash | **P1** | Open |
| P5.9-4 | No ownership verification on job completion | **P1** | Open |
| P5.9-5 | No correlation IDs for request tracing | **P1** | Open |
| P5.9-6 | No structured JSON logging | **P1** | Open |
| P5.9-7 | No monthly backup drill procedure documented | **P2** | Open |
| P5.9-8 | Readiness doesn't check DB pool exhaustion | **P2** | Open |

---

## Next Steps

1. **Phase 5.9.1**: Fix PostgreSQL port binding in `docker-compose.postgres.yml` (use `127.0.0.1:5432:5432` or remove)
2. **Phase 5.9.2**: Implement lease renewal, ownership tokens, reduce lease to 180s, add completion verification
3. **Phase 5.9.3**: Implement correlation ID middleware, structured JSON logging, enhanced health endpoints
4. **Phase 5.9.4**: Add monthly drill checklist to BACKUP_AND_RECOVERY.md
5. **Phase 5.9.5**: Run full regression suite
6. **Documentation**: Create PHASE_5_9_IMPLEMENTATION_REPORT.md, PHASE_5_9_TEST_REPORT.md, update existing docs