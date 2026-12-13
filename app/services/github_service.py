import logging
from typing import Dict, Any, List, Optional
import httpx
from github import Github, Auth
from app.config import settings
from app.schemas.review import ReviewReport, ReviewVerdict, ReviewSeverity
from app.templates.report_template import ReportTemplate
from app.services.diff_parser import FileDiffContext

logger = logging.getLogger(__name__)


class GitHubService:
    """Service to interact with GitHub API for PR diffs, reviews, and inline comments."""

    def __init__(self, token: Optional[str] = None):
        self.token = token or settings.GITHUB_TOKEN
        self._gh: Optional[Github] = None

    @property
    def client(self) -> Github:
        if self._gh is None:
            if not self.token or self.token == "your_github_token_here":
                raise ValueError(
                    "Missing GITHUB_TOKEN. Please set a valid GitHub Personal Access Token in .env"
                )
            self._gh = Github(auth=Auth.Token(self.token))
        return self._gh

    def get_pr_diff(self, repo_full_name: str, pr_number: int) -> str:
        """Fetch the unified diff of a pull request using raw diff header."""
        url = f"https://api.github.com/repos/{repo_full_name}/pulls/{pr_number}"
        headers = {
            "Accept": "application/vnd.github.v3.diff",
            "User-Agent": "AI-Code-Reviewer",
        }
        if self.token and self.token != "your_github_token_here":
            headers["Authorization"] = f"Bearer {self.token}"

        response = httpx.get(url, headers=headers, follow_redirects=True, timeout=30.0)
        response.raise_for_status()
        return response.text

    def post_pr_review(
        self,
        repo_full_name: str,
        pr_number: int,
        commit_sha: str,
        report: ReviewReport,
        files: List[FileDiffContext],
    ) -> Dict[str, Any]:
        """Post complete review (summary + inline comments with suggestions) to GitHub."""
        summary_markdown = ReportTemplate.generate_summary_markdown(report)

        # Map verdict to GitHub Review Event
        event_map = {
            ReviewVerdict.APPROVE: "APPROVE",
            ReviewVerdict.REQUEST_CHANGES: "REQUEST_CHANGES",
            ReviewVerdict.COMMENT: "COMMENT",
        }
        review_event = event_map.get(report.verdict, "COMMENT")

        # Build inline comments (up to MAX_INLINE_COMMENTS)
        inline_comments = []
        max_inline = settings.MAX_INLINE_COMMENTS

        for issue in report.issues[:max_inline]:
            # Format comment with suggestion block
            comment_body = ReportTemplate.format_inline_comment(issue)
            inline_comments.append(
                {
                    "path": issue.file_path,
                    "line": issue.line_number,
                    "side": "RIGHT",
                    "body": comment_body,
                }
            )

        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AI-Code-Reviewer",
        }

        url = f"https://api.github.com/repos/{repo_full_name}/pulls/{pr_number}/reviews"

        payload = {
            "commit_id": commit_sha,
            "body": summary_markdown,
            "event": review_event,
            "comments": inline_comments,
        }

        logger.info(
            f"Submitting review for {repo_full_name}#{pr_number} with {len(inline_comments)} inline comments..."
        )

        # Attempt to post batched review
        response = httpx.post(url, json=payload, headers=headers, timeout=30.0)

        if response.status_code == 200 or response.status_code == 201:
            logger.info("Successfully posted pull request review with inline comments!")
            return response.json()

        # If GitHub rejects due to line number mismatch in batched comments, fallback to posting summary comment
        logger.warning(
            f"GitHub batched review failed (status {response.status_code}): {response.text}. "
            "Falling back to posting summary review without inline batch..."
        )

        fallback_payload = {
            "commit_id": commit_sha,
            "body": summary_markdown,
            "event": review_event,
        }

        fallback_res = httpx.post(url, json=fallback_payload, headers=headers, timeout=30.0)
        fallback_res.raise_for_status()

        # Post individual inline comments that succeed
        posted_count = 0
        single_comment_url = f"https://api.github.com/repos/{repo_full_name}/pulls/{pr_number}/comments"
        for comment in inline_comments:
            comment_payload = {
                "commit_id": commit_sha,
                "path": comment["path"],
                "line": comment["line"],
                "side": "RIGHT",
                "body": comment["body"],
            }
            try:
                single_res = httpx.post(
                    single_comment_url,
                    json=comment_payload,
                    headers=headers,
                    timeout=15.0,
                )
                if single_res.status_code in (200, 201):
                    posted_count += 1
            except Exception as e:
                logger.debug(f"Could not post individual inline comment for {comment['path']}:{comment['line']}: {e}")

        logger.info(f"Summary review posted. {posted_count}/{len(inline_comments)} inline comments succeeded.")
        return fallback_res.json()
