import os
import unittest
from unittest.mock import patch, MagicMock
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.db.base import Base
from app.db.models import GitHubInstallation, Repository, ReviewJob, Review
import app.db.session as db_session_module
from app.workers.review_worker import execute_review_job
from app.schemas.review import ReviewReport, ReviewVerdict, ReviewIssue, ReviewSeverity, ReviewCategory


class TestReviewWorker(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.db_path = "./test_worker.db"
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

        self.engine = create_async_engine(f"sqlite+aiosqlite:///{self.db_path}", echo=False)
        self.session_factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Patch global AsyncSessionLocal
        self.orig_session_local = db_session_module.AsyncSessionLocal
        db_session_module.AsyncSessionLocal = self.session_factory

    async def asyncTearDown(self):
        db_session_module.AsyncSessionLocal = self.orig_session_local
        await self.engine.dispose()
        if os.path.exists(self.db_path):
            try:
                os.remove(self.db_path)
            except Exception:
                pass

    async def _create_test_job(self) -> int:
        async with self.session_factory() as session:
            inst = GitHubInstallation(
                installation_id=5555,
                github_account_id=123,
                github_account_login="org-test",
            )
            session.add(inst)
            await session.flush()

            repo = Repository(
                installation_id=inst.id,
                github_repo_id=6666,
                owner="org-test",
                name="app-test",
                full_name="org-test/app-test",
                enabled=True,
            )
            session.add(repo)
            await session.flush()

            job = ReviewJob(
                repository_id=repo.id,
                pr_number=10,
                commit_sha="abcdef123456",
                status="QUEUED",
            )
            session.add(job)
            await session.commit()
            return job.id

    @patch("app.workers.review_worker.github_app.get_github_service_for_installation")
    @patch("app.workers.review_worker.ReviewEngine.review_pull_request")
    async def test_worker_successful_review_lifecycle(self, mock_engine_review, mock_get_gh):
        job_id = await self._create_test_job()

        # Mock GitHub service
        mock_gh = MagicMock()
        mock_gh.get_pr_diff.return_value = """diff --git a/src/main.py b/src/main.py
new file mode 100644
index 0000000..8b13789
--- /dev/null
+++ b/src/main.py
@@ -0,0 +1,3 @@
+def hello():
+    print("hello world")
+    return True
"""
        mock_gh.post_pr_review.return_value = {"id": 9999}
        mock_get_gh.return_value = mock_gh

        # Mock ReviewEngine
        mock_report = ReviewReport(
            summary="Clean changes, tests pass.",
            risk_score=15,
            verdict=ReviewVerdict.APPROVE,
            issues=[
                ReviewIssue(
                    file_path="src/main.py",
                    line_number=2,
                    category=ReviewCategory.CODE_STYLE,
                    severity=ReviewSeverity.INFO,
                    title="Consider docstring",
                    explanation="Add a brief docstring to explain the function.",
                )
            ],
            reviewed_files_count=1,
        )
        mock_engine_review.return_value = mock_report

        # Execute worker
        await execute_review_job(job_id)

        # Verify DB updates
        async with self.session_factory() as session:
            job = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one()
            self.assertEqual(job.status, "COMPLETED")
            self.assertIsNotNone(job.completed_at)

            # Check created Review
            from sqlalchemy.orm import selectinload
            rev = (
                await session.execute(
                    select(Review).options(selectinload(Review.issues)).where(Review.review_job_id == job_id)
                )
            ).scalar_one()
            self.assertEqual(rev.risk_score, 15)
            self.assertEqual(rev.verdict, "APPROVE")
            self.assertEqual(rev.issues_count, 1)

    @patch("app.workers.review_worker.github_app.get_github_service_for_installation")
    async def test_worker_diff_size_safeguard(self, mock_get_gh):
        job_id = await self._create_test_job()

        mock_gh = MagicMock()
        # Create massive diff exceeding 5000 lines
        mock_gh.get_pr_diff.return_value = "\n".join(["+line"] * 5500)
        mock_get_gh.return_value = mock_gh

        await execute_review_job(job_id)

        async with self.session_factory() as session:
            job = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one()
            self.assertEqual(job.status, "COMPLETED")
            self.assertIn("exceeds maximum limit", job.error_message)

    @patch("app.workers.review_worker.github_app.get_github_service_for_installation")
    async def test_worker_failure_resilience(self, mock_get_gh):
        job_id = await self._create_test_job()

        mock_gh = MagicMock()
        mock_gh.get_pr_diff.side_effect = RuntimeError("Network connection timed out")
        mock_get_gh.return_value = mock_gh

        # Must not raise / crash
        await execute_review_job(job_id)

        async with self.session_factory() as session:
            job = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one()
            self.assertEqual(job.status, "FAILED")
            self.assertIn("Network connection timed out", job.error_message)

    async def test_auto_prune_old_reviews(self):
        from app.workers.review_worker import prune_old_reviews
        from datetime import datetime, timezone, timedelta

        job_id = await self._create_test_job()
        old_time = datetime.now(timezone.utc) - timedelta(days=30)

        # Mark job as old and completed
        async with self.session_factory() as session:
            job = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one()
            job.created_at = old_time
            job.status = "COMPLETED"
            await session.commit()

        # Prune with 14-day retention
        async with self.session_factory() as session:
            pruned = await prune_old_reviews(session, retention_days=14)
            self.assertGreaterEqual(pruned, 1)

            # Confirm old job was deleted
            remaining = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one_or_none()
            self.assertIsNone(remaining)


if __name__ == "__main__":
    unittest.main()

