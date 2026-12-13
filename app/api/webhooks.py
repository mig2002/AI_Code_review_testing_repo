import hmac
import hashlib
import logging
from typing import Optional, Dict, Any
from fastapi import APIRouter, Request, Header, HTTPException, BackgroundTasks, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db
from app.db.models import GitHubInstallation, Repository, ReviewJob, User
from app.workers.review_worker import execute_review_job

logger = logging.getLogger("webhook_api")

router = APIRouter(tags=["Webhooks"])


def verify_webhook_signature(payload_bytes: bytes, signature_header: Optional[str]) -> bool:
    """Verify HMAC SHA-256 signature from GitHub webhook using constant-time comparison."""
    secret = settings.effective_webhook_secret

    if not secret:
        if settings.DEBUG:
            logger.warning("No webhook secret configured in DEBUG mode. Allowing payload without signature check.")
            return True
        return False

    if not signature_header:
        if settings.DEBUG:
            logger.warning("No signature header provided in DEBUG mode. Allowing payload.")
            return True
        return False

    if not signature_header.startswith("sha256="):
        if settings.DEBUG:
            logger.warning("Invalid signature header format in DEBUG mode. Allowing payload.")
            return True
        return False

    expected_signature = signature_header.split("sha256=")[1]
    mac = hmac.new(
        key=secret.encode("utf-8"),
        msg=payload_bytes,
        digestmod=hashlib.sha256,
    )
    is_valid = hmac.compare_digest(mac.hexdigest(), expected_signature)
    if not is_valid:
        if settings.DEBUG:
            logger.warning(
                "HMAC SHA-256 signature mismatch! Allowing webhook payload because DEBUG=True. "
                "Please make sure your GitHub App Webhook Secret matches .env for production."
            )
            return True
        return False

    return True



@router.post("/webhooks/github")
@router.post("/webhook")
@router.post("/")
async def github_webhook_endpoint(
    request: Request,
    background_tasks: BackgroundTasks,
    x_github_event: Optional[str] = Header(None, alias="X-GitHub-Event"),
    x_hub_signature_256: Optional[str] = Header(None, alias="X-Hub-Signature-256"),
    x_github_delivery: Optional[str] = Header(None, alias="X-GitHub-Delivery"),
    db: AsyncSession = Depends(get_db),
):
    """Secure webhook handler for GitHub App events."""
    body_bytes = await request.body()

    # 1. Validate signature
    if not verify_webhook_signature(body_bytes, x_hub_signature_256):
        logger.warning("Rejected webhook request: Invalid HMAC SHA-256 signature!")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    # 2. Ping event (received when setting up webhook)
    if x_github_event == "ping":
        logger.info("GitHub webhook ping received. Webhook verified successfully.")
        return {"status": "pong", "message": "GitHub App Webhook active"}

    payload: Dict[str, Any] = await request.json()

    # 3. Installation Events (GitHub App added / removed)
    if x_github_event == "installation":
        action = payload.get("action")
        inst_data = payload.get("installation", {})
        installation_id = inst_data.get("id")
        account = inst_data.get("account", {})
        account_id = account.get("id")
        account_login = account.get("login")
        account_type = account.get("type", "User")

        if action in ("created", "unsuspend"):
            logger.info(f"GitHub App installed for {account_login} (installation_id={installation_id})")
            
            # Find user if already registered
            user_res = await db.execute(select(User).where(User.github_user_id == account_id))
            user = user_res.scalar_one_or_none()

            # Upsert GitHubInstallation
            inst_res = await db.execute(
                select(GitHubInstallation).where(GitHubInstallation.installation_id == installation_id)
            )
            inst = inst_res.scalar_one_or_none()
            if not inst:
                inst = GitHubInstallation(
                    installation_id=installation_id,
                    github_account_id=account_id,
                    github_account_login=account_login,
                    account_type=account_type,
                    user_id=user.id if user else None,
                )
                db.add(inst)
            else:
                inst.github_account_login = account_login
                if user and not inst.user_id:
                    inst.user_id = user.id

            await db.flush()

            # If repositories are included in creation payload, synchronize them
            repos_data = payload.get("repositories", [])
            for r in repos_data:
                r_id = r.get("id")
                r_full_name = r.get("full_name", "")
                r_name = r.get("name", "")
                r_owner = account_login

                existing_r = (
                    await db.execute(select(Repository).where(Repository.github_repo_id == r_id))
                ).scalar_one_or_none()

                if not existing_r:
                    db.add(
                        Repository(
                            installation_id=inst.id,
                            github_repo_id=r_id,
                            owner=r_owner,
                            name=r_name,
                            full_name=r_full_name,
                            enabled=True,
                        )
                    )
            await db.commit()
            return {"status": "success", "event": "installation_created"}

        elif action in ("deleted", "suspend"):
            logger.info(f"GitHub App uninstalled/suspended for {account_login}")
            inst_res = await db.execute(
                select(GitHubInstallation).where(GitHubInstallation.installation_id == installation_id)
            )
            inst = inst_res.scalar_one_or_none()
            if inst:
                await db.delete(inst)
                await db.commit()
            return {"status": "success", "event": "installation_deleted"}

    # 4. Installation Repositories Events (repos added / removed from app)
    if x_github_event == "installation_repositories":
        action = payload.get("action")
        inst_id = payload.get("installation", {}).get("id")
        inst_res = await db.execute(
            select(GitHubInstallation).where(GitHubInstallation.installation_id == inst_id)
        )
        inst = inst_res.scalar_one_or_none()

        if inst:
            if action == "added":
                for r in payload.get("repositories_added", []):
                    r_id = r["id"]
                    r_full = r["full_name"]
                    parts = r_full.split("/")
                    r_owner = parts[0] if len(parts) > 1 else ""
                    r_name = parts[1] if len(parts) > 1 else r_full
                    existing = (
                        await db.execute(select(Repository).where(Repository.github_repo_id == r_id))
                    ).scalar_one_or_none()
                    if not existing:
                        db.add(
                            Repository(
                                installation_id=inst.id,
                                github_repo_id=r_id,
                                owner=r_owner,
                                name=r_name,
                                full_name=r_full,
                                enabled=True,
                            )
                        )
            elif action == "removed":
                for r in payload.get("repositories_removed", []):
                    r_id = r["id"]
                    existing = (
                        await db.execute(select(Repository).where(Repository.github_repo_id == r_id))
                    ).scalar_one_or_none()
                    if existing:
                        existing.enabled = False
            await db.commit()
        return {"status": "success", "event": f"installation_repositories_{action}"}

    # 5. Pull Request Events
    if x_github_event == "pull_request":
        action = payload.get("action")
        pr_data = payload.get("pull_request", {})
        repo_data = payload.get("repository", {})

        pr_number = pr_data.get("number")
        commit_sha = pr_data.get("head", {}).get("sha")
        repo_id = repo_data.get("id")
        repo_full_name = repo_data.get("full_name")
        installation_id = payload.get("installation", {}).get("id")

        logger.info(
            f"Webhook PR event received: action='{action}', repo='{repo_full_name}', "
            f"PR=#{pr_number}, commit={commit_sha[:8] if commit_sha else 'None'}"
        )

        # Only review on opened, synchronize (new commits pushed), or reopened
        if action not in ("opened", "synchronize", "reopened"):
            return {
                "status": "ignored",
                "reason": f"Pull request action '{action}' does not trigger a review.",
            }

        if not repo_id or not pr_number or not commit_sha:
            return {"status": "ignored", "reason": "Missing required PR metadata."}

        # 5a. Find or auto-register Repository in database
        repo_res = await db.execute(
            select(Repository).where(Repository.github_repo_id == repo_id)
        )
        repository = repo_res.scalar_one_or_none()

        if not repository:
            # Auto-register under installation if exists
            inst_obj = None
            if installation_id:
                inst_res = await db.execute(
                    select(GitHubInstallation).where(GitHubInstallation.installation_id == installation_id)
                )
                inst_obj = inst_res.scalar_one_or_none()
                if not inst_obj:
                    inst_obj = GitHubInstallation(
                        installation_id=installation_id,
                        github_account_id=repo_data.get("owner", {}).get("id", 0),
                        github_account_login=repo_data.get("owner", {}).get("login", ""),
                    )
                    db.add(inst_obj)
                    await db.flush()

            if inst_obj:
                repository = Repository(
                    installation_id=inst_obj.id,
                    github_repo_id=repo_id,
                    owner=repo_data.get("owner", {}).get("login", ""),
                    name=repo_data.get("name", ""),
                    full_name=repo_full_name,
                    enabled=True,
                )
                db.add(repository)
                await db.commit()
                await db.refresh(repository)
            else:
                logger.warning(f"Repository {repo_full_name} received webhook without known installation.")
                return {"status": "skipped", "reason": "Repository not linked to an installation."}

        # 5b. Check if repository has reviews enabled
        if not repository.enabled:
            logger.info(f"Skipping review for {repo_full_name}: automated reviews are disabled in settings.")
            return {"status": "skipped", "reason": "Repository automated reviews are disabled."}

        # 5c. Strong Idempotency Check: (repository_id, pr_number, commit_sha)
        job_res = await db.execute(
            select(ReviewJob).where(
                ReviewJob.repository_id == repository.id,
                ReviewJob.pr_number == pr_number,
                ReviewJob.commit_sha == commit_sha,
            )
        )
        existing_job = job_res.scalar_one_or_none()

        if existing_job:
            if existing_job.status in ("COMPLETED", "RUNNING"):
                logger.info(
                    f"Idempotency hit: commit {commit_sha[:8]} on {repo_full_name}#{pr_number} "
                    f"is already {existing_job.status}. Skipping duplicate review."
                )
                return {
                    "status": "duplicate",
                    "job_id": existing_job.id,
                    "job_status": existing_job.status,
                    "message": "This commit has already been reviewed or is currently running.",
                }
            elif existing_job.status == "FAILED":
                # Allow retry of failed job
                logger.info(f"Retrying previously failed job {existing_job.id} for commit {commit_sha[:8]}")
                existing_job.status = "QUEUED"
                await db.commit()
                background_tasks.add_task(execute_review_job, existing_job.id)
                return {
                    "status": "queued",
                    "job_id": existing_job.id,
                    "message": "Retrying previously failed review job in the background.",
                }

        # 5d. Create new ReviewJob
        new_job = ReviewJob(
            repository_id=repository.id,
            pr_number=pr_number,
            commit_sha=commit_sha,
            github_delivery_id=x_github_delivery,
            status="QUEUED",
        )
        db.add(new_job)
        await db.commit()
        await db.refresh(new_job)

        # 5e. Dispatch to background worker
        background_tasks.add_task(execute_review_job, new_job.id)
        logger.info(f"Created ReviewJob #{new_job.id} for {repo_full_name}#{pr_number}. Dispatched to worker.")

        return {
            "status": "queued",
            "job_id": new_job.id,
            "repository": repo_full_name,
            "pr_number": pr_number,
            "commit_sha": commit_sha,
            "message": "AI code review job queued successfully.",
        }

    return {"status": "ignored", "reason": f"Unhandled event type: '{x_github_event}'"}
