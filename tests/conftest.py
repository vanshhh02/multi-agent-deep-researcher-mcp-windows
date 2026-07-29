"""
Pytest fixtures shared across all test modules.

Provides:
- Async test client for FastAPI
- In-memory SQLite database
- Mock LLM and LinkUp services
- Authenticated user fixtures
"""

from collections.abc import AsyncGenerator
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.database import Base, get_db_session

# ============================================================
# Event Loop
# ============================================================


@pytest.fixture(autouse=True)
def reset_limiter():
    """Reset rate limiter buckets before each test."""
    from core.rate_limiter import get_rate_limiter

    limiter = get_rate_limiter()
    limiter._buckets.clear()


# ============================================================
# Database
# ============================================================


@pytest_asyncio.fixture
async def db_engine():
    """Create an in-memory SQLite engine for testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    """Create a test database session."""
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session


# ============================================================
# FastAPI Test Client
# ============================================================


@pytest_asyncio.fixture
async def client(db_engine) -> AsyncGenerator[AsyncClient, None]:
    """
    Create an async test client with a test database.

    Overrides the database dependency to use the in-memory test DB.
    """
    from main import app

    # Override DB dependency
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


# ============================================================
# Auth Helpers
# ============================================================


@pytest_asyncio.fixture
async def registered_user(client: AsyncClient) -> dict:
    """Register a test user and return credentials."""
    user_data = {
        "email": "test@example.com",
        "password": "testpassword123",
    }
    response = await client.post("/api/v1/auth/register", json=user_data)
    assert response.status_code == 201
    return user_data


@pytest_asyncio.fixture
async def auth_headers(client: AsyncClient, registered_user: dict) -> dict:
    """Login and return auth headers with Bearer token."""
    response = await client.post("/api/v1/auth/login", json=registered_user)
    assert response.status_code == 200
    tokens = response.json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


# ============================================================
# Mock Services
# ============================================================


@pytest.fixture
def mock_linkup():
    """Mock the LinkUp search client."""
    with patch("agents.LinkupClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client.search.return_value = MagicMock(
            __str__=lambda self: "Mock search results: AI is transforming technology. Source: https://example.com/ai"
        )
        mock_client_class.return_value = mock_client
        yield mock_client


@pytest.fixture
def mock_research():
    """Mock the run_research function to avoid LLM calls in API tests."""
    with patch("api.routes.research.run_research") as mock:
        mock.return_value = (
            "# Research Report\n\n"
            "AI is transforming technology rapidly.\n\n"
            "## Sources\n"
            "- https://example.com/ai\n"
            "- https://example.com/tech\n"
        )
        yield mock
