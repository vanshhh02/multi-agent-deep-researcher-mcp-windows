"""
Research routes: submit queries, poll status, stream progress, list history.

Design decisions:
- Async job submission: POST returns immediately with job_id (202 Accepted).
  Client polls GET or connects to SSE stream for results.
- SSE streaming: Real-time progress updates without WebSocket complexity.
  Works through HTTP/1.1, load balancers, and CDNs.
- Pagination: Cursor-based would be ideal for large datasets, but offset-based
  is sufficient here and simpler to implement.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agents import run_research
from api.dependencies import check_rate_limit, get_current_user
from api.models.schemas import (
    JobSubmittedResponse,
    ResearchJobListResponse,
    ResearchJobResponse,
    ResearchRequest,
)
from core.database import ResearchJob, User, get_db_session
from core.job_manager import get_job_manager
from core.observability import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/research", tags=["research"])


@router.post(
    "",
    response_model=JobSubmittedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(check_rate_limit)],
)
async def submit_research(
    request: ResearchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> JobSubmittedResponse:
    """
    Submit a research query for async processing.

    Returns immediately with a job ID. Use GET /research/{job_id}
    to poll for results, or GET /research/{job_id}/stream for SSE.
    """
    # Create job record
    job = ResearchJob(
        user_id=user.id,
        query=request.query,
    )
    db.add(job)
    await db.flush()
    await db.refresh(job)

    # Submit to background job manager
    job_manager = get_job_manager()
    await job_manager.submit_job(
        job_id=job.id,
        query=request.query,
        research_fn=run_research,
    )

    logger.info("Research job submitted", job_id=job.id, user_id=user.id, query=request.query[:100])

    return JobSubmittedResponse(job_id=job.id)


@router.get(
    "/{job_id}",
    response_model=ResearchJobResponse,
)
async def get_research_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ResearchJobResponse:
    """
    Get the status and results of a research job.

    Returns 404 if the job doesn't exist or belongs to another user.
    """
    result = await db.execute(
        select(ResearchJob).where(
            ResearchJob.id == job_id,
            ResearchJob.user_id == user.id,
        )
    )
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    return ResearchJobResponse.model_validate(job)


@router.get(
    "/{job_id}/stream",
)
async def stream_research_progress(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    """
    Stream real-time progress updates for a research job via SSE.

    The client should connect with EventSource:
        const es = new EventSource('/api/v1/research/{job_id}/stream');
        es.onmessage = (event) => console.log(JSON.parse(event.data));
    """
    # Verify job belongs to user
    result = await db.execute(
        select(ResearchJob).where(
            ResearchJob.id == job_id,
            ResearchJob.user_id == user.id,
        )
    )
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    job_manager = get_job_manager()
    queue = job_manager.get_progress_queue(job_id)

    async def event_generator():
        if queue is None:
            # Job already completed, send final status
            yield f'data: {{"status": "{job.status.value}", "message": "Job already finished"}}\n\n'
            return

        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=300)
                if event is None:
                    # End of stream
                    break
                import json

                yield f"event: {event['event']}\ndata: {json.dumps(event['data'])}\n\n"
            except TimeoutError:
                # Send keepalive
                yield ": keepalive\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )


@router.get(
    "",
    response_model=ResearchJobListResponse,
)
async def list_research_jobs(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ResearchJobListResponse:
    """
    List the current user's research jobs, newest first.
    """
    # Count total
    count_result = await db.execute(select(func.count()).select_from(ResearchJob).where(ResearchJob.user_id == user.id))
    total = count_result.scalar_one()

    # Fetch page
    offset = (page - 1) * page_size
    result = await db.execute(
        select(ResearchJob)
        .where(ResearchJob.user_id == user.id)
        .order_by(ResearchJob.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    jobs = result.scalars().all()

    return ResearchJobListResponse(
        jobs=[ResearchJobResponse.model_validate(j) for j in jobs],
        total=total,
        page=page,
        page_size=page_size,
    )
