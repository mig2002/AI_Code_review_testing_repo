import time
import os
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
import httpx
import jwt
from app.config import settings
from app.services.github_service import GitHubService

logger = logging.getLogger(__name__)


class GitHubAppAuthError(Exception):
    """Raised when GitHub App authentication fails."""
    pass


class GitHubAppService:
    """Manages GitHub App authentication, JWT creation, and installation token caching."""

    def __init__(
        self,
        app_id: Optional[str] = None,
        private_key: Optional[str] = None,
        private_key_path: Optional[str] = None,
    ):
        self.app_id = app_id if app_id is not None else settings.GITHUB_APP_ID
        self._private_key = private_key if private_key is not None else settings.GITHUB_PRIVATE_KEY
        self.private_key_path = private_key_path if private_key_path is not None else settings.GITHUB_PRIVATE_KEY_PATH


        # In-memory token cache: {installation_id: {"token": str, "expires_at": float (unix timestamp)}}
        self._token_cache: Dict[int, Dict[str, Any]] = {}

    def get_private_key(self) -> str:
        """Retrieve the RSA private key PEM string from variable or file."""
        if self._private_key and self._private_key.strip():
            # If formatted with escaped newlines (\n), convert to actual newlines
            key = self._private_key.replace("\\n", "\n").strip()
            return key

        if self.private_key_path and os.path.exists(self.private_key_path):
            with open(self.private_key_path, "r", encoding="utf-8") as f:
                return f.read().strip()

        raise GitHubAppAuthError(
            "GitHub App Private Key is not configured! Provide GITHUB_PRIVATE_KEY or GITHUB_PRIVATE_KEY_PATH."
        )

    def generate_app_jwt(self) -> str:
        """Create an RS256 signed JWT for authenticating as the GitHub App.
        
        Valid for up to 10 minutes according to GitHub App specifications.
        """
        if not self.app_id:
            raise GitHubAppAuthError("GITHUB_APP_ID is not configured.")

        private_key = self.get_private_key()
        now = int(time.time())

        payload = {
            "iat": now - 60,  # 60s in the past to allow for clock drift
            "exp": now + (9 * 60),  # 9 minutes lifetime (GitHub max is 10 min)
            "iss": str(self.app_id),
        }

        try:
            token = jwt.encode(payload, private_key, algorithm="RS256")
            # If pyjwt returns bytes in older versions, decode to str
            return token.decode("utf-8") if isinstance(token, bytes) else token
        except Exception as e:
            logger.error(f"Failed to generate GitHub App JWT: {e}")
            raise GitHubAppAuthError(f"Error signing JWT with private key: {e}") from e

    async def get_installation_access_token(self, installation_id: int) -> str:
        """Request or return cached installation access token for a given installation_id."""
        now = time.time()

        # Check in-memory cache (ensure token is valid for at least 5 more minutes)
        if installation_id in self._token_cache:
            entry = self._token_cache[installation_id]
            if entry["expires_at"] - now > 300:
                logger.debug(f"Using cached installation access token for installation {installation_id}")
                return entry["token"]

        jwt_token = self.generate_app_jwt()
        url = f"https://api.github.com/app/installations/{installation_id}/access_tokens"
        headers = {
            "Authorization": f"Bearer {jwt_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AI-Code-Reviewer-App",
        }

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(url, headers=headers)

            if response.status_code not in (200, 201):
                logger.error(
                    f"Failed to get installation token for {installation_id}: "
                    f"HTTP {response.status_code} - {response.text}"
                )
                raise GitHubAppAuthError(
                    f"GitHub App failed to obtain installation token for {installation_id}: {response.text}"
                )

            data = response.json()
            token = data["token"]
            expires_at_iso = data.get("expires_at")

            # Parse expires_at (e.g. '2026-09-26T12:00:00Z')
            if expires_at_iso:
                try:
                    exp_dt = datetime.fromisoformat(expires_at_iso.replace("Z", "+00:00"))
                    exp_timestamp = exp_dt.timestamp()
                except Exception:
                    exp_timestamp = now + 3500  # Default ~58 minutes
            else:
                exp_timestamp = now + 3500

            self._token_cache[installation_id] = {
                "token": token,
                "expires_at": exp_timestamp,
            }

            logger.info(f"Generated fresh installation access token for installation {installation_id}")
            return token

    async def get_github_service_for_installation(self, installation_id: int) -> GitHubService:
        """Obtain an authenticated GitHubService instance for a specific GitHub App installation."""
        token = await self.get_installation_access_token(installation_id)
        return GitHubService(token=token)

    async def get_app_info(self) -> Dict[str, Any]:
        """Verify GitHub App authentication by fetching app details."""
        jwt_token = self.generate_app_jwt()
        url = "https://api.github.com/app"
        headers = {
            "Authorization": f"Bearer {jwt_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            return response.json()

    async def get_installation_repositories(self, installation_id: int) -> list[Dict[str, Any]]:
        """Fetch all repositories accessible by this installation."""
        token = await self.get_installation_access_token(installation_id)
        url = "https://api.github.com/installation/repositories"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            data = response.json()
            return data.get("repositories", [])


# Singleton instance
github_app = GitHubAppService()
