# Troubleshooting

This document covers common issues and their solutions.

## Installation Issues

### Docker Compose services won't start

**Symptoms:** `docker compose up -d` fails or services keep restarting.

**Checks:**
- Verify Docker is running: `docker info`
- Check logs: `docker compose logs -f`
- Ensure `.env` file exists and has required variables
- Verify `SECRET_KEY` is set (no insecure defaults)

### "Connection refused" on localhost:8000

**Symptoms:** Backend API not responding.

**Checks:**
- Verify backend service is running: `docker compose ps`
- Check if port 8000 is already in use
- Verify DATABASE_URL is correct

### Migration errors

**Symptoms:** Alembic migration failures on first startup.

**Checks:**
- Ensure `.env` has `APP_ENV=development` for first-run schema upgrade
- Check that no stale database files exist from previous installations
- View migration output: `docker compose logs backend`

## Runtime Issues

### AI provider errors

**Symptoms:** Chatbot cannot generate responses or embeddings.

**Checks:**
- Verify `OPENAI_API_KEY` is set correctly
- Check `OPENAI_MODEL` is a valid model name
- Verify network connectivity to the AI provider
- View application logs at `GET /api/metrics` (authenticated)

### Document upload fails

**Symptoms:** Upload returns error or file is not processed.

**Checks:**
- Verify file type is supported (PDF, TXT, MD, CSV)
- Check file size limits (configured in settings)
- View indexing status in the dashboard
- Ensure `embedding_model` and `embedding_dimensions` columns exist in the database

### Widget not displaying

**Symptoms:** Embedded widget shows no content or errors.

**Checks:**
- Verify the chatbot is published (status: `published`)
- Check CORS origins include your domain
- Verify origin restrictions are configured correctly
- Ensure HTTPS is used in production

### Authentication issues

**Symptoms:** Cannot log in or sessions expire quickly.

**Checks:**
- Verify `SECRET_KEY` is set to a strong random value
- Check that `CORS_ORIGINS` includes your frontend domain
- Clear browser cookies and try again
- Ensure `APP_ENV` is consistent between starts

### Database connection issues

**Symptoms:** Cannot connect to the database.

**Checks:**
- Verify `DATABASE_URL` is correct
- For PostgreSQL: ensure the database and user exist
- For SQLite: ensure the data directory is writable
- Check PostgreSQL health in docker compose: `docker compose logs pg`

## Performance Issues

### Slow document indexing

**Symptoms:** Indexing takes a long time or times out.

**Checks:**
- Large documents may take longer to process
- Consider chunking large files before upload
- Verify embeddings model is not causing delays
- Check system resources (CPU, memory)

### Slow API responses

**Symptoms:** High latency on API calls.

**Checks:**
- Database connection pool settings
- Embedding generation cache hit rate
- Concurrent request handling

## Getting Help

- Check the [GitHub Issues](https://github.com/victorH22BR/flowforge/issues) page
- Review the logs at `GET /api/metrics` (authenticated endpoint)
- Enable debug logging by setting `LOG_LEVEL=DEBUG` in `.env`