import os
import unittest
import hmac
import hashlib
import json
import httpx
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.config import settings
from app.db.base import Base
from app.db.models import GitHubInstallation, Repository, ReviewJob
from app.db.session import get_db
import app.db.session as db_session_module
from app.api.webhooks import verify_webhook_signature
from app.main import app


class TestWebhooksAndIdempotency(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.db_path = "./test_webhook.db"
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

        self.engine = create_async_engine(f"sqlite+aiosqlite:///{self.db_path}", echo=False)
        self.session_factory = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Patch global AsyncSessionLocal so background worker shares the test DB
        self.orig_session_local = db_session_module.AsyncSessionLocal
        db_session_module.AsyncSessionLocal = self.session_factory

        async def override_get_db():
            async with self.session_factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        self.transport = httpx.ASGITransport(app=app)
        self.client = httpx.AsyncClient(transport=self.transport, base_url="http://test")

    async def asyncTearDown(self):
        app.dependency_overrides.clear()
        db_session_module.AsyncSessionLocal = self.orig_session_local
        await self.client.aclose()
        await self.engine.dispose()
        if os.path.exists(self.db_path):
            try:
                os.remove(self.db_path)
            except Exception:
                pass

    def _sign_payload(self, body_bytes: bytes, secret: str) -> str:
        mac = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256)
        return f"sha256={mac.hexdigest()}"

    def test_signature_verification_logic(self):
        secret = "test_webhook_secret_123"
        payload = b'{"action": "opened"}'

        valid_sig = self._sign_payload(payload, secret)

        # Temporarily mock effective_webhook_secret
        orig_secret = settings.GITHUB_WEBHOOK_SECRET
        orig_debug = settings.DEBUG
        try:
            settings.GITHUB_WEBHOOK_SECRET = secret
            settings.DEBUG = False

            # Valid signature must pass
            self.assertTrue(verify_webhook_signature(payload, valid_sig))

            # Invalid signature must fail
            self.assertFalse(verify_webhook_signature(payload, "sha256=invalidhash"))

            # Tampered body must fail
            self.assertFalse(verify_webhook_signature(b'{"action": "tampered"}', valid_sig))

            # Missing signature must fail
            self.assertFalse(verify_webhook_signature(payload, None))
        finally:
            settings.GITHUB_WEBHOOK_SECRET = orig_secret
            settings.DEBUG = orig_debug

    async def test_webhook_ping_event(self):
        secret = "test_webhook_secret"
        settings.GITHUB_WEBHOOK_SECRET = secret
        payload = json.dumps({"zen": "Keep it logically awesome."}).encode("utf-8")
        sig = self._sign_payload(payload, secret)

        headers = {
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-Hub-Signature-256": sig,
        }

        response = await self.client.post("/webhooks/github", content=payload, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json().get("status"), "pong")

    async def test_pull_request_webhook_and_idempotency(self):
        """Test PR webhook ingestion and verify duplicate delivery returns idempotency hit."""
        secret = "test_webhook_secret"
        settings.GITHUB_WEBHOOK_SECRET = secret

        pr_payload = {
            "action": "opened",
            "number": 42,
            "installation": {"id": 8888},
            "repository": {
                "id": 7777,
                "name": "super-app",
                "full_name": "acme/super-app",
                "owner": {"id": 1234, "login": "acme"},
            },
            "pull_request": {
                "number": 42,
                "head": {"sha": "c0ffee1234567890"},
            },
        }
        body = json.dumps(pr_payload).encode("utf-8")
        sig = self._sign_payload(body, secret)

        headers = {
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": sig,
            "X-GitHub-Delivery": "delivery-uuid-1",
        }

        # 1. First delivery -> should queue a new ReviewJob
        res1 = await self.client.post("/webhooks/github", content=body, headers=headers)
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()
        self.assertEqual(data1.get("status"), "queued")
        job_id = data1.get("job_id")
        self.assertIsNotNone(job_id)

        # Simulate job marked COMPLETED
        async with self.session_factory() as session:
            from sqlalchemy import select
            job = (await session.execute(select(ReviewJob).where(ReviewJob.id == job_id))).scalar_one()
            job.status = "COMPLETED"
            await session.commit()

        # 2. Duplicate delivery (e.g. GitHub redelivery with same commit sha)
        headers["X-GitHub-Delivery"] = "delivery-uuid-2"
        res2 = await self.client.post("/webhooks/github", content=body, headers=headers)
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()
        # Must catch idempotency and NOT queue another review
        self.assertEqual(data2.get("status"), "duplicate")
        self.assertEqual(data2.get("job_id"), job_id)


if __name__ == "__main__":
    unittest.main()
