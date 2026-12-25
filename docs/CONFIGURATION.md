# Configuration

This document describes all configuration options for FlowForge.

## Environment Variables

All configuration is done through environment variables. The `.env` file is read at startup.

### Required Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `APP_ENV` | Application environment. Affects which schema upgrade path is used. | `development` or `production` |
| `SECRET_KEY` | Secret key for signing sessions and JWT tokens. Must be at least 32 characters for production. | `a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6` |
| `DATABASE_URL` | Connection string for the database. | `sqlite:///./flowforge.db` or `postgresql://user:pass@localhost:5432/flowforge` |

### Optional Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `CORS_ORIGINS` | Comma-separated list of allowed CORS origins. Use `*` only in development without credentials. | `http://localhost:5173` |
| `OPENAI_API_KEY` | API key for OpenAI-compatible service (required for AI responses and embeddings). | (not set) |
| `OPENAI_MODEL` | Default model for AI responses. | `gpt-4o-mini` |
| `OPENAI_EMBEDDING_MODEL` | Model name for generating document embeddings. | `text-embedding-3-small` |
| `OPENAI_EMBEDDING_DIMENSIONS` | Dimensionality of embeddings. Must match the chosen model's output. | `1536` |
| `LOG_LEVEL` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`). | `INFO` |
| `LOG_FORMAT` | Log output format (`json` or `plain`). | `json` |

### CORS Configuration

The `CORS_ORIGINS` variable should contain a comma-separated list of allowed origins:

```
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

In production, specify only the actual domains that will access the frontend. Do not use `*` when credentials are enabled.

### AI Provider Configuration

To enable AI-powered responses and RAG:

1. Set `OPENAI_API_KEY` to your OpenAI-compatible API key
2. Optionally set `OPENAI_MODEL` for the default response model
3. Optionally set `OPENAI_EMBEDDING_MODEL` and `OPENAI_EMBEDDING_DIMENSIONS` for embeddings

**Without an API key:**
- The chat will use lexical retrieval only
- Greetings are answered directly
- The system will show passages it finds or report insufficient context

**With an API key:**
- RAG combines lexical results with embeddings from the configured model
- If the embeddings provider fails, lexical search continues as a fallback

### Development vs Production

#### Development (`APP_ENV=development`)

- Uses loopback PostgreSQL binding (`127.0.0.1`)
- Development schema upgrade runs on first startup
- Debug logging may be enabled
- SQLite is the default database

#### Production (`APP_ENV=production`)

- PostgreSQL should use loopback binding for security
- No development schema upgrade (assumes migrations have been run)
- Production-grade logging recommended
- Use a managed PostgreSQL service or your own server

### Validation at Startup

The application validates required environment variables on startup. If `SECRET_KEY` is missing or insecure, the app will fail to start with a clear error message. This prevents accidental deployment with default secrets.