"""
Pydantic request/response schemas for the API.

Separated from ORM models for clean API boundaries. FastAPI uses these
for automatic request validation, response serialization, and OpenAPI docs.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, EmailStr, Field

# ============================================================
# Auth Schemas
# ============================================================


class UserCreate(BaseModel):
    """Registration request."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128, description="Minimum 8 characters")


class UserResponse(BaseModel):
    """Public user profile."""

    id: str
    email: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    """JWT token pair returned on login."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenRefreshRequest(BaseModel):
    """Refresh token request."""

    refresh_token: str


# ============================================================
# Research Schemas
# ============================================================


class JobStatusEnum(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ResearchRequest(BaseModel):
    """Submit a research query."""

    query: str = Field(
        min_length=3,
        max_length=2000,
        description="The research question to investigate",
        examples=["What are the latest advances in CRISPR gene editing?"],
    )
    depth: str = Field(
        default="standard",
        description="Search depth: 'standard' or 'deep'",
    )


class ResearchJobResponse(BaseModel):
    """Response for a single research job."""

    id: str
    query: str
    status: JobStatusEnum
    result: str | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    evaluation: "EvaluationResponse | None" = None

    model_config = {"from_attributes": True}


class ResearchJobListResponse(BaseModel):
    """Paginated list of research jobs."""

    jobs: list[ResearchJobResponse]
    total: int
    page: int
    page_size: int


class JobSubmittedResponse(BaseModel):
    """Response when a job is successfully submitted."""

    job_id: str
    status: str = "pending"
    message: str = "Research job submitted. Poll GET /api/v1/research/{job_id} for results."


# ============================================================
# Evaluation Schemas
# ============================================================


class EvaluationResponse(BaseModel):
    """Evaluation metrics for a completed research job."""

    citation_quality_score: float | None = None
    research_accuracy_score: float | None = None
    total_latency_seconds: float | None = None
    search_latency_seconds: float | None = None
    analysis_latency_seconds: float | None = None
    writing_latency_seconds: float | None = None
    cost_per_report_usd: float | None = None
    evaluated_at: datetime | None = None

    model_config = {"from_attributes": True}


# ============================================================
# Common Schemas
# ============================================================


class HealthResponse(BaseModel):
    """Health check response."""

    status: str = "healthy"
    version: str
    environment: str


class ErrorResponse(BaseModel):
    """Standard error response."""

    detail: str
    request_id: str | None = None
