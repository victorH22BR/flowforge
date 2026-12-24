# FlowForge Production Deployment Guide

**Date:** 2026-12-22  
**Repository:** victorH22BR/flowforge  
**Version:** Phase 5 Production Hardening

---

## 1. Architecture Overview

This guide describes the **actual deployed architecture**, not an imagined future state.

```
┌─────────────────┐     ┌─────────────────┐     ┌──────────────────────┐
│   Nginx/Caddy   │────▶│   Frontend      │     │                      │
│   (TLS, Static) │     │   (React/Vite)  │     │                      │
└─────────────────┘     └────────┬────────┘     │                      │
                                 │              │                      │
                    ┌────────────▼────────────┐ │                      │
                    │      Backend API        │ │                      │
                    │   (FastAPI, uvicorn)    │ │                      │
                    │   • Auth, Chat, RAG     │ │                      │
                    │   • Document Processing │ │                      │
                    │   • Background Worker   │ │                      │
                    └────────────┬────────────┘ │                      │
                                 │              │                      │
                    ┌────────────▼────────────┐ │                      │
                    │      PostgreSQL         │ │                      │
                    │   (Primary Database)    │ │                      │
                    │   • Users, Bots, Docs   │ │                      │
                    │   • Rate Limit Buckets  │ │                      │
                    │   • Document Index Jobs │ │                      │
                    └─────────────────────────┘ │                      │
                                 │              │                      │
                                 ▼              ▼                      ▼
                        ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
                        │  OpenAI API     │ │  SMTP Server    │ │  Object Storage │
                        │  (Embeddings/   │ │  (Email)        │ │  (Optional -    │
                        │   Chat)         │ │                 │ │   Not Used)     │
                        └─────────────────┘ └─────────────────┘ └─────────────────┘
```

**Key Characteristics:**
- **Stateless API** — Multiple replicas share PostgreSQL
- **Database-backed rate limiting** — No Redis required
- **Database-backed job queue** — No Celery/Redis required
- **In-process background worker** — Runs in each API replica
- **No external object storage** — Documents stored in PostgreSQL TEXT columns

---

## 2. Required Environment Variables

### 2.1 Critical Secrets (Must Be Set)

| Variable | Description | Generation |
|----------|-------------|------------|
| `SECRET_KEY` | JWT signing, rate limit HMAC, CSRF | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `POSTGRES_PASSWORD` | PostgreSQL superuser password | Strong random string |
| `OPENAI_API_KEY` | OpenAI-compatible API key | From provider |
| `SMTP_PASSWORD` | Email server password | From provider |

### 2.2 Required Configuration (No Defaults)

| Variable | Description | Example |
|----------|-------------|---------|
| `CORS_ORIGINS` | Comma-separated allowed origins (no wildcards with credentials) | `https://app.example.com,https://widget.example.com` |
| `APP_PUBLIC_URL` | Public API base URL (for widget, emails) | `https://api.example.com` |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql+psycopg://user:pass@host:5432/db` |

### 2.3 Optional with Production Defaults

| Variable | Default | Production Override |
|----------|---------|---------------------|
| `APP_ENV` | `development` | **`production`** |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | If using proxy/self-hosted |
| `OPENAI_MODEL` | `gpt-4o-mini` | Per requirements |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Per requirements |
| `ALLOWED_HOSTS` | `*` | `api.example.com` (recommended) |
| `COOKIE_DOMAIN` | (none) | `.example.com` for cross-subdomain |
| `MAX_DOCUMENT_BYTES` | `5242880` (5 MB) | Per requirements |
| `MAX_DOCUMENT_CHARACTERS` | `500000` | Per requirements |
| `MAX_DOCUMENTS_PER_BOT` | `25` | Per requirements |
| `LOG_LEVEL` | `INFO` | `INFO` or `WARNING` |
| `LOG_FORMAT` | `json` | `json` |

### 2.4 Rate Limiting Tuning

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTH_RATE_LIMIT_PER_MINUTE` | 10 | Login/register per IP per 15 min |
| `DOCUMENT_UPLOAD_RATE_LIMIT_PER_HOUR` | 10 | Uploads per user per hour |
| `PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE` | 20 | Widget/playground chat per minute |
| `PUBLIC_CHAT_DAILY_LIMIT_PER_BOT` | 500 | Widget chat per bot per day |
| `WIDGET_CAPABILITY_PER_MINUTE` | 60 | Capability tokens per IP per minute |

### 2.5 Background Worker Tuning

| Variable | Default | Production Recommendation |
|----------|---------|---------------------------|
| `DOCUMENT_INDEX_POLL_SECONDS` | 1.0 | Keep at 1.0 |
| `DOCUMENT_INDEX_LEASE_SECONDS` | 600 | **Reduce to 120-180** |
| `DOCUMENT_INDEX_MAX_ATTEMPTS` | 4 | Keep at 4 |
| `DOCUMENT_INDEX_CONCURRENCY` | 1 | 1-2 per replica |

---

## 3. Docker Configuration

### 3.1 Production Docker Compose

```yaml
# docker-compose.prod.yml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-flowforge}
      POSTGRES_USER: ${POSTGRES_USER:-flowforge}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - flowforge_postgres_data:/var/lib/postgresql/data
    # CRITICAL: Bind to loopback only unless external access required
    ports:
      - "127.0.0.1:5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-flowforge} -d ${POSTGRES_DB:-flowforge}"]
      interval: 5s
      timeout: 5s
      retries: 10
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 1G
        reservations:
          memory: 512M

  migrate:
    build: ./backend
    command: ["alembic", "-c", "alembic.ini", "upgrade", "head"]
    environment:
      DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-flowforge}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB:-flowforge}
    depends_on:
      postgres:
        condition: service_healthy
    restart: "no"

  api:
    build: ./backend
    environment:
      APP_ENV: production
      DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-flowforge}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB:-flowforge}
      SECRET_KEY: ${SECRET_KEY}
      CORS_ORIGINS: ${CORS_ORIGINS}
      OPENAI_API_KEY: ${OPENAI_API_KEY}
      OPENAI_MODEL: ${OPENAI_MODEL:-gpt-4o-mini}
      OPENAI_EMBEDDING_MODEL: ${OPENAI_EMBEDDING_MODEL:-text-embedding-3-small}
      APP_PUBLIC_URL: ${APP_PUBLIC_URL}
      ALLOWED_HOSTS: ${ALLOWED_HOSTS:-}
      COOKIE_DOMAIN: ${COOKIE_DOMAIN:-}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      LOG_FORMAT: ${LOG_FORMAT:-json}
      # Rate limits
      AUTH_RATE_LIMIT_PER_MINUTE: ${AUTH_RATE_LIMIT_PER_MINUTE:-10}
      PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE: ${PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE:-20}
      PUBLIC_CHAT_DAILY_LIMIT_PER_BOT: ${PUBLIC_CHAT_DAILY_LIMIT_PER_BOT:-500}
      WIDGET_CAPABILITY_PER_MINUTE: ${WIDGET_CAPABILITY_PER_MINUTE:-60}
      DOCUMENT_UPLOAD_RATE_LIMIT_PER_HOUR: ${DOCUMENT_UPLOAD_RATE_LIMIT_PER_HOUR:-10}
      # Document limits
      MAX_DOCUMENT_BYTES: ${MAX_DOCUMENT_BYTES:-5242880}
      MAX_DOCUMENT_CHARACTERS: ${MAX_DOCUMENT_CHARACTERS:-500000}
      MAX_DOCUMENTS_PER_BOT: ${MAX_DOCUMENTS_PER_BOT:-25}
      MAX_DOCUMENT_CHARACTERS_PER_BOT: ${MAX_DOCUMENT_CHARACTERS_PER_BOT:-2000000}
      MAX_DOCUMENTS_PER_USER: ${MAX_DOCUMENTS_PER_USER:-100}
      MAX_DOCUMENT_CHARACTERS_PER_USER: ${MAX_DOCUMENT_CHARACTERS_PER_USER:-10000000}
      MAX_DOCUMENT_CHUNKS_PER_UPLOAD: ${MAX_DOCUMENT_CHUNKS_PER_UPLOAD:-256}
      # Worker tuning
      DOCUMENT_INDEX_LEASE_SECONDS: ${DOCUMENT_INDEX_LEASE_SECONDS:-180}
      DOCUMENT_INDEX_CONCURRENCY: ${DOCUMENT_INDEX_CONCURRENCY:-1}
      # AI
      AI_MAX_OUTPUT_TOKENS: ${AI_MAX_OUTPUT_TOKENS:-600}
      AI_PROVIDER_CONCURRENCY: ${AI_PROVIDER_CONCURRENCY:-8}
      AI_EMBEDDING_TIMEOUT: ${AI_EMBEDDING_TIMEOUT:-30}
      # Email
      SMTP_HOST: ${SMTP_HOST:-}
      SMTP_PORT: ${SMTP_PORT:-587}
      SMTP_USER: ${SMTP_USER:-}
      SMTP_PASSWORD: ${SMTP_PASSWORD:-}
      SMTP_FROM: ${SMTP_FROM:-no-reply@example.com}
    depends_on:
      migrate:
        condition: service_completed_successfully
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 15s
    restart: unless-stopped
    deploy:
      resources:
        limits:
          memory: 1G
        reservations:
          memory: 512M

  web:
    build:
      context: ./frontend
      target: production
      args:
        VITE_API_URL: ${VITE_API_URL:-}
    depends_on:
      - api
    restart: unless-stopped

volumes:
  flowforge_postgres_data:
```

### 3.2 Key Docker Security Practices

| Practice | Implementation |
|----------|----------------|
| **Non-root user** | Backend `Dockerfile` creates `flowforge` user, runs as `USER flowforge` |
| **No secrets in image** | All secrets via environment variables at runtime |
| **Health checks** | Both PostgreSQL (`pg_isready`) and API (`/health/ready`) |
| **Restart policy** | `unless-stopped` for production services |
| **Resource limits** | Memory limits set to prevent OOM |
| **Read-only root FS** | Consider adding `read_only: true` + tmpfs for `/tmp` |

### 3.3 PostgreSQL Port Exposure — Critical Review

**Current (docker-compose.postgres.yml):** `ports: - "5432:5432"` — **Binds on ALL interfaces (0.0.0.0)**

**Production Recommendation:** `ports: - "127.0.0.1:5432:5432"` — **Loopback only**

| Mapping | Exposure | Use Case |
|---------|----------|----------|
| `5432:5432` | All host interfaces (0.0.0.0) | Development only; external tools |
| `127.0.0.1:5432:5432` | Loopback only (127.0.0.1) | **Production** — prevents external access |

**Why Loopback Only?**
- PostgreSQL authenticates via password; no need to expose to network
- API connects via Docker network (`postgres:5432`), not host port
- External access (if needed) should use SSH tunnel or VPN
- Reduces attack surface

**Docker Network Communication:** Unaffected — API uses `postgres:5432` (service name) inside Docker network.

---

## 4. Database Migrations

### 4.1 Execution Procedure

```bash
# 1. Ensure PostgreSQL is running and healthy
docker compose -f docker-compose.prod.yml up -d postgres

# 2. Run migrations (one-time, before API starts)
docker compose -f docker-compose.prod.yml run --rm migrate

# 3. Verify migration status
docker compose -f docker-compose.prod.yml run --rm migrate alembic current
```

### 4.2 Migration Safety

| Aspect | Status |
|--------|--------|
| **Downgrade support** | Only last 4 migrations (non-data-bearing) |
| **Data loss risk** | First 3 migrations block downgrade (data-bearing) |
| **Zero-downtime** | Not guaranteed; plan maintenance window |
| **Backup before migrate** | **Required** — see Backup & Recovery guide |

---

## 5. Reverse Proxy Configuration

### 5.1 Nginx (Frontend + API Proxy)

```nginx
# /etc/nginx/conf.d/flowforge.conf
upstream api_backend {
    server 127.0.0.1:8000;  # API container port
    keepalive 32;
}

server {
    listen 80;
    listen [::]:80;
    server_name app.example.com api.example.com;

    # Redirect to HTTPS
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name app.example.com;

    ssl_certificate /etc/letsencrypt/live/app.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/app.example.com/privkey.pem;

    # Frontend static files
    root /var/www/flowforge/frontend;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    # Proxy API calls
    location /api/ {
        proxy_pass http://api_backend;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Correlation-ID $request_id;  # Requires nginx request_id module
        
        # WebSocket support for future
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        
        # Timeouts
        proxy_connect_timeout 5s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;
    }

    # Health endpoints (no auth, allow monitoring)
    location /health {
        proxy_pass http://api_backend;
        access_log off;
    }
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name api.example.com;

    ssl_certificate /etc/letsencrypt/live/api.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.example.com/privkey.pem;

    location / {
        proxy_pass http://api_backend;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Correlation-ID $request_id;
    }
}
```

### 5.2 Caddy (Alternative — Auto HTTPS)

```caddy
# Caddyfile
{
    email admin@example.com
}

app.example.com {
    root * /var/www/flowforge/frontend
    try_files {path} /index.html
    file_server

    handle_path /api/* {
        reverse_proxy api_backend:8000 {
            header_up X-Forwarded-For {remote_host}
            header_up X-Forwarded-Proto {scheme}
        }
    }

    handle /health* {
        reverse_proxy api_backend:8000
    }
}

api.example.com {
    reverse_proxy api_backend:8000 {
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
}
```

---

## 6. SSL/TLS Configuration

| Component | Method |
|-----------|--------|
| **Frontend (app.example.com)** | Let's Encrypt via Certbot (Nginx) or Caddy auto-HTTPS |
| **API (api.example.com)** | Same certificate (wildcard or SAN) or separate |
| **Widget domains** | Must be in `CORS_ORIGINS` and have valid TLS |

**Cookie Security (Production):**
- `Secure: true` (only over HTTPS) — enforced when `APP_ENV=production`
- `SameSite: Lax` — CSRF protection with cross-site navigation
- `HttpOnly: true` — No JavaScript access
- `Domain: .example.com` — If using `COOKIE_DOMAIN` for subdomain sharing

---

## 7. Scaling Considerations

### 7.1 Horizontal Scaling (Multiple API Replicas)

```yaml
# docker-compose.prod.yml addition
  api:
    # ... existing config
    deploy:
      replicas: 3
      resources:
        limits:
          memory: 1G
```

**What works automatically:**
- ✅ Rate limiting (shared PostgreSQL)
- ✅ Background job queue (shared PostgreSQL, `FOR UPDATE SKIP LOCKED`)
- ✅ Session/auth (JWT in cookies, stateless)
- ✅ Database connections (pool per replica)

**What needs attention:**
- ⚠️ `DOCUMENT_INDEX_CONCURRENCY` — Total workers = replicas × concurrency
- ⚠️ `AI_PROVIDER_CONCURRENCY` — Total concurrent AI requests across replicas
- ⚠️ Log aggregation — Need centralized logging (Loki, ELK, CloudWatch)

### 7.2 Vertical Scaling

| Resource | Recommendation |
|----------|----------------|
| **API Memory** | 512MB-1GB per replica (embeddings batch processing) |
| **PostgreSQL Memory** | 1-4GB (shared_buffers = 25% RAM, work_mem = 16-64MB) |
| **PostgreSQL CPU** | 2-4 vCPU for concurrent queries |

---

## 8. Monitoring & Alerting

### 8.1 Health Endpoints

| Endpoint | Purpose | Expected Response |
|----------|---------|-------------------|
| `GET /health/live` | Liveness (k8s livenessProbe) | 200 `{"status": "alive"}` |
| `GET /health/ready` | Readiness (k8s readinessProbe) | 200 `{"status": "ready", "checks": {...}}` or 503 |
| `GET /health` | Basic check | 200 `{"status": "ok"}` |

### 8.2 Key Metrics to Alert On

| Metric | Warning | Critical |
|--------|---------|----------|
| API latency (p95) | > 1s | > 5s |
| Error rate (5xx) | > 1% | > 5% |
| DB connection pool usage | > 80% | > 95% |
| Background job queue depth | > 10 | > 50 |
| Background job failure rate | > 5% | > 20% |
| Disk usage (PostgreSQL) | > 70% | > 85% |
| Memory usage (API) | > 80% | > 90% |

### 8.3 Log Queries (Structured JSON)

```bash
# Errors with correlation ID
jq 'select(.level=="ERROR") | {timestamp, correlation_id, message, logger}' /var/log/flowforge/api.log

# Slow requests (>1s)
jq 'select(.duration_ms > 1000) | {timestamp, correlation_id, method, path, duration_ms}' /var/log/flowforge/api.log

# Background job failures
jq 'select(.logger=="flowforge.document_index" and .level=="ERROR")' /var/log/flowforge/api.log
```

---

## 9. Deployment Checklist

### Pre-Deployment

- [ ] Generate strong `SECRET_KEY` (32+ bytes hex)
- [ ] Generate strong `POSTGRES_PASSWORD`
- [ ] Obtain `OPENAI_API_KEY` from provider
- [ ] Configure `CORS_ORIGINS` with explicit production domains
- [ ] Set `APP_PUBLIC_URL` to production API URL
- [ ] Configure `ALLOWED_HOSTS` to production hostnames
- [ ] Set `COOKIE_DOMAIN` if using subdomains
- [ ] Configure SMTP credentials for email
- [ ] Prepare TLS certificates (Let's Encrypt or purchased)
- [ ] Set `DOCUMENT_INDEX_LEASE_SECONDS=180` (reduced from 600)
- [ ] Review all rate limit settings for production traffic

### Deployment

- [ ] Deploy `docker-compose.prod.yml` with loopback PostgreSQL port
- [ ] Run migrations before starting API
- [ ] Verify health endpoints: `/health/live`, `/health/ready`
- [ ] Test authentication flow (login, register, password reset)
- [ ] Test widget capability token generation
- [ ] Test document upload and indexing
- [ ] Verify rate limiting works across replicas
- [ ] Verify logs are structured JSON with correlation IDs

### Post-Deployment

- [ ] Configure log aggregation (Loki, ELK, CloudWatch)
- [ ] Set up monitoring alerts (see Section 8.2)
- [ ] Configure backup schedule (see Backup & Recovery guide)
- [ ] Document incident response runbooks
- [ ] Conduct load test to verify capacity

---

## 10. Environment Comparison

| Aspect | Development | Staging | Production |
|--------|-------------|---------|------------|
| **Database** | SQLite | PostgreSQL | PostgreSQL |
| **PostgreSQL Port** | `5432:5432` (all interfaces) | `127.0.0.1:5432:5432` | `127.0.0.1:5432:5432` |
| **APP_ENV** | `development` | `staging` | `production` |
| **SECRET_KEY** | Default (warns) | Unique | Unique, 32+ bytes |
| **CORS_ORIGINS** | `http://localhost:5173` | Staging domains | Production domains |
| **Cookies** | `Secure=false` | `Secure=true` | `Secure=true` |
| **LOG_LEVEL** | `DEBUG` | `INFO` | `INFO`/`WARNING` |
| **LOG_FORMAT** | `text` | `json` | `json` |
| **Worker Lease** | 600s | 180s | configurable (default 600s, recommended 180-300s with heartbeat) |
| **Replicas** | 1 | 1-2 | 2+ |
| **TLS** | None (HTTP) | Let's Encrypt | Let's Encrypt/Cert |
| **Backups** | None | Manual | Automated (daily) |

---

## 11. Rollback Procedure

```bash
# 1. Stop new API replicas
docker compose -f docker-compose.prod.yml stop api

# 2. If migration was run, restore database from backup
# See BACKUP_AND_RECOVERY.md for restore procedure

# 3. Start previous API version (ensure image tag is pinned)
docker compose -f docker-compose.prod.yml up -d api

# 4. Verify health
curl https://api.example.com/health/ready
```

**Critical:** Always pin Docker image tags (`flowforge/backend:v1.2.3`), never use `latest`.

---

**Document Status:** ✅ **Complete** — Describes actual architecture, not imagined future.