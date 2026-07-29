"""
Security module tests.

Tests JWT token creation/verification, password hashing,
and rate limiter behavior.
"""

import time
from datetime import timedelta

from core.rate_limiter import TokenBucketRateLimiter
from core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

# ============================================================
# Password Hashing
# ============================================================


class TestPasswordHashing:
    def test_hash_and_verify(self):
        password = "securepassword123"
        hashed = hash_password(password)

        assert hashed != password  # Must not store plaintext
        assert verify_password(password, hashed)

    def test_wrong_password_fails(self):
        hashed = hash_password("correctpassword")
        assert not verify_password("wrongpassword", hashed)

    def test_different_hashes_for_same_password(self):
        """Bcrypt salts should produce different hashes."""
        h1 = hash_password("samepassword")
        h2 = hash_password("samepassword")
        assert h1 != h2  # Different salts

    def test_empty_password(self):
        """Edge case: empty passwords should still work."""
        hashed = hash_password("")
        assert verify_password("", hashed)
        assert not verify_password("notempty", hashed)


# ============================================================
# JWT Tokens
# ============================================================


class TestJWTTokens:
    def test_create_and_decode_access_token(self):
        data = {"sub": "user-123", "email": "test@example.com"}
        token = create_access_token(data)

        payload = decode_token(token)
        assert payload is not None
        assert payload["sub"] == "user-123"
        assert payload["type"] == "access"

    def test_create_and_decode_refresh_token(self):
        data = {"sub": "user-123"}
        token = create_refresh_token(data)

        payload = decode_token(token)
        assert payload is not None
        assert payload["sub"] == "user-123"
        assert payload["type"] == "refresh"

    def test_expired_token_returns_none(self):
        data = {"sub": "user-123"}
        token = create_access_token(data, expires_delta=timedelta(seconds=-1))

        payload = decode_token(token)
        assert payload is None

    def test_invalid_token_returns_none(self):
        payload = decode_token("not.a.valid.token")
        assert payload is None

    def test_tampered_token_returns_none(self):
        token = create_access_token({"sub": "user-123"})
        # Tamper with the token
        tampered = token[:-5] + "XXXXX"
        payload = decode_token(tampered)
        assert payload is None

    def test_token_contains_expiry(self):
        token = create_access_token({"sub": "user-123"})
        payload = decode_token(token)
        assert "exp" in payload


# ============================================================
# Rate Limiter
# ============================================================


class TestRateLimiter:
    def test_allows_within_limit(self):
        limiter = TokenBucketRateLimiter(max_tokens=5, refill_rate=1.0)

        for _ in range(5):
            allowed, info = limiter.is_allowed("user-1")
            assert allowed

    def test_denies_over_limit(self):
        limiter = TokenBucketRateLimiter(max_tokens=2, refill_rate=0.1)

        # Use up all tokens
        limiter.is_allowed("user-1")
        limiter.is_allowed("user-1")

        # Next request should be denied
        allowed, info = limiter.is_allowed("user-1")
        assert not allowed
        assert "retry_after" in info

    def test_refills_over_time(self):
        limiter = TokenBucketRateLimiter(max_tokens=1, refill_rate=100.0)  # Fast refill

        # Use token
        limiter.is_allowed("user-1")

        # Wait for refill
        time.sleep(0.02)

        # Should be allowed again
        allowed, _ = limiter.is_allowed("user-1")
        assert allowed

    def test_separate_keys(self):
        limiter = TokenBucketRateLimiter(max_tokens=1, refill_rate=0.01)

        limiter.is_allowed("user-1")
        # User 1 is at limit, but user 2 should still be allowed
        allowed, _ = limiter.is_allowed("user-2")
        assert allowed

    def test_reset(self):
        limiter = TokenBucketRateLimiter(max_tokens=1, refill_rate=0.01)

        limiter.is_allowed("user-1")
        allowed, _ = limiter.is_allowed("user-1")
        assert not allowed

        limiter.reset("user-1")
        allowed, _ = limiter.is_allowed("user-1")
        assert allowed

    def test_info_contains_remaining(self):
        limiter = TokenBucketRateLimiter(max_tokens=3, refill_rate=0.01)

        _, info = limiter.is_allowed("user-1")
        assert "remaining" in info
        assert "limit" in info
        assert info["limit"] == 3
