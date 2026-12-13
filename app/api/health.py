from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_db

router = APIRouter(tags=["Health"])


@router.get("/api/health")
@router.get("/health")
def health():
    """Basic health check endpoint."""
    return {"status": "ok"}


@router.get("/api/health/dependencies")
async def health_dependencies(db: AsyncSession = Depends(get_db)):
    """Detailed health check for all core platform dependencies."""
    db_ok = False
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    app_ok = bool(settings.GITHUB_APP_ID and (settings.GITHUB_PRIVATE_KEY or settings.GITHUB_PRIVATE_KEY_PATH))
    llm_ok = bool(settings.effective_llm_api_key and "your_" not in settings.effective_llm_api_key)

    all_ok = db_ok and (app_ok or bool(settings.GITHUB_TOKEN)) and llm_ok

    return {
        "status": "healthy" if all_ok else "degraded",
        "database": "connected" if db_ok else "disconnected",
        "github_app_configured": app_ok,
        "github_pat_fallback": bool(settings.GITHUB_TOKEN),
        "llm_provider": settings.effective_llm_provider,
        "llm_configured": llm_ok,
        "llm_model": settings.effective_llm_model,
    }

