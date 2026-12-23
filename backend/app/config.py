from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./flowforge.db"
    secret_key: str = "change-this-secret-before-deploying"
    access_token_minutes: int = 60 * 24
    cors_origins: str = "http://localhost:5173"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    max_message_length: int = 4000
    max_document_bytes: int = 5 * 1024 * 1024
    max_document_characters: int = Field(default=500_000, gt=0)
    max_documents_per_bot: int = Field(default=25, gt=0)
    max_document_characters_per_bot: int = Field(default=2_000_000, gt=0)
    max_documents_per_user: int = Field(default=100, gt=0)
    max_document_characters_per_user: int = Field(default=10_000_000, gt=0)
    max_document_chunks_per_upload: int = Field(default=256, gt=0)
    document_upload_rate_limit_per_hour: int = Field(default=10, gt=0)
    document_upload_concurrency: int = Field(default=2, gt=0, le=16)
    document_index_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    document_index_lease_seconds: int = Field(default=600, gt=0)
    document_index_max_attempts: int = Field(default=4, gt=0, le=20)
    document_index_concurrency: int = Field(default=1, gt=0, le=16)
    auth_rate_limit_per_minute: int = Field(default=10, gt=0)
    public_chat_rate_limit_per_minute: int = Field(default=20, gt=0)
    public_chat_daily_limit_per_bot: int = Field(default=500, gt=0)
    widget_capability_per_minute: int = Field(default=60, gt=0)
    ai_max_output_tokens: int = Field(default=600, gt=0, le=4000)
    ai_provider_concurrency: int = Field(default=8, gt=0, le=128)
    ai_embedding_timeout: int = Field(default=30, gt=0, le=300)
    retention_days: int = Field(default=365, gt=0)
    retention_cleanup_interval_seconds: int = Field(default=3600, gt=0)
    app_public_url: str = "http://localhost:8000"
    api_base_url: str = "http://localhost:8000"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "no-reply@flowforge.local"

    def validate_deployment(self) -> None:
        """Validate configuration for production use.

        Raises RuntimeError if critical secrets are missing or insecure.
        Should be called during application startup in production mode.

        Checks enforced:
        - secret_key must be set and not be the default placeholder
        - cors_origins must be explicitly configured (no wildcard when credentials enabled)
        - In production, database_url should point to PostgreSQL (not SQLite)
        """
        if self.app_env.lower() != "production":
            # In non-production modes, still warn about default secrets
            if self.secret_key == "change-this-secret-before-deploying":
                import warnings

                warnings.warn(
                    "Using default SECRET_KEY in non-production mode. "
                    "Set SECRET_KEY environment variable for consistency.",
                    stacklevel=2,
                )
            return

        # Production validation: secret_key must be strong and unique
        insecure_values = {
            "change-this-secret-before-deploying",
            "troque-por-uma-chave-secreta-longa-e-unica",
        }
        if len(self.secret_key) < 32 or self.secret_key in insecure_values:
            raise RuntimeError(
                "Configure uma SECRET_KEY forte e única antes de rodar em produção. "
                "Gere com: python -c \"import secrets; print(secrets.token_hex(32))\""
            )

        # Production validation: CORS origins must be explicitly configured
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        if not origins:
            raise RuntimeError("Configure CORS_ORIGINS explícitas em produção.")
        if any("*" in origin for origin in origins):
            raise RuntimeError(
                "CORS_ORIGINS não pode conter wildcard '*' quando credenciais (cookies/auth) estão habilitadas. "
                "Configure origens explícitas em CORS_ORIGINS."
            )

        # Production validation: database_url should not be SQLite
        if self.database_url.startswith("sqlite:///"):
            import warnings

            warnings.warn(
                "Using SQLite in production is not recommended. "
                "Configure DATABASE_URL to use PostgreSQL for production deployments.",
                stacklevel=2,
            )


settings = Settings()
