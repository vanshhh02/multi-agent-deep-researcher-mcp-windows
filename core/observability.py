"""
Observability: structured logging, Prometheus metrics, and OpenTelemetry tracing.

Provides a unified setup that adapts to the environment:
- Development: colored console logs, metrics disabled
- Production: JSON structured logs, Prometheus metrics, optional OTel tracing
"""

import logging
import time
from contextlib import contextmanager
from functools import wraps
from typing import Any

import structlog
from prometheus_client import Counter, Histogram, Info

from core.config import get_settings

# ============================================================
# Structured Logging
# ============================================================


def setup_logging():
    """
    Configure structured logging with structlog.

    In production (log_format="json"): outputs JSON lines for log aggregation.
    In development (log_format="console"): outputs colored, human-readable logs.
    """
    settings = get_settings()

    # Configure standard library logging
    logging.basicConfig(
        format="%(message)s",
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
    )

    # Shared processors for all environments
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if settings.log_format == "json":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Also configure the formatter for standard library handlers
    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        handler.setFormatter(formatter)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a structured logger instance bound to the given name."""
    return structlog.get_logger(name)


# ============================================================
# Prometheus Metrics
# ============================================================

# Application info
APP_INFO = Info("app", "Application metadata")

# Request metrics
REQUEST_COUNT = Counter(
    "research_requests_total",
    "Total number of research requests",
    ["status", "endpoint"],
)

REQUEST_LATENCY = Histogram(
    "research_request_latency_seconds",
    "Request latency in seconds",
    ["endpoint"],
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0],
)

# Agent step metrics
AGENT_STEP_DURATION = Histogram(
    "agent_step_duration_seconds",
    "Duration of individual agent steps",
    ["agent_name", "step_type"],
    buckets=[1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0],
)

# LLM token metrics
LLM_TOKENS_USED = Counter(
    "llm_tokens_used_total",
    "Total LLM tokens consumed",
    ["model", "token_type"],  # token_type: prompt | completion
)

# Evaluation metrics
EVALUATION_SCORE = Histogram(
    "evaluation_score",
    "Distribution of evaluation scores",
    ["metric_name"],
    buckets=[0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
)

# Job metrics
JOBS_IN_PROGRESS = Counter(
    "research_jobs_in_progress_total",
    "Total jobs that entered running state",
)

JOBS_COMPLETED = Counter(
    "research_jobs_completed_total",
    "Total jobs completed",
    ["status"],  # completed | failed
)


def init_metrics():
    """Initialize application info metrics."""
    settings = get_settings()
    APP_INFO.info(
        {
            "version": settings.app_version,
            "environment": settings.environment,
        }
    )


# ============================================================
# Timing Utilities
# ============================================================


@contextmanager
def track_time(metric_name: str, labels: dict[str, str] | None = None):
    """
    Context manager to track execution time.

    Yields a dict that will contain 'duration_seconds' after the block completes.

    Usage:
        with track_time("search", {"agent_name": "web_searcher"}) as timing:
            do_search()
        print(f"Took {timing['duration_seconds']:.2f}s")
    """
    timing: dict[str, Any] = {}
    start = time.perf_counter()
    try:
        yield timing
    finally:
        duration = time.perf_counter() - start
        timing["duration_seconds"] = duration

        # Record to Prometheus if labels provided
        if labels and "agent_name" in labels:
            AGENT_STEP_DURATION.labels(
                agent_name=labels.get("agent_name", "unknown"),
                step_type=labels.get("step_type", metric_name),
            ).observe(duration)


def timed(metric_name: str):
    """
    Decorator to track function execution time.

    Usage:
        @timed("search_execution")
        def run_search(query):
            ...
    """

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            with track_time(metric_name) as timing:
                result = func(*args, **kwargs)
            logger = get_logger(func.__module__)
            logger.info(
                f"{func.__name__} completed",
                metric=metric_name,
                duration_seconds=timing["duration_seconds"],
            )
            return result

        return wrapper

    return decorator
