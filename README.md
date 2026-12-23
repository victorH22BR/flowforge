<p align="center">
  <img src="assets/banner.svg" alt="FlowForge — a platform for building customer support assistants" width="100%">
</p>

<p align="center">
  <a href="https://github.com/victorH22BR/flowforge/actions/workflows/ci.yml"><img src="https://github.com/victorH22BR/flowforge/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/status-MVP%20in%20development-6d5dfc" alt="MVP in development">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22a06b" alt="MIT License"></a>
</p>

<p align="center">
  <strong>Build support assistants, teach them with your documents, and publish them on your website.</strong>
</p>

<p align="center">
  <a href="#about-the-project">About</a> ·
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/GUIA_USUARIO.md">User guide</a> ·
  <a href="docs/API.md">API</a>
</p>

## About the project

FlowForge is an open source, MVP-stage project for configuring customer support chatbots with a business's information and embedding them in websites. The repository contains a web dashboard built with React and TypeScript, a FastAPI backend, and a JavaScript widget.

> **Status:** functional for development and staging; not yet recommended as a production SaaS service. Search combines lexical results with optional OpenAI embeddings, the default storage is SQLite (PostgreSQL supported), and operational and privacy features still need to evolve for production readiness.

## Features

- Sign-up, login, and per-user isolated chatbot management.
- Configuration of name, company, instructions, welcome message, and theme color.
- Document upload for PDF, TXT, MD, and CSV, with configurable size and character limits.
- Persistence of documents, conversations, and messages per chatbot.
- Hybrid search: local lexical retrieval and optional OpenAI embeddings.
- Limited conversation history (up to 6 previous messages, 1,000 characters each) sent to the model.
- Per-chatbot configurable allowed domains for the public widget.
- Visual document management with metadata, upload states, and deletion.
- Publishing workflow with status, preview, embed snippet, and copy-to-clipboard.
- Responsive interface for desktop and mobile devices.
- Different responses for greetings and out-of-context questions when no AI provider is configured.
- Conversation testing in the Playground (ephemeral — not persisted) and conversation history in the dashboard (persisted from public widget).
- Embeddable widget for websites via a JavaScript snippet.
- Optional integration with an OpenAI-compatible API for response generation and embeddings.
- Rate limits for authentication, public chat, and widget capability requests.
- Structured request logs and an internal metrics endpoint.
- Alembic migrations and a staging environment configuration.
- Backend and frontend test suites integrated into CI.

Without an AI key, the chat uses lexical retrieval, answers greetings directly, and either shows the passages it found or says it did not find enough context. With `OPENAI_API_KEY`, RAG can combine lexical results with embeddings from the configured model. If the embeddings provider fails, lexical search continues as a fallback.

## Interface

<p align="center">
  <img src="assets/screenshots/dashboard.png" alt="FlowForge dashboard overview" width="82%">
</p>
<p align="center">
  <sub>Dashboard in its initial state, with no user data.</sub>
</p>

<details>
  <summary>View login screen</summary>
  <p align="center">
    <img src="assets/screenshots/login.png" alt="FlowForge login screen" width="65%">
  </p>
</details>

## Quick start

### With Docker Compose

Requires Docker Engine and Docker Compose:

```bash
docker compose up --build
```

After startup:

| Service | Address |
|---|---|
| Dashboard | <http://localhost:5173> |
| API | <http://localhost:8000> |
| Interactive documentation | <http://localhost:8000/docs> |
| Health check | <http://localhost:8000/health> |

Compose uses SQLite and persists data in the `flowforge_data` volume. To use an AI provider, set `OPENAI_API_KEY` in your environment before starting the services.

### Local setup

Requires Python 3.11 or higher, Node.js 22, and npm.

**1. Start the API:**

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

**2. In another terminal, start the dashboard:**

```bash
cd frontend
npm ci
npm run dev
```

The dashboard uses `http://localhost:8000` as the default API URL. To point it to a different address, set `VITE_API_URL` before starting Vite or generating the build.

If the dashboard is opened via `127.0.0.1:5173` or a local network address, configure those origins in `CORS_ORIGINS`:

```bash
export CORS_ORIGINS='http://localhost:5173,http://127.0.0.1:5173,http://192.168.15.8:5173'
```

## Configuration

The API reads settings from the environment and from `backend/.env`. The available options and their default values are in [`backend/.env.example`](backend/.env.example).

In addition to the upload size limit (`MAX_DOCUMENT_BYTES`, default 5 MB), the extracted text is limited by `MAX_DOCUMENT_CHARACTERS` (default 500,000 characters). Files that exceed either limit are rejected without saving partial content.

RAG combines local lexical ranking with OpenAI embeddings when `OPENAI_API_KEY` is configured. Without a key, search remains available using lexical retrieval.

The main options related to chat and documents are:

| Variable | Default | Purpose |
|---|---:|---|
| `OPENAI_API_KEY` | empty | Enables response generation through the compatible provider |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model used for responses |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Model used for embeddings |
| `AI_MAX_OUTPUT_TOKENS` | `600` | Maximum response token limit |
| `MAX_DOCUMENT_BYTES` | `5242880` | Maximum upload size |
| `MAX_DOCUMENT_CHARACTERS` | `500000` | Maximum extracted text size |
| `PUBLIC_CHAT_RATE_LIMIT_PER_MINUTE` | `20` | Chat limit per IP |
| `PUBLIC_CHAT_DAILY_LIMIT_PER_BOT` | `500` | Daily limit per chatbot |
| `RETENTION_DAYS` | `365` | Maximum age used by conversation cleanup |
| `SMTP_HOST` | empty | Optional SMTP server for email |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` | empty | Optional SMTP user |
| `SMTP_PASSWORD` | empty | Optional SMTP password |
| `SMTP_FROM` | `no-reply@flowforge.local` | Email sender address |

Additional configuration options (see `.env.example` for the complete list):
- `API_BASE_URL` — Base URL used for generating the widget embed snippet (default: `http://localhost:8000`)
- `CORS_ORIGINS` — Comma-separated allowed origins for the dashboard
- `SECRET_KEY` — Secret for signing cookies and tokens (min 32 chars; **must** be set uniquely in production)
- `APP_ENV` — Set to `production` to enable Secure cookies and other production defaults
- `DATABASE_URL` — Connection string (defaults to SQLite `sqlite:///./flowforge.db`)

For production, use `APP_ENV=production`, set a random, unique `SECRET_KEY` of at least 32 characters, define explicit origins in `CORS_ORIGINS`, and terminate TLS at a trusted proxy/ingress. Do not use the default Compose key. See [Security and privacy](docs/SEGURANCA.md) before exposing the application.

## Tests

```bash
# Backend
cd backend
pip install -r requirements.txt
pytest -q
```

In another terminal, from the repository root:

```bash
cd frontend
npm ci
npm test
npm run build
```

The backend has unit and integration tests for authentication, privacy between chatbots, upload, document extraction, chat, rate limiting, and automated evaluation of the RAG corpus. The frontend has session and interface tests using Vitest and Testing Library.

The RAG corpus quality report can be run with:

```bash
cd backend
python -m app.rag_eval
```

CI runs the backend tests with Python 3.12, and the frontend tests and build with Node.js 22, on pushes and pull requests.

### Database migrations

The project includes an initial Alembic configuration:

```bash
cd backend
alembic -c ../alembic.ini upgrade head
```

To create a new revision after model changes:

```bash
alembic -c ../alembic.ini revision --autogenerate -m "change description"
```

For quick local development, the lifespan still uses `create_all`. In production, use Alembic migrations instead of relying only on automatic creation.

### Staging environment

There is a separate configuration in [`docker-compose.staging.yml`](docker-compose.staging.yml):

```bash
SECRET_KEY='a-secret-key-with-at-least-32-characters' \
CORS_ORIGINS='https://dashboard.example.com' \
docker compose -f docker-compose.staging.yml up --build
```

Also set `OPENAI_API_KEY` and `VITE_API_URL` when needed.

The staging compose file runs migrations before the API starts, uses PostgreSQL, and serves the static dashboard build via Nginx. Configure `PUBLIC_HOST` DNS to the server and allow inbound traffic on ports 80/443 for Caddy to obtain and renew TLS certificates.

### PostgreSQL

To start the API, the dashboard, and PostgreSQL 16:

```bash
POSTGRES_PASSWORD='database-password' \
SECRET_KEY='a-secret-key-with-at-least-32-characters' \
CORS_ORIGINS='http://localhost:5173' \
docker compose -f docker-compose.postgres.yml up --build
```

Before deploying, run the migrations:

```bash
DATABASE_URL='postgresql+psycopg://user:password@localhost:5432/flowforge' \
alembic -c alembic.ini upgrade head
```

**Note:** The PostgreSQL setup does **not** currently include the `pgvector` extension. Embeddings are stored in standard tables and similarity search is performed via application-level cosine similarity (not a native vector index).

### Sample data

A ready-made dataset for testing a coffee shop assistant is available in [`docs/exemplos/cafe-salvador/`](docs/exemplos/cafe-salvador/):

- `cardapio.txt`: drinks, food, add-ons, and payment methods
- `horario-local.txt`: opening hours and address
- `politicas.txt`: cancellation, exchange, and refund policies

These files can be uploaded through the **Knowledge base** tab and tested in the **Playground** tab.

## Observability

The API logs the method, path, status, and duration of requests in JSON. Operational counts are available only to authenticated users at `GET /api/metrics` and `GET /metrics`.

This endpoint is not a substitute for metrics, distributed tracing, or error monitoring in production.

## Current limitations

- Optional embeddings depend on an external provider; there is no OCR or persistent vector database (embeddings stored in standard SQL tables).
- The dashboard uses an `HttpOnly` cookie exclusively, with `Secure` and `SameSite=Lax` in production. Bearer tokens remain accepted only for API compatibility.
- The widget can restrict origins per chatbot, but the list does not replace HTTPS and additional security controls.
- The widget allowlist limits public use by domain, but it does not authenticate visitors and does not replace authentication or abuse mitigation.
- No queue/worker for processing large documents; embedding generation runs inline.
- SQLite as the default database; concurrent load and production operation have not been validated.
- No email confirmation, password recovery, billing, or complete usage metrics.
- Data retention, export, and deletion policies still need to be defined.
- The model receives up to six previous messages from the conversation, with a limit of 1,000 characters per message.
- No distributed rate limiting (Redis-backed), production backups, or production observability stack.
- No native pgvector index in PostgreSQL (vector similarity is computed in application code).

These limitations and the next steps are detailed in [Scope](docs/ESCOPO.md) and [Roadmap](docs/ROADMAP.md).

## Documentation

| Document | Contents |
|---|---|
| [User guide](docs/GUIA_USUARIO.md) | Sign-up, configuration, documents, testing, and publishing |
| [API reference](docs/API.md) | Endpoints, authentication, and examples |
| [Architecture](docs/ARQUITETURA.md) | Components and flows currently implemented |
| [Scope](docs/ESCOPO.md) | Feature status and MVP goals |
| [Roadmap](docs/ROADMAP.md) | Planned improvements |
| [Security and privacy](docs/SEGURANCA.md) | Controls, configuration, and known gaps |
| [Contributing](CONTRIBUTING.md) | Environment, validations, and pull request workflow |

## Contributing

Reports, suggestions, and pull requests are welcome. For larger changes, please open an issue to discuss the proposal before starting. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for instructions.

## License

Distributed under the [MIT](LICENSE) license.
