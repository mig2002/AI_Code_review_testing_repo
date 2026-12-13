import logging
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from rich.logging import RichHandler

from app.config import settings
from app.db.session import init_db
from app.api.auth import router as auth_router
from app.api.repositories import router as repositories_router
from app.api.reviews import router as reviews_router
from app.api.webhooks import router as webhooks_router
from app.api.health import router as health_router
from app.services.diff_parser import DiffParser
from app.services.review_engine import ReviewEngine
from app.schemas.review import ReviewReport

# Configure structured logging
logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(message)s",
    handlers=[RichHandler(rich_tracebacks=True)],
)
logger = logging.getLogger("ai_reviewer")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan handler: initializes database tables and prunes old records on startup."""
    logger.info("Initializing database schema on startup...")
    await init_db()

    # Automatically purge expired records on startup to maintain minimal footprint
    try:
        from app.db.session import AsyncSessionLocal
        from app.workers.review_worker import prune_old_reviews
        async with AsyncSessionLocal() as session:
            await prune_old_reviews(session, settings.DB_RETENTION_DAYS)
    except Exception as e:
        logger.warning(f"Startup database prune skipped: {e}")

    yield
    logger.info("Shutting down AI Code Reviewer service.")



app = FastAPI(
    title="AI Pull Request Code Review Platform",
    description=(
        "Production-ready multi-user AI Code Review platform with GitHub App integration, "
        "Groq 5-level analysis, background workers, and Chrome/Edge browser extension."
    ),
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS configuration supporting browser extensions and web frontends
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"(chrome-extension://.*|moz-extension://.*|http://localhost:\d+|http://127.0.0.1:\d+)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API Routers
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(repositories_router)
app.include_router(reviews_router)
app.include_router(webhooks_router)


@app.get("/")
def root():
    """Service status and OpenAPI reference."""
    return {
        "service": "AI Code Review Platform",
        "version": "2.0.0",
        "status": "online",
        "provider": settings.effective_llm_provider,
        "model": settings.effective_llm_model,
        "docs_url": "/docs",

    }


class DirectReviewRequest(BaseModel):
    title: str = "Test Pull Request"
    description: str = "Direct review test"
    raw_diff: str


@app.post("/api/review-diff", response_model=ReviewReport, tags=["Direct Review"])
def direct_review_diff(req: DirectReviewRequest):
    """Direct API endpoint to review a raw diff without GitHub webhooks (preserved for testing)."""
    files = DiffParser.parse_diff(req.raw_diff)
    if not files:
        raise HTTPException(status_code=400, detail="No reviewable changes found in provided diff.")

    engine = ReviewEngine()
    return engine.review_pull_request(
        pr_title=req.title,
        pr_description=req.description,
        files=files,
    )
