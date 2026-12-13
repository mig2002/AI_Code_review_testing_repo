import unittest
import time
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization
from app.services.github_app import GitHubAppService, GitHubAppAuthError


class TestGitHubAppAuth(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Generate a temporary RSA private key for testing JWT generation
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        cls.pem_key = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")

        # Extract public key for verification
        cls.public_key = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8")

    def test_missing_credentials_raises_error(self):
        service = GitHubAppService(app_id="", private_key="")
        with self.assertRaises(GitHubAppAuthError):
            service.generate_app_jwt()

    def test_jwt_generation_and_claims(self):
        service = GitHubAppService(app_id="123456", private_key=self.pem_key)
        token = service.generate_app_jwt()
        self.assertIsInstance(token, str)

        # Verify JWT using public key
        payload = jwt.decode(token, self.public_key, algorithms=["RS256"])
        self.assertEqual(payload.get("iss"), "123456")
        self.assertTrue(payload.get("exp") > payload.get("iat"))
        # Expiration must be <= 10 minutes from now
        self.assertLessEqual(payload.get("exp") - payload.get("iat"), 10 * 60)

    def test_token_caching_logic(self):
        service = GitHubAppService(app_id="123456", private_key=self.pem_key)
        # Prepopulate cache
        now = time.time()
        service._token_cache[999] = {
            "token": "cached_access_token_123",
            "expires_at": now + 1800,  # 30 mins remaining
        }

        # Run get_installation_access_token
        import asyncio
        token = asyncio.run(service.get_installation_access_token(999))
        self.assertEqual(token, "cached_access_token_123")


if __name__ == "__main__":
    unittest.main()
