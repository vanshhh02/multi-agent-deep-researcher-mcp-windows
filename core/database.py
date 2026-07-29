"""
Database layer: SQLAlchemy async engine, session factory, and ORM models.

Uses aiosqlite for async SQLite in development. The same models work with
PostgreSQL in production by changing DATABASE_URL.
"""

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, relationship

from core.config import get_settings

# --- Engine & Session Factory ---


def _create_engine():
    settings = get_settings()
    connect_args = {}
    if settings.database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_async_engine(
        settings.database_url,
        echo=settings.debug,
        connect_args=connect_args,
    )


engine = _create_engine()
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db_session() -> AsyncSession:
    """Yield an async database session. Use as a FastAPI dependency."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Create all tables. Called on application startup."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


# --- Base Model ---


class Base(DeclarativeBase):
    pass


# --- Enums ---


class JobStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# --- ORM Models ---


class User(Base):
    """Application user with hashed password."""

    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    is_active = Column(Integer, default=1)

    # Relationships
    research_jobs = relationship("ResearchJob", back_populates="user", lazy="selectin")


class ResearchJob(Base):
    """
    A single research query execution.

    Tracks the full lifecycle from submission to completion,
    including timing, cost, and evaluation metrics.
    """

    __tablename__ = "research_jobs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    query = Column(Text, nullable=False)
    status = Column(Enum(JobStatus), default=JobStatus.PENDING, nullable=False)

    # Results
    result = Column(Text, nullable=True)
    error = Column(Text, nullable=True)

    # Timing
    created_at = Column(DateTime, default=lambda: datetime.now(UTC))
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    # Cost tracking
    total_tokens = Column(Integer, default=0)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)

    # Per-agent step timings (stored as JSON)
    step_timings = Column(JSON, nullable=True)

    # Relationships
    user = relationship("User", back_populates="research_jobs")
    evaluation = relationship("EvaluationResult", back_populates="job", uselist=False, lazy="selectin")


class EvaluationResult(Base):
    """
    Evaluation metrics for a completed research job.

    Stores citation quality, accuracy, and other metrics computed
    by the evaluation pipeline.
    """

    __tablename__ = "evaluation_results"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    job_id = Column(String, ForeignKey("research_jobs.id"), unique=True, nullable=False)

    # Metrics (0.0 - 1.0)
    citation_quality_score = Column(Float, nullable=True)
    research_accuracy_score = Column(Float, nullable=True)

    # Latency metrics (seconds)
    total_latency_seconds = Column(Float, nullable=True)
    search_latency_seconds = Column(Float, nullable=True)
    analysis_latency_seconds = Column(Float, nullable=True)
    writing_latency_seconds = Column(Float, nullable=True)

    # Cost
    cost_per_report_usd = Column(Float, nullable=True)

    # Raw evaluation details (JSON)
    citation_details = Column(JSON, nullable=True)
    accuracy_details = Column(JSON, nullable=True)

    evaluated_at = Column(DateTime, default=lambda: datetime.now(UTC))

    # Relationships
    job = relationship("ResearchJob", back_populates="evaluation")
