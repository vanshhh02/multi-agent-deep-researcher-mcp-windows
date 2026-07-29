"""
API endpoint tests.

Tests the full request lifecycle: auth flow, research submission,
job polling, rate limiting, and error handling.
"""

import pytest
from httpx import AsyncClient

# ============================================================
# Health Check
# ============================================================


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_returns_200(self, client: AsyncClient):
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "version" in data
        assert "environment" in data


# ============================================================
# Auth: Registration
# ============================================================


class TestRegistration:
    @pytest.mark.asyncio
    async def test_register_success(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "new@example.com",
                "password": "securepassword123",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "new@example.com"
        assert "id" in data
        assert "hashed_password" not in data  # Must not leak

    @pytest.mark.asyncio
    async def test_register_duplicate_email(self, client: AsyncClient, registered_user):
        response = await client.post("/api/v1/auth/register", json=registered_user)
        assert response.status_code == 409

    @pytest.mark.asyncio
    async def test_register_invalid_email(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "not-an-email",
                "password": "securepassword123",
            },
        )
        assert response.status_code == 422  # Validation error

    @pytest.mark.asyncio
    async def test_register_short_password(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "user@example.com",
                "password": "short",
            },
        )
        assert response.status_code == 422


# ============================================================
# Auth: Login
# ============================================================


class TestLogin:
    @pytest.mark.asyncio
    async def test_login_success(self, client: AsyncClient, registered_user):
        response = await client.post("/api/v1/auth/login", json=registered_user)
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"

    @pytest.mark.asyncio
    async def test_login_wrong_password(self, client: AsyncClient, registered_user):
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": registered_user["email"],
                "password": "wrongpassword",
            },
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_login_nonexistent_user(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": "nonexistent@example.com",
                "password": "password123",
            },
        )
        assert response.status_code == 401


# ============================================================
# Auth: Token Refresh
# ============================================================


class TestTokenRefresh:
    @pytest.mark.asyncio
    async def test_refresh_success(self, client: AsyncClient, registered_user):
        # Login to get tokens
        login_resp = await client.post("/api/v1/auth/login", json=registered_user)
        tokens = login_resp.json()

        # Refresh
        response = await client.post(
            "/api/v1/auth/refresh",
            json={
                "refresh_token": tokens["refresh_token"],
            },
        )
        assert response.status_code == 200
        new_tokens = response.json()
        assert "access_token" in new_tokens
        assert new_tokens["access_token"] != tokens["access_token"]

    @pytest.mark.asyncio
    async def test_refresh_invalid_token(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/auth/refresh",
            json={
                "refresh_token": "invalid.token.here",
            },
        )
        assert response.status_code == 401


# ============================================================
# Research Endpoints
# ============================================================


class TestResearchSubmission:
    @pytest.mark.asyncio
    async def test_submit_requires_auth(self, client: AsyncClient):
        response = await client.post(
            "/api/v1/research",
            json={
                "query": "What is AI?",
            },
        )
        assert response.status_code in (401, 403)

    @pytest.mark.asyncio
    async def test_submit_success(self, client: AsyncClient, auth_headers, mock_research):
        response = await client.post(
            "/api/v1/research",
            json={"query": "What is quantum computing?"},
            headers=auth_headers,
        )
        assert response.status_code == 202
        data = response.json()
        assert "job_id" in data
        assert data["status"] == "pending"

    @pytest.mark.asyncio
    async def test_submit_empty_query(self, client: AsyncClient, auth_headers):
        response = await client.post(
            "/api/v1/research",
            json={"query": "ab"},  # Too short (min_length=3)
            headers=auth_headers,
        )
        assert response.status_code == 422


class TestResearchRetrieval:
    @pytest.mark.asyncio
    async def test_get_nonexistent_job(self, client: AsyncClient, auth_headers):
        response = await client.get(
            "/api/v1/research/nonexistent-id",
            headers=auth_headers,
        )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_list_jobs_empty(self, client: AsyncClient, auth_headers):
        response = await client.get(
            "/api/v1/research",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["jobs"] == []

    @pytest.mark.asyncio
    async def test_list_jobs_pagination(self, client: AsyncClient, auth_headers):
        response = await client.get(
            "/api/v1/research?page=1&page_size=5",
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 1
        assert data["page_size"] == 5
