import logging
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload

from app.config import settings
import app.db.session as db_session
from app.db.models import ReviewJob, Repository, GitHubInstallation, Review, ReviewIssue
from app.services.diff_parser import DiffParser
from app.services.review_engine import ReviewEngine
from app.services.github_service import GitHubService
from app.services.github_app import github_app

logger = logging.getLogger("review_worker")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def prune_old_reviews(db, retention_days: int = 14) -> int:
    """Deletes completed/failed review jobs and reviews older than retention_days to enforce minimal DB footprint."""
    if retention_days <= 0:
        return 0
    try:
        from datetime import timedelta
        cutoff = (utc_now().replace(tzinfo=None)) - timedelta(days=retention_days)
        
        # Delete old completed or failed jobs (cascades to linked reviews)
        del_jobs = await db.execute(
            delete(ReviewJob).where(
                ReviewJob.created_at < cutoff,
                ReviewJob.status.in_(["COMPLETED", "FAILED"]),
            )
        )
        del_reviews = await db.execute(
            delete(Review).where(Review.created_at < cutoff)
        )
        await db.commit()
        pruned_count = (del_jobs.rowcount or 0) + (del_reviews.rowcount or 0)
        if pruned_count > 0:
            logger.info(f"Auto-pruned {pruned_count} old review records (retention={retention_days} days).")
        return pruned_count
    except Exception as e:
        logger.warning(f"Error during auto-prune cleanup: {e}")
        return 0


async def execute_review_job(job_id: int) -> None:
    """Asynchronous background worker that executes the complete AI code review for a job."""
    logger.info(f"[job_id={job_id}] Worker picked up review job")

    async with db_session.AsyncSessionLocal() as db:
        # 1. Fetch job with repository and installation
        stmt = (
            select(ReviewJob)
            .options(
                selectinload(ReviewJob.repository).selectinload(Repository.installation)
            )
            .where(ReviewJob.id == job_id)
        )
        result = await db.execute(stmt)
        job = result.scalar_one_or_none()

        if not job:
            logger.error(f"[job_id={job_id}] ReviewJob record not found in database.")
            return

        if job.status == "COMPLETED":
            logger.info(f"[job_id={job_id}] Job already completed. Skipping.")
            return

        # Mark as RUNNING
        job.status = "RUNNING"
        job.started_at = utc_now()
        job.error_message = None
        await db.commit()

        try:
            repo = job.repository
            inst = repo.installation if repo else None
            repo_full_name = repo.full_name
            pr_number = job.pr_number
            commit_sha = job.commit_sha

            logger.info(
                f"[job_id={job_id}] Starting AI review for {repo_full_name} PR #{pr_number} "
                f"at commit {commit_sha[:8]}"
            )

            # 2. Obtain GitHub Service with appropriate authentication
            gh_service: Optional[GitHubService] = None
            if inst and inst.installation_id:
                try:
                    gh_service = await github_app.get_github_service_for_installation(inst.installation_id)
                except Exception as app_err:
                    logger.warning(
                        f"[job_id={job_id}] Failed to get installation token ({app_err}), "
                        "checking fallback token."
                    )

            # Fallback to configured GITHUB_TOKEN if App credentials are not provided (e.g. CLI/dev mode)
            if not gh_service and settings.GITHUB_TOKEN:
                gh_service = GitHubService(token=settings.GITHUB_TOKEN)

            if not gh_service:
                raise RuntimeError(
                    f"No valid GitHub App installation token or GITHUB_TOKEN available for {repo_full_name}"
                )

            # 3. Fetch PR metadata and diff
            raw_diff = gh_service.get_pr_diff(repo_full_name, pr_number)
            if not raw_diff or not raw_diff.strip():
                logger.info(f"[job_id={job_id}] Empty diff for PR #{pr_number}. Marking completed.")
                job.status = "COMPLETED"
                job.completed_at = utc_now()
                await db.commit()
                return

            # Diff size safeguard
            diff_lines = raw_diff.count("\n")
            if diff_lines > settings.MAX_DIFF_LINES:
                warning_msg = (
                    f"Pull request diff exceeds maximum limit ({diff_lines} lines > {settings.MAX_DIFF_LINES}). "
                    "Skipping automated review to avoid truncation and excessive resource consumption."
                )
                logger.warning(f"[job_id={job_id}] {warning_msg}")
                job.status = "COMPLETED"
                job.error_message = warning_msg
                job.completed_at = utc_now()
                await db.commit()
                return

            # 4. Parse diff with preserved DiffParser
            files = DiffParser.parse_diff(raw_diff)
            logger.info(f"[job_id={job_id}] Parsed {len(files)} reviewable files from diff.")

            if not files:
                logger.info(f"[job_id={job_id}] No code files to review (only ignored/binary/lockfiles).")
                job.status = "COMPLETED"
                job.completed_at = utc_now()
                await db.commit()
                return

            # Limit files if massive PR
            if len(files) > settings.MAX_FILES_PER_REVIEW:
                files = files[:settings.MAX_FILES_PER_REVIEW]

            # 5. Execute 5-level AI review engine via Groq
            engine = ReviewEngine()
            report = engine.review_pull_request(
                pr_title=f"PR #{pr_number}",
                pr_description=f"Automatic review of commit {commit_sha}",
                files=files,
            )

            logger.info(
                f"[job_id={job_id}] Review Engine finished: Verdict={report.verdict.value}, "
                f"Risk={report.risk_score}/100, Issues={len(report.issues)}"
            )

            # 6. Post review comments & suggestions back to GitHub PR
            gh_review_id = None
            try:
                gh_res = gh_service.post_pr_review(
                    repo_full_name=repo_full_name,
                    pr_number=pr_number,
                    commit_sha=commit_sha,
                    report=report,
                    files=files,
                )
                gh_review_id = str(gh_res.get("id")) if isinstance(gh_res, dict) and "id" in gh_res else None
                logger.info(f"[job_id={job_id}] Review posted to GitHub (review_id={gh_review_id})")
            except Exception as gh_post_err:
                logger.error(f"[job_id={job_id}] Failed to post review to GitHub: {gh_post_err}")
                # We still record the review in DB even if posting fails (e.g. rate limit)

            # 7. Persist Review in Database (Minimal Storage: mandatory fields only)
            db_review = Review(
                review_job_id=job.id,
                repository_id=repo.id,
                pr_number=pr_number,
                commit_sha=commit_sha,
                risk_score=report.risk_score,
                verdict=report.verdict.value,
                summary=report.summary[:500] if report.summary else "",
                issues_count=len(report.issues),
                github_review_id=gh_review_id,
                created_at=utc_now(),
            )
            db.add(db_review)
            await db.flush()

            # Detailed issues stored only if explicitly enabled (GitHub already stores comments for free)
            if settings.STORE_DETAILED_ISSUES_IN_DB:
                for issue in report.issues:
                    db_issue = ReviewIssue(
                        review_id=db_review.id,
                        level=f"L_{issue.category.value}",
                        severity=issue.severity.value,
                        confidence=issue.confidence,
                        file_path=issue.file_path,
                        line_number=issue.line_number,
                        title=issue.title,
                        description=issue.explanation,
                        suggestion=issue.suggested_code,
                        created_at=utc_now(),
                    )
                    db.add(db_issue)

            # 8. Mark job as COMPLETED
            job.status = "COMPLETED"
            job.completed_at = utc_now()
            await db.commit()
            logger.info(f"[job_id={job_id}] ReviewJob successfully completed and persisted.")

            # 9. Auto-prune old reviews to enforce minimal DB footprint
            await prune_old_reviews(db, settings.DB_RETENTION_DAYS)


        except Exception as e:
            logger.exception(f"[job_id={job_id}] Error in review worker execution: {e}")
            job.status = "FAILED"
            job.error_message = str(e)
            job.completed_at = utc_now()
            await db.commit()
