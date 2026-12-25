# Installation — FlowForge

FlowForge can be installed using Docker Compose. This is the recommended and most reliable method for getting up and running. A native installation method also exists for users who prefer not to use Docker, but this requires manually installing Python, Node.js, and PostgreSQL.

## Prerequisites

- **Docker** and **Docker Compose** must be installed on your system (recommended method)
- **Python 3.11+** (for native installation)
- **Node.js 18+** and **npm** (for native installation, frontend build)
- **PostgreSQL 13+** (required for production; SQLite is default for development)

## Quick Start — Docker Compose

Follow these steps to get FlowForge running in minutes using Docker Compose:

### 1. Clone the repository

```bash
git clone https://github.com/victorH22BR/flowforge.git
cd flowforge
```

### 2. Configure environment variables

Copy the environment example and adjust the values as needed. **For Docker Compose PostgreSQL production deployments, use `docker-compose.postgres.yml`:**

```bash
# For development (SQLite, default)
cp backend/.env.example .env
```

```bash
# For production (PostgreSQL)
# Copy the postgres compose file and configure environment variables
cp docker-compose.postgres.yml docker-compose.override.yml
```

Edit the `.env` file or override environment variables:

```bash
nano .env
```

**Required environment variables:**

| Variable | Description | Default |
|----------|-------------|---------|
| `APP_ENV` | Application environment (`development` or `production`) | `development` |
| `SECRET_KEY` | Secret key for session signing (must be at least 32 characters) | Required - no default |
| `DATABASE_URL` | Database connection string | `sqlite:///./flowforge.db` |
| `CORS_ORIGINS` | Allowed CORS origins (comma-separated) | `http://localhost:5173` |
| `OPENAI_API_KEY` | API key for OpenAI-compatible provider | (optional) |
| `OPENAI_MODEL` | Default AI model for responses | `gpt-4o-mini` |
| `OPENAI_EMBEDDING_MODEL` | Embedding model name | `text-embedding-3-small` |
| `OPENAI_EMBEDDING_DIMENSIONS` | Embedding dimensions (default: 1536) | `1536` |

**Important:** Never use the insecure default `SECRET_KEY` value in production. Generate a strong random key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

### 3. Start the application

For development (SQLite via docker compose):

```bash
docker compose up -d
```

For production (PostgreSQL via docker-compose.postgres.yml):

```bash
docker compose -f docker-compose.postgres.yml up -d
```

### 4. Wait for initialization

The first startup will run Alembic migrations to initialize the database. Wait until the services are healthy:

```bash
docker compose ps
```

You should see all services running without errors.

### 5. Access the frontend

Open your browser at `http://localhost:5173` (or the port configured in your `CORS_ORIGINS`).

### 6. Create an account

Click "Sign up" and create your first account.

### 7. Create a chatbot

After logging in, create your first chatbot through the dashboard.

### 8. Upload documents

Upload PDF, TXT, MD, or CSV files to teach your chatbot about your business.

### 9. Wait for document indexing

Document indexing runs automatically after upload. Wait for the indexing status to show "completed".

### 10. Test RAG questions

Use the Playground tab to ask questions about your documents. The chatbot will use RAG (Retrieval-Augmented Generation) to provide answers with source references.

### 11. Publish the widget

Publish your chatbot and copy the embed code to add it to your website.

## Quick Start — Native (Alternative)

If you prefer not to use Docker, you can install FlowForge natively, but this requires:

1. **Python 3.11+** with pip
2. **Node.js 18+** with npm
3. **PostgreSQL 13+** (for production use; SQLite available for development)

### Native Installation Steps

```bash
# 1. Clone the repository
git clone https://github.com/victorH22BR/flowforge.git
cd flowforge

# 2. Install backend dependencies
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Install frontend dependencies
cd ../frontend
npm install

# 4. Configure environment
cp backend/.env.example .env
# Edit .env with your configuration

# 5. Initialize the database (PostgreSQL required for production)
# For PostgreSQL:
createdb flowforge
# For SQLite (default):
# The database will be created at ./flowforge.db on first run

# 6. Run Alembic migrations
cd ../backend
alembic upgrade head

# 7. Start the backend
cd ..
# From the root, or from the backend directory:
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 8. Start the frontend
cd frontend
npm run dev
```

## Docker Compose Services

The following services are started by `docker compose up`:

| Service | Port | Description |
|---------|------|-------------|
| `api` | 8000 | FastAPI backend application |
| `web` | 5173 | React + TypeScript frontend |
| `migrate` | N/A | Runs Alembic migrations on startup |

## docker-compose.postgres.yml Configuration

For production PostgreSQL deployments, use `docker-compose.postgres.yml` which includes:

- **PostgreSQL service** — Database server with `POSTGRES_USER=flowforge`, `POSTGRES_PASSWORD=devpassword`, `POSTGRES_DB=flowforge`
- **API service** — Configured with `DATABASE_URL=postgresql+psycopg://flowforge:devpassword@postgres:5432/flowforge`
- **Migrate service** — Runs `alembic upgrade head` with the correct DATABASE_URL from the environment (thanks to the alembic env.py fix that prioritizes env vars over .env file defaults)
- **Web service** — React frontend on port 5173

### Environment Variables for PostgreSQL Compose

The `docker-compose.postgres.yml` sets the following variables:

| Variable | Value (from compose) |
|----------|---------------------|
| `POSTGRES_USER` | `flowforge` |
| `POSTGRES_PASSWORD` | `devpassword` |
| `POSTGRES_DB` | `flowforge` |
| `DATABASE_URL` | `postgresql+psycopg://flowforge:devpassword@postgres:5432/flowforge` |
| `POSTGRES_HOST` | `postgres` |

### Critical: Alembic URL Precedence Fix

The alembic migration system was fixed to prioritize the `DATABASE_URL` environment variable over the `.env` file's default SQLite URL. This ensures that `docker-compose.postgres.yml`'s `DATABASE_URL` always takes precedence, making PostgreSQL migrations work correctly via Docker Compose.

Without this fix, the alembic.ini default SQLite URL would always be used, making PostgreSQL migrations impossible via compose.

## Native Configuration

All configuration is done through environment variables. The `.env` file is read at startup.

### Required Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `APP_ENV` | Application environment. Affects which schema upgrade path is used. | `development` or `production` |
| `SECRET_KEY` | Secret key for signing sessions and JWT tokens. Must be at least 32 characters for production. | `a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6` |
| `DATABASE_URL` | Connection string for the database. | `sqlite:///./flowforge.db` or `postgresql+psycopg://user:pass@localhost:5432/flowforge` |

### Optional Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `CORS_ORIGINS` | Comma-separated list of allowed CORS origins. | `http://localhost:5173` |
| `OPENAI_API_KEY` | API key for OpenAI-compatible service (required for AI responses and embeddings). | (not set) |
| `OPENAI_MODEL` | Default model for AI responses. | `gpt-4o-mini` |
| `OPENAI_EMBEDDING_MODEL` | Model name for generating document embeddings. | `text-embedding-3-small` |
| `OPENAI_EMBEDDING_DIMENSIONS` | Dimensionality of embeddings. Must match the chosen model's output. | `1536` |
| `LOG_LEVEL` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`). | `INFO` |
| `LOG_FORMAT` | Log output format (`json` or `plain`). | `json` |

### Validation at Startup

The application validates required environment variables on startup. If `SECRET_KEY` is missing or insecure, the app will fail to start with a clear error message. This prevents accidental deployment with default secrets.

## Post-Installation

### First Steps

After installation, complete these steps:

1. **Access the frontend** at `http://localhost:5173`
2. **Create an account** via the sign-up page
3. **Log in** to the dashboard
4. **Create a chatbot** with a name and instructions
5. **Upload documents** (PDF, TXT, MD, CSV formats supported)
6. **Wait for indexing** to complete
7. **Test RAG questions** in the Playground
8. **Publish the widget** and copy the embed code

### Health Endpoints

- `GET /health/live` — Returns 200 always (liveness probe)
- `GET /health/ready` — Returns 200 when API can connect to database, 503 when not ready

### Logs

```bash
# View Docker Compose service logs
docker compose logs api
docker compose logs web
docker compose logs migrate
```

## Production Checklist

- [ ] Set a strong `SECRET_KEY` (32+ characters, generated via `python -c "import secrets; print(secrets.token_hex(32))"`)
- [ ] Set `APP_ENV=production`
- [ ] Configure `CORS_ORIGINS` with actual domain(s) (no `*` when credentials enabled)
- [ ] Configure `OPENAI_API_KEY` if AI responses are needed
- [ ] Use `docker-compose.postgres.yml` for PostgreSQL production deployments
- [ ] Ensure PostgreSQL is not publicly exposed (loopback binding only)
- [ ] Set up regular database backups using `backup-scripts/backup_database.sh`
- [ ] Verify health endpoints return expected responses
- [ ] Test restart persistence (services should resume state)

## Troubleshooting

| Problem | Cause | Solution |
|---------|-------|----------|
| Services won't start | Missing or insecure SECRET_KEY | Generate a 32+ character SECRET_KEY |
| Database connection failed | DATABASE_URL misconfigured | Verify DATABASE_URL matches your database type |
| CORS errors | CORS_ORIGINS doesn't include frontend origin | Add `http://localhost:5173` to CORS_ORIGINS |
| Indexing stuck | Document too large or unsupported format | Check file size and format |
| RAG returns no results | No embeddings provider configured | Set OPENAI_API_KEY or ensure documents have extractable text |
| Widget not loading | Widget origin not in CORS_ORIGINS | Add your website domain to CORS_ORIGINS |
| Login fails | Session cookie not stored | Ensure cookies are enabled; try different browser |

### Common Fixes

- **Restart services**: `docker compose restart`
- **View logs**: `docker compose logs -f api`
- **Reset database**: Remove `flowforge.db` (SQLite) or drop/recreate PostgreSQL database
- **Re-run migrations**: `alembic upgrade head`

## Supported Document Formats

- **PDF**: Portable documents (text extractable)
- **TXT**: Plain text files
- **MD**: Markdown files
- **CSV**: Comma-separated value files with headers

### Document Limits

- Maximum file size: 5 MB
- Maximum characters per document: 500,000
- Maximum documents per bot: 25
- Maximum characters per bot: 2,000,000
- Maximum documents per user: 100
- Maximum characters per user: 10,000,000
- Maximum chunks per upload: 256

## FAQ

**Q: Can I use FlowForge without an AI provider?**

A: Yes. Without an `OPENAI_API_KEY`, the chat uses lexical retrieval only. Greetings are answered directly, and the system shows passages it finds or reports insufficient context.

**Q: Can I use PostgreSQL with Docker Compose?**

A: Yes. Use `docker-compose.postgres.yml` which configures PostgreSQL and sets `DATABASE_URL` via environment variables. The alembic fix ensures migrations use the PostgreSQL URL.

**Q: Is FlowForge suitable for production?**

A: FlowForge is functional for development and staging. Production SaaS readiness still requires attention to operational and privacy features. See Security Limitations in the README.

**Q: How are documents stored?**

All document content, chunks, and embeddings are stored in PostgreSQL. There is no separate file storage.