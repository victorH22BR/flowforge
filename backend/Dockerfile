FROM python:3.12-slim
WORKDIR /app
COPY app ./app
COPY pyproject.toml .
COPY alembic.ini .
COPY alembic ./alembic
RUN pip install --no-cache-dir . \
    && addgroup --system flowforge \
    && adduser --system --ingroup flowforge --no-create-home flowforge \
    && mkdir -p /data \
    && chown flowforge:flowforge /data
USER flowforge
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
