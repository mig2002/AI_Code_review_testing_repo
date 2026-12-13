import json
import logging
from typing import List, Dict, Any, Optional
from app.config import settings
from app.schemas.review import (
    ReviewReport,
    ReviewIssue,
    ReviewSeverity,
    ReviewCategory,
    ReviewVerdict,
)
from app.services.diff_parser import FileDiffContext
from app.services.nvidia_client import GroqClient, NvidiaClient

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an elite Staff Software Engineer and Principal Security Architect conducting an automated Pull Request Code Review.

Your task is to analyze the provided Pull Request metadata and annotated file diffs across 5 critical review dimensions:
1. SECRETS & LEAKS (Level 1): Hardcoded credentials, private tokens, exposed API keys, secret configs.
2. SECURITY & OWASP (Level 2): SQL injection, XSS, command execution, path traversal, SSRF, insecure auth/cryptography.
3. LOGIC & BUGS (Level 3): Off-by-one errors, null/undefined safety, race conditions, unhandled exceptions, incorrect conditionals.
4. PERFORMANCE (Level 4): N+1 database queries, inefficient algorithms (O(N^2) loops), memory leaks, unbounded collections.
5. QUALITY & TESTS (Level 5): Idiomatic best practices, clean code, maintainability, missing tests for complex logic.

CRITICAL RULES:
- Focus on the CHANGED / ADDED lines (marked with + and target line numbers [line_no]).
- Only report real, high-value, actionable issues. Avoid trivial stylistic nitpicks (like indentation or subjective naming) unless they violate fundamental conventions.
- Each issue MUST reference the exact target file path and a valid target line number shown in brackets [line_no].
- When possible, provide a precise `suggested_code` snippet that can be directly applied to fix the issue.
- Calculate an overall `risk_score` from 0 (completely safe/pristine) to 100 (critical security flaw or fatal bug).
- Assign an overall `verdict`: "APPROVE" (if safe/clean), "COMMENT" (minor improvements suggested), or "REQUEST_CHANGES" (critical/major bugs or security issues found).

You MUST respond strictly with a valid JSON object matching this schema:
{
  "summary": "Concise 2-4 sentence overview of the PR changes and potential impact",
  "risk_score": 35,
  "verdict": "COMMENT",
  "key_positives": [
    "Clean separation of concerns in service layer",
    "Comprehensive unit tests added for new edge cases"
  ],
  "issues": [
    {
      "file_path": "path/to/file.py",
      "line_number": 42,
      "category": "SECURITY",
      "severity": "CRITICAL",
      "title": "Direct SQL formatting introduces SQL Injection risk",
      "explanation": "User-supplied parameter 'query' is concatenated directly into SQL string without parameterization.",
      "suggested_code": "cursor.execute(\\"SELECT * FROM users WHERE name = %s\\", (user_name,))",
      "confidence": 0.95
    }
  ]
}
"""


class ReviewEngine:
    """Orchestrates multi-level AI reviews across pull request diffs."""

    def __init__(self, nvidia_client: Optional[GroqClient] = None):
        self.nvidia_client = nvidia_client or GroqClient()
        self.client = self.nvidia_client

    def review_pull_request(
        self,
        pr_title: str,
        pr_description: str,
        files: List[FileDiffContext],
    ) -> ReviewReport:
        """Analyze a list of modified files in a PR and return a structured ReviewReport."""
        if not files:
            return ReviewReport(
                summary="No reviewable code changes detected in this pull request (only ignored or non-code files).",
                risk_score=0,
                verdict=ReviewVerdict.APPROVE,
                key_positives=["Diff contains no executable code modifications."],
                issues=[],
                reviewed_files_count=0,
            )

        # Prepare diff prompt with global token-safe budget for rate-limited providers like Groq
        is_groq = getattr(self.nvidia_client, "provider", "") == "groq"
        max_total_chars = 14000 if is_groq else 100000

        diff_sections = []
        current_chars = 0

        for file_ctx in files:
            if current_chars >= max_total_chars:
                remaining_files = len(files) - len(diff_sections)
                diff_sections.append(
                    f"\n... [{remaining_files} remaining files omitted from AI prompt to stay within model token budget] ..."
                )
                break

            annotated_diff = file_ctx.get_annotated_diff()
            remaining_budget = max_total_chars - current_chars
            if len(annotated_diff) > remaining_budget:
                annotated_diff = (
                    annotated_diff[:remaining_budget]
                    + "\n... [Diff truncated to stay within model token limits] ..."
                )

            section = f"### File: {file_ctx.path} ({'New' if file_ctx.is_added else 'Modified'})\n```diff\n{annotated_diff}\n```"
            diff_sections.append(section)
            current_chars += len(section)

        combined_diffs = "\n\n".join(diff_sections)

        user_prompt = f"""## Pull Request Information
**Title:** {pr_title}
**Description:**
{pr_description or "No description provided."}

## Changed Files & Annotated Diffs
{combined_diffs}

Analyze the changes across all 5 levels and output the JSON review report.
"""

        logger.info(f"Submitting review prompt to Groq ({self.nvidia_client.model}) for {len(files)} files...")
        response_json = self.nvidia_client.complete_json(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.15,
        )

        return self._post_process_report(response_json, files)

    def _post_process_report(
        self,
        raw_data: Dict[str, Any],
        files: List[FileDiffContext],
    ) -> ReviewReport:
        """Validate, snap line numbers, and filter issues by confidence and severity."""
        file_map: Dict[str, FileDiffContext] = {f.path: f for f in files}

        raw_issues = raw_data.get("issues", [])
        validated_issues: List[ReviewIssue] = []

        # Severity sort order
        severity_order = {
            ReviewSeverity.CRITICAL: 4,
            ReviewSeverity.MAJOR: 3,
            ReviewSeverity.MINOR: 2,
            ReviewSeverity.INFO: 1,
        }

        min_severity_level = severity_order.get(
            ReviewSeverity(settings.MIN_INLINE_SEVERITY), 2
        )

        for item in raw_issues:
            try:
                file_path = item.get("file_path", "")
                line_no = int(item.get("line_number", 1))
                confidence = float(item.get("confidence", 0.8))

                # Check confidence threshold
                if confidence < settings.CONFIDENCE_THRESHOLD:
                    logger.debug(f"Skipping issue '{item.get('title')}' due to low confidence ({confidence})")
                    continue

                # Parse severity & category safely
                try:
                    severity = ReviewSeverity(item.get("severity", "MINOR").upper())
                except ValueError:
                    severity = ReviewSeverity.MINOR

                try:
                    category = ReviewCategory(item.get("category", "BUG_OR_LOGIC").upper())
                except ValueError:
                    category = ReviewCategory.BUG_OR_LOGIC

                # Validate line number against actual diff
                file_ctx = file_map.get(file_path)
                if file_ctx:
                    if not file_ctx.is_line_in_diff(line_no):
                        # Snap to closest modified line in the file
                        line_no = file_ctx.get_closest_diff_line(line_no)
                else:
                    # File not in review list, skip or ignore
                    logger.warning(f"Reported issue in unknown file {file_path}, skipping.")
                    continue

                issue = ReviewIssue(
                    file_path=file_path,
                    line_number=line_no,
                    category=category,
                    severity=severity,
                    title=item.get("title", "Code Issue"),
                    explanation=item.get("explanation", ""),
                    suggested_code=item.get("suggested_code"),
                    confidence=confidence,
                )
                validated_issues.append(issue)

            except Exception as e:
                logger.error(f"Error parsing issue item {item}: {e}")

        # Sort by severity descending (CRITICAL first)
        validated_issues.sort(
            key=lambda x: severity_order.get(x.severity, 0),
            reverse=True,
        )

        # Parse verdict safely
        verdict_str = raw_data.get("verdict", "COMMENT").upper()
        try:
            verdict = ReviewVerdict(verdict_str)
        except ValueError:
            verdict = ReviewVerdict.COMMENT

        # Escalate verdict to REQUEST_CHANGES if any CRITICAL or multiple MAJOR issues exist
        has_critical = any(i.severity == ReviewSeverity.CRITICAL for i in validated_issues)
        major_count = sum(1 for i in validated_issues if i.severity == ReviewSeverity.MAJOR)
        if has_critical or major_count >= 2:
            verdict = ReviewVerdict.REQUEST_CHANGES

        risk_score = int(raw_data.get("risk_score", 30))
        # Ensure risk score matches findings
        if has_critical:
            risk_score = max(risk_score, 80)
        elif major_count > 0:
            risk_score = max(risk_score, 50)

        return ReviewReport(
            summary=raw_data.get("summary", "Review completed."),
            risk_score=min(100, max(0, risk_score)),
            verdict=verdict,
            key_positives=raw_data.get("key_positives", []),
            issues=validated_issues,
            reviewed_files_count=len(files),
        )
