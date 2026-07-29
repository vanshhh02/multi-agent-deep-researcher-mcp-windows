"""
Application configuration using Pydantic BaseSettings.

All configuration is loaded from environment variables with sensible defaults
for local development. In production, set these via Docker env or .env file.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Central configuration for the application."""

    # --- Application ---
    app_name: str = "Agentic Deep Researcher"
    app_version: str = "1.0.0"
    debug: bool = False
    environment: str = Field(default="development", description="development | staging | production")

    # --- API Server ---
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 1
    cors_origins: list[str] = ["http://localhost:8501", "http://localhost:3000"]

    # --- Database ---
    database_url: str = "sqlite+aiosqlite:///./research.db"

    # --- Authentication ---
    jwt_secret_key: str = "CHANGE-ME-in-production-use-openssl-rand-hex-32"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7

    # --- External APIs ---
    linkup_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "ollama/deepseek-r1:7b"

    # --- Evaluation ---
    eval_judge_model: str = "ollama/deepseek-r1:7b"
    eval_judge_base_url: str = "http://localhost:11434"

    # --- Rate Limiting ---
    rate_limit_requests_per_minute: int = 20
    rate_limit_burst: int = 5
    redis_url: str | None = None  # None = use in-memory fallback

    # --- Observability ---
    log_level: str = "INFO"
    log_format: str = "json"  # "json" for production, "console" for dev
    enable_tracing: bool = False
    otel_exporter_endpoint: str = "http://localhost:4317"
    prometheus_enabled: bool = True

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance. Call .cache_clear() to reload."""
    return Settings()
