from enum import Enum
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel, Field


class ReviewSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    MAJOR = "MAJOR"
    MINOR = "MINOR"
    INFO = "INFO"


class ReviewCategory(str, Enum):
    SECRET_LEAK = "SECRET_LEAK"
    SECURITY = "SECURITY"
    BUG_OR_LOGIC = "BUG_OR_LOGIC"
    PERFORMANCE = "PERFORMANCE"
    CODE_STYLE = "CODE_STYLE"
    TESTING = "TESTING"


class ReviewVerdict(str, Enum):
    APPROVE = "APPROVE"
    COMMENT = "COMMENT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


class ReviewIssue(BaseModel):
    """An individual issue or suggestion identified in the pull request."""

    file_path: str = Field(description="Relative path of the file containing the issue")
    line_number: int = Field(
        description="The line number in the target/new file where the issue occurs"
    )
    category: ReviewCategory = Field(
        description="Category of the finding (SECURITY, BUG_OR_LOGIC, etc.)"
    )
    severity: ReviewSeverity = Field(
        description="Severity level: CRITICAL, MAJOR, MINOR, or INFO"
    )
    title: str = Field(description="Short, concise summary of the issue (under 80 chars)")
    explanation: str = Field(
        description="Technical explanation of the defect, why it matters, and how to fix it"
    )
    suggested_code: Optional[str] = Field(
        default=None,
        description="Replacement code block if an inline suggestion can fix it directly",
    )
    confidence: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        description="Confidence score between 0.0 and 1.0",
    )


class ReviewReport(BaseModel):
    """Aggregated review findings and executive verdict for a Pull Request."""

    summary: str = Field(description="High-level overview of the PR's purpose and impact")
    risk_score: int = Field(
        ge=0,
        le=100,
        description="0 (Safe/Clean) to 100 (Extremely Risky/High Vulnerability)",
    )
    verdict: ReviewVerdict = Field(
        description="Recommended GitHub review state: APPROVE, COMMENT, or REQUEST_CHANGES"
    )
    key_positives: List[str] = Field(
        default_factory=list,
        description="Positive aspects of the PR (good patterns, clean tests, good structure)",
    )
    issues: List[ReviewIssue] = Field(
        default_factory=list,
        description="List of detected issues and suggestions across all files",
    )
    reviewed_files_count: int = Field(
        default=0,
        description="Number of changed files analyzed",
    )


class ReviewIssueOut(BaseModel):
    """Database-backed review issue response schema."""
    id: int
    review_id: int
    level: str
    severity: str
    confidence: float
    file_path: str
    line_number: int
    title: str
    description: str
    suggestion: Optional[str] = None
    created_at: datetime


class ReviewOut(BaseModel):
    """Database-backed summary review response schema."""
    id: int
    review_job_id: Optional[int] = None
    repository_id: int
    repository_full_name: Optional[str] = None
    pr_number: int
    commit_sha: str
    risk_score: int
    verdict: str
    summary: str
    github_review_id: Optional[str] = None
    created_at: datetime
    issues_count: int = 0


class ReviewDetailOut(ReviewOut):
    """Full review with nested issues."""
    issues: List[ReviewIssueOut] = []


class ReviewJobOut(BaseModel):
    """Background review job status schema."""
    id: int
    repository_id: int
    repository_full_name: Optional[str] = None
    pr_number: int
    commit_sha: str
    status: str
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime

