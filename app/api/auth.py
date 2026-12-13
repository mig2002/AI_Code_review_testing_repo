import logging
from typing import Optional, Dict, Any
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.db.models import User, GitHubInstallation, Repository
from app.schemas.auth import UserOut, TokenResponse, InstallUrlResponse
from app.services.auth_service import create_access_token, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Authentication"])


@router.get("/auth/github")
async def github_login(redirect_uri: Optional[str] = None):
    """Initiates GitHub OAuth flow by redirecting to GitHub."""
    if not settings.GITHUB_CLIENT_ID:
        html_content = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>GitHub OAuth Setup - AI Code Reviewer</title>
            <style>
                body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; background: #0d1117; color: #c9d1d9; }
                .card { background: #161b22; padding: 36px; border-radius: 12px; border: 1px solid #30363d; max-width: 480px; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }
                h2 { margin-top: 0; color: #58a6ff; font-size: 20px; }
                p { line-height: 1.5; font-size: 14px; color: #8b949e; }
                code { background: #21262d; padding: 2px 6px; border-radius: 4px; font-family: monospace; color: #f0883e; }
                .btn { background: #238636; color: white; border: none; padding: 10px 18px; border-radius: 6px; cursor: pointer; text-decoration: none; font-weight: 600; display: inline-block; font-size: 14px; margin-top: 8px; }
                .btn:hover { background: #2ea043; }
                .btn-secondary { background: #21262d; color: #c9d1d9; border: 1px solid #30363d; margin-left: 8px; }
                .btn-secondary:hover { background: #30363d; }
                .box { background: #0d1117; border: 1px solid #30363d; border-radius: 6px; padding: 12px; margin: 16px 0; font-size: 13px; text-align: left; }
            </style>
        </head>
        <body>
            <div class="card">
                <h2>⚡ Fast Developer Mode Available</h2>
                <p><code>GITHUB_CLIENT_ID</code> is not yet configured in your <code>.env</code> file for full GitHub OAuth.</p>
                <div class="box">
                    <b>For instant extension testing:</b><br/>
                    You do NOT need GitHub OAuth! Simply open the extension popup and click:
                    <br/><br/>
                    <center><b>⚡ One-Click Local Sign In</b></center>
                </div>
                <p>Or continue with developer mode right now:</p>
                <button class="btn" onclick="doDevLogin()">Instant Dev Sign In</button>
                <button class="btn btn-secondary" onclick="window.close()">Close Tab</button>
            </div>
            <script>
                async function doDevLogin() {
                    try {
                        const res = await fetch('/api/auth/dev-login?github_username=developer', { method: 'POST' });
                        if (!res.ok) {
                            const errText = await res.text();
                            let detailMsg = errText;
                            try {
                                const parsed = JSON.parse(errText);
                                detailMsg = parsed.detail || errText;
                            } catch (_) {}
                            throw new Error(detailMsg || ('Server returned ' + res.status));
                        }
                        const data = await res.json();
                        localStorage.setItem('auth_token', data.access_token);
                        try {
                            if (window.opener) {
                                window.opener.postMessage({ type: 'AI_CODE_REVIEW_AUTH_SUCCESS', payload: data }, '*');
                            }
                        } catch (err) {}
                        alert('Developer sign in successful! You can now close this tab and open the extension popup.');
                        window.close();
                    } catch (e) {
                        alert('Login failed: ' + e.message);
                    }
                }
            </script>
        </body>
        </html>
        """
        return HTMLResponse(content=html_content)


    callback_url = redirect_uri or f"{settings.APP_BASE_URL}/api/auth/github/callback"
    github_auth_url = (
        f"https://github.com/login/oauth/authorize"
        f"?client_id={settings.GITHUB_CLIENT_ID}"
        f"&redirect_uri={callback_url}"
        f"&scope=read:user,user:email"
    )
    return RedirectResponse(url=github_auth_url)


@router.get("/auth/github/callback")
async def github_callback(
    code: str = Query(..., description="Authorization code returned by GitHub"),
    format: Optional[str] = Query(None, description="'json' to return JSON, otherwise HTML response"),
    db: AsyncSession = Depends(get_db),
):
    """Handles GitHub OAuth callback, creates or updates User, and returns JWT session."""
    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GitHub OAuth credentials not configured on backend.",
        )

    # 1. Exchange code for GitHub access token
    token_url = "https://github.com/login/oauth/access_token"
    token_payload = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "client_secret": settings.GITHUB_CLIENT_SECRET,
        "code": code,
    }
    headers = {"Accept": "application/json"}

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_res = await client.post(token_url, json=token_payload, headers=headers)
        if token_res.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to exchange code for GitHub token.")
        
        token_data = token_res.json()
        gh_token = token_data.get("access_token")
        if not gh_token:
            error_desc = token_data.get("error_description", "Unknown OAuth error")
            raise HTTPException(status_code=400, detail=f"GitHub OAuth error: {error_desc}")

        # 2. Fetch user profile
        user_res = await client.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {gh_token}", "User-Agent": "AI-Code-Reviewer"},
        )
        if user_res.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to fetch GitHub user profile.")
        
        gh_user = user_res.json()
        github_user_id = gh_user.get("id")
        github_username = gh_user.get("login")
        avatar_url = gh_user.get("avatar_url")
        email = gh_user.get("email")

        # 3. If email is not public, fetch primary email
        if not email:
            email_res = await client.get(
                "https://api.github.com/user/emails",
                headers={"Authorization": f"Bearer {gh_token}", "User-Agent": "AI-Code-Reviewer"},
            )
            if email_res.status_code == 200:
                emails = email_res.json()
                for e in emails:
                    if e.get("primary") and e.get("verified"):
                        email = e.get("email")
                        break

    # 4. Upsert User in database
    result = await db.execute(select(User).where(User.github_user_id == github_user_id))
    user = result.scalar_one_or_none()

    if user:
        user.github_username = github_username
        user.avatar_url = avatar_url
        if email:
            user.email = email
    else:
        user = User(
            github_user_id=github_user_id,
            github_username=github_username,
            avatar_url=avatar_url,
            email=email,
        )
        db.add(user)
    
    await db.flush()

    # 5. Link any existing GitHubApp installations matching this account
    inst_result = await db.execute(
        select(GitHubInstallation).where(
            (GitHubInstallation.github_account_id == github_user_id)
            | (GitHubInstallation.github_account_login == github_username)
        )
    )
    for inst in inst_result.scalars().all():
        inst.user_id = user.id

    await db.commit()
    await db.refresh(user)

    # 6. Generate application JWT
    access_token = create_access_token({"sub": str(user.id), "username": user.github_username})

    # Return JSON if requested
    if format == "json":
        return TokenResponse(access_token=access_token, user=UserOut.model_validate(user))

    # Return HTML that passes token to the browser extension / frontend
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Signed in - AI Code Reviewer</title>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; background: #0d1117; color: #c9d1d9; }}
            .card {{ text-align: center; background: #161b22; padding: 40px; border-radius: 12px; border: 1px solid #30363d; max-width: 440px; box-shadow: 0 8px 24px rgba(0,0,0,0.5); }}
            .btn {{ background: #238636; color: white; border: none; padding: 10px 20px; border-radius: 6px; cursor: pointer; text-decoration: none; font-weight: 600; display: inline-block; margin-top: 15px; font-size: 14px; }}
            .btn:hover {{ background: #2ea043; }}
            .sync-box {{ margin-top: 15px; padding: 10px; border-radius: 6px; background: rgba(56, 139, 253, 0.1); border: 1px solid #388bfd; color: #58a6ff; font-size: 13px; }}
        </style>
    </head>
    <body>
        <div class="card">
            <h2>Authentication Successful!</h2>
            <p>Welcome, <b>{user.github_username}</b>!</p>
            <div id="sync-status" class="sync-box">
                <b>✓ Account Connected!</b><br/>You may now close this tab and open the extension popup.
            </div>
            <div id="ai-auth-token" style="display:none;">{access_token}</div>
            <button class="btn" onclick="sendToExtension()">Return to Extension</button>
        </div>
        <script>
            const authPayload = {{
                access_token: "{access_token}",
                user: {{
                    id: {user.id},
                    github_username: "{user.github_username}",
                    avatar_url: "{user.avatar_url or ''}"
                }}
            }};
            try {{
                localStorage.setItem("auth_token", "{access_token}");
                localStorage.setItem("ai_review_auth", JSON.stringify(authPayload));
                window.postMessage({{ type: "AI_CODE_REVIEW_AUTH_SUCCESS", payload: authPayload }}, "*");
            }} catch (e) {{}}
            function sendToExtension() {{
                window.close();
            }}
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html_content)


@router.post("/auth/dev-login", response_model=TokenResponse)
async def dev_login(
    github_username: str = Query("dev_user", description="Username for simulated developer login"),
    db: AsyncSession = Depends(get_db),
):
    """Development / Testing login endpoint to issue JWT without GitHub OAuth callbacks."""
    if not settings.DEBUG:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Dev login only enabled in DEBUG mode.")

    if github_username in ("dev_user", "developer"):
        user = (await db.execute(select(User).order_by(User.id.desc()))).scalars().first()
    else:
        result = await db.execute(select(User).where(User.github_username == github_username))
        user = result.scalars().first()

    if not user:
        import random
        user = User(
            github_user_id=random.randint(100000, 999999),
            github_username=github_username,
            avatar_url=f"https://github.com/{github_username}.png",
            email=f"{github_username}@example.com",
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

    # Ensure a sample installation exists for the dev user
    inst_res = await db.execute(select(GitHubInstallation).where(GitHubInstallation.user_id == user.id))
    inst = inst_res.scalars().first()
    if not inst:
        inst = GitHubInstallation(
            user_id=user.id,
            installation_id=54321,
            github_account_id=user.github_user_id,
            github_account_login=user.github_username,
            account_type="User",
        )
        db.add(inst)
        await db.commit()
        await db.refresh(inst)

    # Ensure demo repository exists
    repo_res = await db.execute(select(Repository).where(Repository.installation_id == inst.id))
    repo = repo_res.scalars().first()
    if not repo:
        repo = Repository(
            installation_id=inst.id,
            github_repo_id=1001,
            owner="mig2002",
            name="test_AI_code_review",
            full_name="mig2002/test_AI_code_review",
            enabled=True,
        )
        db.add(repo)
        await db.commit()
        await db.refresh(repo)

    token = create_access_token({"sub": str(user.id), "username": user.github_username})
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))



@router.get("/me")
async def get_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return authenticated user profile and connected installations count."""
    inst_res = await db.execute(
        select(GitHubInstallation).where(GitHubInstallation.user_id == current_user.id)
    )
    installations = inst_res.scalars().all()
    
    return {
        "user": UserOut.model_validate(current_user),
        "installations_count": len(installations),
        "has_app_installed": len(installations) > 0,
    }


@router.get("/auth/install-url", response_model=InstallUrlResponse)
def get_install_url():
    """Return direct link to install the GitHub App."""
    slug = settings.GITHUB_APP_SLUG
    return InstallUrlResponse(
        install_url=f"https://github.com/apps/{slug}/installations/new"
    )
