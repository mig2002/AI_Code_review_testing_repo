import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.db.models import User, Repository, GitHubInstallation, Review, ReviewIssue, ReviewJob
from app.schemas.review import ReviewOut, ReviewDetailOut, ReviewIssueOut, ReviewJobOut
from app.services.auth_service import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Reviews"])


async def get_user_repository_ids(user_id: int, db: AsyncSession) -> List[int]:
    """Helper to fetch all repository IDs accessible by a user."""
    inst_res = await db.execute(
        select(GitHubInstallation.id).where(GitHubInstallation.user_id == user_id)
    )
    inst_ids = [r[0] for r in inst_res.all()]
    if not inst_ids:
        return []

    repo_res = await db.execute(
        select(Repository.id).where(Repository.installation_id.in_(inst_ids))
    )
    return [r[0] for r in repo_res.all()]


@router.get("/reviews", response_model=List[ReviewOut])
async def list_reviews(
    repository_id: Optional[int] = Query(None, description="Filter by repository ID"),
    pr_number: Optional[int] = Query(None, description="Filter by PR number"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List review history for all repositories accessible to the current user."""
    allowed_repo_ids = await get_user_repository_ids(current_user.id, db)
    if not allowed_repo_ids:
        return []

    query = (
        select(Review)
        .options(selectinload(Review.repository))
        .where(Review.repository_id.in_(allowed_repo_ids))
    )

    if repository_id:
        if repository_id not in allowed_repo_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view reviews for this repository.",
            )
        query = query.where(Review.repository_id == repository_id)

    if pr_number:
        query = query.where(Review.pr_number == pr_number)

    query = query.order_by(Review.created_at.desc()).limit(limit).offset(offset)
    result = await db.execute(query)
    reviews = result.scalars().all()

    response = []
    for r in reviews:
        response.append(
            ReviewOut(
                id=r.id,
                review_job_id=r.review_job_id,
                repository_id=r.repository_id,
                repository_full_name=r.repository.full_name if r.repository else None,
                pr_number=r.pr_number,
                commit_sha=r.commit_sha,
                risk_score=r.risk_score,
                verdict=r.verdict,
                summary=r.summary,
                github_review_id=r.github_review_id,
                created_at=r.created_at,
                issues_count=r.issues_count,
            )
        )
    return response



@router.get("/reviews/{review_id}", response_model=ReviewDetailOut)
async def get_review_detail(
    review_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get full details of a specific review including all detected issues."""
    allowed_repo_ids = await get_user_repository_ids(current_user.id, db)

    result = await db.execute(
        select(Review)
        .options(selectinload(Review.repository), selectinload(Review.issues))
        .where(Review.id == review_id)
    )
    review = result.scalar_one_or_none()

    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found.")

    if review.repository_id not in allowed_repo_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this review.",
        )

    issues_out = [
        ReviewIssueOut(
            id=i.id,
            review_id=i.review_id,
            level=i.level,
            severity=i.severity,
            confidence=i.confidence,
            file_path=i.file_path,
            line_number=i.line_number,
            title=i.title,
            description=i.description,
            suggestion=i.suggestion,
            created_at=i.created_at,
        )
        for i in review.issues
    ]

    return ReviewDetailOut(
        id=review.id,
        review_job_id=review.review_job_id,
        repository_id=review.repository_id,
        repository_full_name=review.repository.full_name if review.repository else None,
        pr_number=review.pr_number,
        commit_sha=review.commit_sha,
        risk_score=review.risk_score,
        verdict=review.verdict,
        summary=review.summary,
        github_review_id=review.github_review_id,
        created_at=review.created_at,
        issues_count=len(review.issues),
        issues=issues_out,
    )


@router.get("/reviews/{review_id}/issues", response_model=List[ReviewIssueOut])
async def get_review_issues(
    review_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get list of findings and code suggestions for a review."""
    detail = await get_review_detail(review_id, current_user, db)
    return detail.issues


@router.get("/jobs/{job_id}", response_model=ReviewJobOut)
async def get_job_status(
    job_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve real-time status of a background review job (QUEUED, RUNNING, COMPLETED, FAILED)."""
    allowed_repo_ids = await get_user_repository_ids(current_user.id, db)

    result = await db.execute(
        select(ReviewJob)
        .options(selectinload(ReviewJob.repository))
        .where(ReviewJob.id == job_id)
    )
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review job not found.")

    if job.repository_id not in allowed_repo_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this review job.",
        )

    return ReviewJobOut(
        id=job.id,
        repository_id=job.repository_id,
        repository_full_name=job.repository.full_name if job.repository else None,
        pr_number=job.pr_number,
        commit_sha=job.commit_sha,
        status=job.status,
        error_message=job.error_message,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


@router.post("/reviews/prune")
async def prune_reviews_endpoint(
    retention_days: int = Query(14, ge=1, le=365, description="Days of review history to keep"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Prunes review jobs and reports older than retention_days to maintain minimal database footprint."""
    from app.workers.review_worker import prune_old_reviews
    deleted_count = await prune_old_reviews(db, retention_days=retention_days)
    return {
        "status": "success",
        "pruned_records": deleted_count,
        "retention_days": retention_days,
    }

