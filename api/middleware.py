"""
FastAPI middleware stack.

- RequestIDMiddleware: Injects a unique X-Request-ID into every request/response
- RequestLoggingMiddleware: Logs method, path, status, and duration for every request
- Error handling: Converts unhandled exceptions into structured JSON responses
"""

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from core.observability import REQUEST_COUNT, REQUEST_LATENCY, get_logger

logger = get_logger(__name__)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """
    Inject a unique request ID into every request.

    The ID is:
    - Generated if not provided by the client
    - Stored in request.state for downstream use
    - Returned in the X-Request-ID response header
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Log every request with method, path, status code, and duration.

    Also records Prometheus metrics for request count and latency.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start_time = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception as exc:
            duration = time.perf_counter() - start_time
            logger.error(
                "Request failed with unhandled exception",
                method=request.method,
                path=request.url.path,
                duration_seconds=round(duration, 4),
                error=str(exc),
                request_id=getattr(request.state, "request_id", "unknown"),
            )
            raise

        duration = time.perf_counter() - start_time

        # Skip logging for health checks and metrics endpoints to reduce noise
        if request.url.path not in ("/health", "/metrics"):
            logger.info(
                "Request completed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_seconds=round(duration, 4),
                request_id=getattr(request.state, "request_id", "unknown"),
            )

        # Record Prometheus metrics
        REQUEST_COUNT.labels(
            status=str(response.status_code),
            endpoint=request.url.path,
        ).inc()
        REQUEST_LATENCY.labels(endpoint=request.url.path).observe(duration)

        return response


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Global exception handler that returns structured JSON errors.

    Prevents stack traces from leaking to clients in production.
    """
    request_id = getattr(request.state, "request_id", "unknown")

    logger.error(
        "Unhandled exception",
        error=str(exc),
        error_type=type(exc).__name__,
        request_id=request_id,
        path=request.url.path,
    )

    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "request_id": request_id,
        },
    )
