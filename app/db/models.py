from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    Float,
    Text,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship, Mapped, mapped_column
from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    """User account authenticated via GitHub OAuth."""
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    github_user_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    github_username: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    installations: Mapped[List["GitHubInstallation"]] = relationship("GitHubInstallation", back_populates="user")


class GitHubInstallation(Base):
    """A GitHub App installation representing an organization or user account."""
    __tablename__ = "github_installations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    installation_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    github_account_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    github_account_login: Mapped[str] = mapped_column(String(255), nullable=False)
    account_type: Mapped[str] = mapped_column(String(50), default="User")  # "User" or "Organization"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    user: Mapped[Optional["User"]] = relationship("User", back_populates="installations")
    repositories: Mapped[List["Repository"]] = relationship("Repository", back_populates="installation", cascade="all, delete-orphan")


class Repository(Base):
    """A GitHub repository synchronized from an App installation."""
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    installation_id: Mapped[int] = mapped_column(Integer, ForeignKey("github_installations.id", ondelete="CASCADE"), nullable=False)
    github_repo_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(510), index=True, nullable=False)  # "owner/name"
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)  # If false, reviews are paused
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    installation: Mapped["GitHubInstallation"] = relationship("GitHubInstallation", back_populates="repositories")
    review_jobs: Mapped[List["ReviewJob"]] = relationship("ReviewJob", back_populates="repository", cascade="all, delete-orphan")
    reviews: Mapped[List["Review"]] = relationship("Review", back_populates="repository", cascade="all, delete-orphan")


class ReviewJob(Base):
    """A background review job triggered by a pull_request webhook."""
    __tablename__ = "review_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    repository_id: Mapped[int] = mapped_column(Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(100), nullable=False)
    github_delivery_id: Mapped[Optional[str]] = mapped_column(String(100), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="QUEUED", index=True)  # QUEUED, RUNNING, COMPLETED, FAILED
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    repository: Mapped["Repository"] = relationship("Repository", back_populates="review_jobs")
    review: Mapped[Optional["Review"]] = relationship("Review", back_populates="review_job", uselist=False)

    __table_args__ = (
        # Idempotency constraint: avoid duplicate reviews for the same commit in a PR
        UniqueConstraint("repository_id", "pr_number", "commit_sha", name="uq_repo_pr_commit"),
    )


class Review(Base):
    """The completed AI code review report for a pull request."""
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    review_job_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("review_jobs.id", ondelete="SET NULL"), nullable=True)
    repository_id: Mapped[int] = mapped_column(Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(100), nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    verdict: Mapped[str] = mapped_column(String(50), default="COMMENT")  # APPROVE, COMMENT, REQUEST_CHANGES
    summary: Mapped[str] = mapped_column(String(500), default="")
    issues_count: Mapped[int] = mapped_column(Integer, default=0)
    github_review_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    repository: Mapped["Repository"] = relationship("Repository", back_populates="reviews")
    review_job: Mapped[Optional["ReviewJob"]] = relationship("ReviewJob", back_populates="review")
    issues: Mapped[List["ReviewIssue"]] = relationship("ReviewIssue", back_populates="review", cascade="all, delete-orphan")


class ReviewIssue(Base):
    """An individual finding identified in a code review."""
    __tablename__ = "review_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    review_id: Mapped[int] = mapped_column(Integer, ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False)
    level: Mapped[str] = mapped_column(String(50), default="L3_LOGIC")  # L1_SECRETS, L2_SECURITY, L3_LOGIC, etc.
    severity: Mapped[str] = mapped_column(String(50), default="MINOR")  # CRITICAL, MAJOR, MINOR, INFO
    confidence: Mapped[float] = mapped_column(Float, default=0.85)
    file_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    review: Mapped["Review"] = relationship("Review", back_populates="issues")
