"""
Background job manager for async research execution.

Design decisions:
- Uses asyncio tasks (not Celery) because research queries are I/O-bound
  (LLM API calls, web searches), not CPU-bound. This avoids the operational
  complexity of a message broker for a single-node deployment.
- For horizontal scaling, swap to Celery/RQ with Redis as broker.
- Publishes progress events via asyncio.Queue for SSE streaming.
"""

import asyncio
import traceback
from datetime import UTC, datetime

from core.database import JobStatus, ResearchJob, async_session_factory
from core.observability import JOBS_COMPLETED, JOBS_IN_PROGRESS, get_logger, track_time

logger = get_logger(__name__)


class JobManager:
    """
    Manages background research job execution.

    Each job runs as an asyncio Task. Progress events are published
    to per-job queues that SSE endpoints can consume.
    """

    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}
        self._progress_queues: dict[str, asyncio.Queue] = {}

    async def submit_job(
        self,
        job_id: str,
        query: str,
        research_fn,
    ) -> None:
        """
        Submit a research job for background execution.

        Args:
            job_id: Unique job identifier (already persisted in DB).
            query: The research query string.
            research_fn: Callable that takes (query) and returns result string.
        """
        queue: asyncio.Queue = asyncio.Queue()
        self._progress_queues[job_id] = queue

        task = asyncio.create_task(
            self._execute_job(job_id, query, research_fn, queue),
            name=f"research-{job_id}",
        )
        self._tasks[job_id] = task

        logger.info("Job submitted", job_id=job_id, query=query[:100])

    async def _execute_job(
        self,
        job_id: str,
        query: str,
        research_fn,
        progress_queue: asyncio.Queue,
    ) -> None:
        """Execute a research job and update the database with results."""

        async with async_session_factory() as session:
            # Mark as running
            job = await session.get(ResearchJob, job_id)
            if not job:
                logger.error("Job not found in database", job_id=job_id)
                return

            job.status = JobStatus.RUNNING
            job.started_at = datetime.now(UTC)
            await session.commit()
            JOBS_IN_PROGRESS.inc()

            await progress_queue.put(
                {
                    "event": "status",
                    "data": {"status": "running", "message": "Research started"},
                }
            )

            try:
                # Run the research (CPU/IO bound, run in executor)
                with track_time("total_research") as timing:
                    loop = asyncio.get_event_loop()
                    result = await loop.run_in_executor(None, research_fn, query)

                # Update job with results
                job.status = JobStatus.COMPLETED
                job.result = result
                job.completed_at = datetime.now(UTC)
                job.step_timings = {"total_seconds": timing.get("duration_seconds", 0)}
                await session.commit()

                JOBS_COMPLETED.labels(status="completed").inc()

                await progress_queue.put(
                    {
                        "event": "completed",
                        "data": {
                            "status": "completed",
                            "message": "Research completed successfully",
                        },
                    }
                )

                logger.info(
                    "Job completed",
                    job_id=job_id,
                    duration_seconds=timing.get("duration_seconds", 0),
                )

            except Exception as e:
                # Update job with error
                job.status = JobStatus.FAILED
                job.error = str(e)
                job.completed_at = datetime.now(UTC)
                await session.commit()

                JOBS_COMPLETED.labels(status="failed").inc()

                await progress_queue.put(
                    {
                        "event": "error",
                        "data": {"status": "failed", "message": str(e)},
                    }
                )

                logger.error(
                    "Job failed",
                    job_id=job_id,
                    error=str(e),
                    traceback=traceback.format_exc(),
                )
            finally:
                # Signal end of stream
                await progress_queue.put(None)

    def get_progress_queue(self, job_id: str) -> asyncio.Queue | None:
        """Get the progress queue for SSE streaming."""
        return self._progress_queues.get(job_id)

    def cleanup_job(self, job_id: str) -> None:
        """Remove completed job from in-memory tracking."""
        self._tasks.pop(job_id, None)
        self._progress_queues.pop(job_id, None)


# Global job manager instance
_job_manager: JobManager | None = None


def get_job_manager() -> JobManager:
    """Get or create the global job manager instance."""
    global _job_manager
    if _job_manager is None:
        _job_manager = JobManager()
    return _job_manager
