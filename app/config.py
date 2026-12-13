from typing import Literal, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # LLM Provider Configuration ("groq" or "huggingface")
    LLM_PROVIDER: Literal["groq", "huggingface"] = "groq"

    # Groq Configuration (Free, fast OpenAI-compatible inference)
    GROQ_API_KEY: str = ""
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "openai/gpt-oss-120b"

    # Hugging Face Configuration (Alternative)
    HF_TOKEN: str = ""
    HUGGINGFACE_API_KEY: str = ""
    HF_BASE_URL: str = "https://router.huggingface.co/v1"
    HF_MODEL: str = "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B"



    # GitHub App Configuration (Production Multi-User)
    GITHUB_APP_ID: str = ""
    GITHUB_PRIVATE_KEY: str = ""  # Full PEM string or read from path
    GITHUB_PRIVATE_KEY_PATH: str = ""
    GITHUB_WEBHOOK_SECRET: str = ""  # Webhook secret for GitHub App
    GITHUB_CLIENT_ID: str = ""  # OAuth Client ID for User Login
    GITHUB_CLIENT_SECRET: str = ""  # OAuth Client Secret for User Login
    GITHUB_APP_SLUG: str = "ai-code-reviewer"

    # Single-user fallback (Backward compatibility for CLI simulator & local tests)
    GITHUB_TOKEN: str = ""
    WEBHOOK_SECRET: str = ""

    # Database Configuration
    DATABASE_URL: str = "sqlite+aiosqlite:///./ai_code_review.db"
    # Sync fallback for Alembic or sync scripts
    SYNC_DATABASE_URL: Optional[str] = None

    # Application Authentication (JWT Sessions for Extension / API)
    JWT_SECRET: str = "default_dev_secret_please_change_in_production_32chars"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRES_MINUTES: int = 1440  # 24 hours

    # Server & CORS Configuration
    SERVER_HOST: str = "0.0.0.0"
    SERVER_PORT: int = 8000
    DEBUG: bool = True
    APP_BASE_URL: str = "http://localhost:8000"
    FRONTEND_URL: str = "http://localhost:3000"

    # Review Engine Tuning & Safeguards
    MIN_INLINE_SEVERITY: Literal["INFO", "MINOR", "MAJOR", "CRITICAL"] = "MINOR"
    MAX_INLINE_COMMENTS: int = 12
    CONFIDENCE_THRESHOLD: float = 0.75
    MAX_DIFF_LINES: int = 5000
    MAX_FILES_PER_REVIEW: int = 40

    # Minimal Database Footprint & Retention
    STORE_DETAILED_ISSUES_IN_DB: bool = False  # Keep DB tiny: detailed suggestions live on GitHub PR comments
    DB_RETENTION_DAYS: int = 14  # Auto-purge reviews older than 14 days to keep DB size minimal


    # File filter extensions & paths to skip
    IGNORED_EXTENSIONS: tuple[str, ...] = (
        ".lock",
        ".min.js",
        ".min.css",
        ".map",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".pdf",
        ".wasm",
        ".tar",
        ".gz",
        ".zip",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".mp4",
        ".mp3",
    )

    IGNORED_PATHS: tuple[str, ...] = (
        "package-lock.json",
        "yarn.lock",
        "poetry.lock",
        "Pipfile.lock",
        "Cargo.lock",
        "pnpm-lock.yaml",
        "composer.lock",
        "dist/",
        "build/",
        ".next/",
        ".nuxt/",
        "node_modules/",
        "vendor/",
        ".git/",
    )

    @property
    def effective_webhook_secret(self) -> str:
        """Returns GITHUB_WEBHOOK_SECRET if configured, otherwise falls back to WEBHOOK_SECRET."""
        return self.GITHUB_WEBHOOK_SECRET or self.WEBHOOK_SECRET

    @property
    def effective_llm_provider(self) -> str:
        """Determines active provider: 'groq' or 'huggingface'."""
        if (self.HF_TOKEN or self.HUGGINGFACE_API_KEY) and self.LLM_PROVIDER == "huggingface":
            return "huggingface"
        return "groq"

    @property
    def effective_llm_api_key(self) -> str:
        if self.effective_llm_provider == "huggingface":
            return self.HF_TOKEN or self.HUGGINGFACE_API_KEY
        return self.GROQ_API_KEY

    @property
    def effective_llm_base_url(self) -> str:
        if self.effective_llm_provider == "huggingface":
            return self.HF_BASE_URL
        return self.GROQ_BASE_URL

    @property
    def effective_llm_model(self) -> str:
        if self.effective_llm_provider == "huggingface":
            return self.HF_MODEL
        return self.GROQ_MODEL

    # Backward compatibility shim
    @property
    def NVIDIA_API_KEY(self) -> str:
        return ""



settings = Settings()

