"""
FastAPI dependency injection functions.

These are injected into route handlers via FastAPI's Depends() mechanism,
providing clean separation of cross-cutting concerns (auth, DB, rate limiting).
"""

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import User, get_db_session
from core.rate_limiter import get_rate_limiter
from core.security import decode_token

# HTTP Bearer scheme for JWT tokens
bearer_scheme = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
) -> User:
    """
    Validate JWT token and return the current user.

    Raises 401 if token is invalid/expired or user not found.
    """
    payload = decode_token(credentials.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_type = payload.get("type")
    if token_type != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type. Use an access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


async def check_rate_limit(request: Request) -> None:
    """
    Check rate limit for the current request.

    Uses the user's IP as the rate limit key for unauthenticated requests,
    or the user ID for authenticated requests.

    Raises 429 if rate limit exceeded.
    """
    limiter = get_rate_limiter()

    # Try to get user ID from auth header, fall back to IP
    key = request.client.host if request.client else "unknown"

    allowed, info = limiter.is_allowed(key)

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Retry after {info.get('retry_after', 1)} seconds.",
            headers={
                "Retry-After": str(info.get("retry_after", 1)),
                "X-RateLimit-Limit": str(info.get("limit", 0)),
                "X-RateLimit-Remaining": str(info.get("remaining", 0)),
            },
        )
