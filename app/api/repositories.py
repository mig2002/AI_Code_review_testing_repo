import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.db.models import User, Repository, GitHubInstallation
from app.schemas.repository import RepositoryOut, RepositoryUpdate
from app.services.auth_service import get_current_user
from app.services.github_app import github_app

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/repositories", tags=["Repositories"])


@router.get("", response_model=List[RepositoryOut])
async def list_repositories(
    sync: bool = Query(False, description="Sync repositories directly from GitHub App installations"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all repositories accessible to the current user with enabled status.
    
    Ensures strict user isolation: only returns repositories associated with
    installations linked to the authenticated user.
    """
    # 1. Fetch user installations
    inst_res = await db.execute(
        select(GitHubInstallation).where(GitHubInstallation.user_id == current_user.id)
    )
    installations = inst_res.scalars().all()
    installation_ids = [inst.id for inst in installations]

    if not installation_ids:
        return []

    # 2. Optionally sync from GitHub App
    if sync:
        for inst in installations:
            try:
                gh_repos = await github_app.get_installation_repositories(inst.installation_id)
                for r in gh_repos:
                    repo_id = r["id"]
                    repo_res = await db.execute(
                        select(Repository).where(Repository.github_repo_id == repo_id)
                    )
                    existing_repo = repo_res.scalar_one_or_none()

                    owner_login = r.get("owner", {}).get("login", "")
                    repo_name = r.get("name", "")
                    full_name = r.get("full_name", f"{owner_login}/{repo_name}")

                    if existing_repo:
                        existing_repo.owner = owner_login
                        existing_repo.name = repo_name
                        existing_repo.full_name = full_name
                        existing_repo.installation_id = inst.id
                    else:
                        new_repo = Repository(
                            installation_id=inst.id,
                            github_repo_id=repo_id,
                            owner=owner_login,
                            name=repo_name,
                            full_name=full_name,
                            enabled=True,
                        )
                        db.add(new_repo)
                await db.commit()
            except Exception as e:
                logger.warning(f"Could not sync repos for installation {inst.installation_id}: {e}")

    # 3. Retrieve repositories for the user's installations
    repo_res = await db.execute(
        select(Repository)
        .where(Repository.installation_id.in_(installation_ids))
        .order_by(Repository.full_name.asc())
    )
    repos = repo_res.scalars().all()
    return [RepositoryOut.model_validate(r) for r in repos]


@router.get("/{repo_id}", response_model=RepositoryOut)
async def get_repository(
    repo_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get single repository details with access authorization check."""
    repo_res = await db.execute(
        select(Repository)
        .options(selectinload(Repository.installation))
        .where(Repository.id == repo_id)
    )
    repo = repo_res.scalar_one_or_none()

    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

    if not repo.installation or repo.installation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this repository.",
        )

    return RepositoryOut.model_validate(repo)


@router.patch("/{repo_id}", response_model=RepositoryOut)
async def update_repository_settings(
    repo_id: int,
    update: RepositoryUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Enable or disable automatic AI code reviews for a repository."""
    repo_res = await db.execute(
        select(Repository)
        .options(selectinload(Repository.installation))
        .where(Repository.id == repo_id)
    )
    repo = repo_res.scalar_one_or_none()

    if not repo:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found.")

    # Authorization verification
    if not repo.installation or repo.installation.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this repository's settings.",
        )

    repo.enabled = update.enabled
    await db.commit()
    await db.refresh(repo)

    logger.info(f"User {current_user.github_username} set repository {repo.full_name} enabled={repo.enabled}")
    return RepositoryOut.model_validate(repo)
