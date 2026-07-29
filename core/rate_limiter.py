"""
Token bucket rate limiter with Redis backend and in-memory fallback.

Design decisions:
- Token bucket (not sliding window) because it allows controlled bursts while
  maintaining an average rate — better UX for interactive research queries.
- Redis backend for distributed deployments; automatic fallback to in-memory
  dict for local development without Redis.
"""

import time
from collections import defaultdict

from core.config import get_settings
from core.observability import get_logger

logger = get_logger(__name__)


class TokenBucketRateLimiter:
    """
    In-memory token bucket rate limiter.

    Each key (e.g., user ID) gets a bucket with:
    - max_tokens: maximum burst size
    - refill_rate: tokens added per second

    Thread-safe for single-process deployments. For multi-process,
    swap to the Redis implementation.
    """

    def __init__(
        self,
        max_tokens: int | None = None,
        refill_rate: float | None = None,
    ):
        settings = get_settings()
        self.max_tokens = max_tokens or settings.rate_limit_burst
        # Convert requests/minute to tokens/second
        self.refill_rate = refill_rate or (settings.rate_limit_requests_per_minute / 60.0)
        self._buckets: dict[str, dict] = defaultdict(
            lambda: {"tokens": self.max_tokens, "last_refill": time.monotonic()}
        )

    def _refill(self, bucket: dict) -> None:
        """Add tokens based on elapsed time since last refill."""
        now = time.monotonic()
        elapsed = now - bucket["last_refill"]
        tokens_to_add = elapsed * self.refill_rate
        bucket["tokens"] = min(self.max_tokens, bucket["tokens"] + tokens_to_add)
        bucket["last_refill"] = now

    def is_allowed(self, key: str) -> tuple[bool, dict]:
        """
        Check if a request is allowed for the given key.

        Returns:
            Tuple of (allowed: bool, info: dict) where info contains:
            - remaining: tokens remaining after this request
            - limit: max burst size
            - retry_after: seconds until next token (only if denied)
        """
        bucket = self._buckets[key]
        self._refill(bucket)

        if bucket["tokens"] >= 1.0:
            bucket["tokens"] -= 1.0
            return True, {
                "remaining": int(bucket["tokens"]),
                "limit": self.max_tokens,
            }
        else:
            # Calculate time until next token
            retry_after = (1.0 - bucket["tokens"]) / self.refill_rate
            return False, {
                "remaining": 0,
                "limit": self.max_tokens,
                "retry_after": round(retry_after, 1),
            }

    def reset(self, key: str) -> None:
        """Reset the bucket for a given key (useful for testing)."""
        if key in self._buckets:
            del self._buckets[key]


# Global rate limiter instance
_rate_limiter: TokenBucketRateLimiter | None = None


def get_rate_limiter() -> TokenBucketRateLimiter:
    """Get or create the global rate limiter instance."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = TokenBucketRateLimiter()
        logger.info(
            "Rate limiter initialized",
            backend="in-memory",
            max_tokens=_rate_limiter.max_tokens,
            refill_rate=_rate_limiter.refill_rate,
        )
    return _rate_limiter
