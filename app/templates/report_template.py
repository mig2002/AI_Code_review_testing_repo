from typing import List
from app.schemas.review import (
    ReviewReport,
    ReviewIssue,
    ReviewSeverity,
    ReviewVerdict,
    ReviewCategory,
)

SEVERITY_BADGES = {
    ReviewSeverity.CRITICAL: "🔴 **CRITICAL**",
    ReviewSeverity.MAJOR: "🟠 **MAJOR**",
    ReviewSeverity.MINOR: "🟡 **MINOR**",
    ReviewSeverity.INFO: "🔵 **INFO**",
}

CATEGORY_ICONS = {
    ReviewCategory.SECRET_LEAK: "🔑 Secret Leak",
    ReviewCategory.SECURITY: "🛡️ Security Vulnerability",
    ReviewCategory.BUG_OR_LOGIC: "🐛 Logic & Correctness",
    ReviewCategory.PERFORMANCE: "⚡ Performance & Scale",
    ReviewCategory.CODE_STYLE: "🎨 Code Quality",
    ReviewCategory.TESTING: "🧪 Test Coverage",
}


class ReportTemplate:
    """Formats review data into rich GitHub Markdown comments."""

    @staticmethod
    def format_risk_badge(risk_score: int) -> str:
        if risk_score >= 70:
            return f"🔴 **High Risk ({risk_score}/100)**"
        elif risk_score >= 35:
            return f"🟡 **Moderate Risk ({risk_score}/100)**"
        else:
            return f"🟢 **Low Risk ({risk_score}/100)**"

    @staticmethod
    def format_verdict_badge(verdict: ReviewVerdict) -> str:
        if verdict == ReviewVerdict.REQUEST_CHANGES:
            return "⛔ **REQUEST CHANGES**"
        elif verdict == ReviewVerdict.APPROVE:
            return "✅ **APPROVED**"
        else:
            return "💬 **COMMENT ONLY**"

    @classmethod
    def generate_summary_markdown(cls, report: ReviewReport) -> str:
        """Generate high-level markdown summary for the Pull Request review body."""
        risk_badge = cls.format_risk_badge(report.risk_score)
        verdict_badge = cls.format_verdict_badge(report.verdict)

        # Count issues by severity
        crit_count = sum(1 for i in report.issues if i.severity == ReviewSeverity.CRITICAL)
        maj_count = sum(1 for i in report.issues if i.severity == ReviewSeverity.MAJOR)
        min_count = sum(1 for i in report.issues if i.severity == ReviewSeverity.MINOR)
        info_count = sum(1 for i in report.issues if i.severity == ReviewSeverity.INFO)

        lines = [
            "## 🤖 AI Code Review Summary",
            "",
            f"> {report.summary}",
            "",
            "| Metric | Assessment |",
            "| :--- | :--- |",
            f"| **Verdict** | {verdict_badge} |",
            f"| **Risk Assessment** | {risk_badge} |",
            f"| **Files Evaluated** | `{report.reviewed_files_count}` modified files |",
            f"| **Total Findings** | `{len(report.issues)}` ({crit_count} Critical, {maj_count} Major, {min_count} Minor, {info_count} Info) |",
            "",
        ]

        if report.key_positives:
            lines.append("### ✨ Highlights & Strengths")
            for pos in report.key_positives:
                lines.append(f"- ✅ {pos}")
            lines.append("")

        if report.issues:
            lines.append("### 🔍 Issues Overview")
            lines.append("| Severity | Category | File | Description |")
            lines.append("| :--- | :--- | :--- | :--- |")
            for issue in report.issues:
                cat_label = CATEGORY_ICONS.get(issue.category, issue.category.value)
                sev_label = SEVERITY_BADGES.get(issue.severity, issue.severity.value)
                lines.append(
                    f"| {sev_label} | {cat_label} | `{issue.file_path}:{issue.line_number}` | {issue.title} |"
                )
            lines.append("")

            # Collapsible Detailed Findings
            lines.append("<details>")
            lines.append("<summary><b>Click to expand full technical breakdown</b></summary>")
            lines.append("")
            for idx, issue in enumerate(report.issues, start=1):
                sev_label = SEVERITY_BADGES.get(issue.severity, issue.severity.value)
                cat_label = CATEGORY_ICONS.get(issue.category, issue.category.value)
                lines.append(f"#### {idx}. {sev_label} - {issue.title}")
                lines.append(f"- **Location:** `{issue.file_path}:{issue.line_number}`")
                lines.append(f"- **Category:** {cat_label}")
                lines.append(f"- **Explanation:** {issue.explanation}")
                if issue.suggested_code:
                    lines.append("- **Suggested Remediation:**")
                    lines.append(f"```suggestion\n{issue.suggested_code}\n```")
                lines.append("---")
            lines.append("</details>")
            lines.append("")

        lines.append("---")
        lines.append(
            "_Automated Review powered by [Groq](https://groq.com) & AI Code Review Engine_"
        )

        return "\n".join(lines)

    @classmethod
    def format_inline_comment(cls, issue: ReviewIssue) -> str:
        """Format an individual inline review comment for a specific line."""
        sev_label = SEVERITY_BADGES.get(issue.severity, issue.severity.value)
        cat_label = CATEGORY_ICONS.get(issue.category, issue.category.value)

        body = [
            f"### {sev_label} — {issue.title}",
            f"**Dimension:** {cat_label}",
            "",
            issue.explanation,
        ]

        if issue.suggested_code:
            body.append("")
            body.append("```suggestion")
            body.append(issue.suggested_code.strip())
            body.append("```")

        return "\n".join(body)
