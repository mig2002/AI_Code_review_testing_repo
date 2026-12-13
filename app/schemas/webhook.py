from typing import Optional, Any, Dict
from pydantic import BaseModel, Field


class GitHubUser(BaseModel):
    login: str
    id: Optional[int] = None


class GitHubRepo(BaseModel):
    name: str
    full_name: str
    private: Optional[bool] = False
    html_url: Optional[str] = None
    owner: GitHubUser


class GitHubCommitRef(BaseModel):
    sha: str
    ref: str


class GitHubPullRequest(BaseModel):
    number: int
    title: str
    body: Optional[str] = ""
    state: str
    html_url: str
    diff_url: str
    user: GitHubUser
    head: GitHubCommitRef
    base: GitHubCommitRef


class GitHubWebhookPayload(BaseModel):
    action: str
    number: Optional[int] = None
    pull_request: Optional[GitHubPullRequest] = None
    repository: Optional[GitHubRepo] = None
    sender: Optional[GitHubUser] = None
