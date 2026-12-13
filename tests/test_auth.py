import unittest
import asyncio
from datetime import timedelta
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.db.base import Base
from app.db.models import User, GitHubInstallation, Repository, Review
from app.services.auth_service import create_access_token, decode_access_token


class TestAuthAndUserIsolation(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        # In-memory async SQLite engine for testing
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        self.session_factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_jwt_generation_and_decode(self):
        token = create_access_token({"sub": "42", "username": "alice"})
        self.assertIsInstance(token, str)

        payload = decode_access_token(token)
        self.assertEqual(payload.get("sub"), "42")
        self.assertEqual(payload.get("username"), "alice")

    async def test_expired_token_rejected(self):
        # Expired token in the past
        token = create_access_token({"sub": "42"}, expires_delta=timedelta(seconds=-10))
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            decode_access_token(token)
        self.assertEqual(ctx.exception.status_code, 401)

    async def test_user_data_isolation(self):
        """Ensure User A cannot query or access User B's repositories or reviews."""
        async with self.session_factory() as session:
            # Create User A
            user_a = User(github_user_id=1001, github_username="user_a")
            # Create User B
            user_b = User(github_user_id=2002, github_username="user_b")
            session.add_all([user_a, user_b])
            await session.flush()

            # Installation A for User A
            inst_a = GitHubInstallation(installation_id=111, github_account_id=1001, github_account_login="user_a", user_id=user_a.id)
            # Installation B for User B
            inst_b = GitHubInstallation(installation_id=222, github_account_id=2002, github_account_login="user_b", user_id=user_b.id)
            session.add_all([inst_a, inst_b])
            await session.flush()

            # Repo A (User A)
            repo_a = Repository(installation_id=inst_a.id, github_repo_id=901, owner="user_a", name="repo_a", full_name="user_a/repo_a")
            # Repo B (User B)
            repo_b = Repository(installation_id=inst_b.id, github_repo_id=902, owner="user_b", name="repo_b", full_name="user_b/repo_b")
            session.add_all([repo_a, repo_b])
            await session.commit()

            # Query repositories accessible to User A
            from app.api.reviews import get_user_repository_ids
            user_a_repos = await get_user_repository_ids(user_a.id, session)
            user_b_repos = await get_user_repository_ids(user_b.id, session)

            self.assertIn(repo_a.id, user_a_repos)
            self.assertNotIn(repo_b.id, user_a_repos)

            self.assertIn(repo_b.id, user_b_repos)
            self.assertNotIn(repo_a.id, user_b_repos)


if __name__ == "__main__":
    unittest.main()
