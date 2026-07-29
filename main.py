"""
FastAPI application entry point.

Wires together all routes, middleware, and startup/shutdown hooks.
Run with: uvicorn main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import make_asgi_app as make_prometheus_app

from api.middleware import (
    RequestIDMiddleware,
    RequestLoggingMiddleware,
    global_exception_handler,
)
from api.models.schemas import HealthResponse
from api.routes import auth, research
from core.config import get_settings
from core.database import init_db
from core.observability import get_logger, init_metrics, setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown hooks."""
    # Startup
    setup_logging()
    init_metrics()
    logger = get_logger(__name__)
    logger.info("Application starting", environment=get_settings().environment)

    await init_db()
    logger.info("Database initialized")

    yield

    # Shutdown
    logger.info("Application shutting down")


def create_app() -> FastAPI:
    """Application factory — creates and configures the FastAPI app."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Production-grade multi-agent deep research system powered by "
            "CrewAI, LinkUp, and DeepSeek R1. Features async job execution, "
            "JWT auth, evaluation metrics, and full observability."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # --- Middleware (order matters: outermost first) ---
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(RequestIDMiddleware)

    # --- Exception handlers ---
    app.add_exception_handler(Exception, global_exception_handler)

    # --- Routes ---
    app.include_router(auth.router)
    app.include_router(research.router)

    # --- Health check ---
    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health_check() -> HealthResponse:
        return HealthResponse(
            version=settings.app_version,
            environment=settings.environment,
        )

    # --- Prometheus metrics endpoint ---
    if settings.prometheus_enabled:
        metrics_app = make_prometheus_app()
        app.mount("/metrics", metrics_app)

    return app


# Create the app instance for uvicorn
app = create_app()
