import sys
import os
import argparse

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.markdown import Markdown

from app.config import settings
from app.services.diff_parser import DiffParser
from app.services.review_engine import ReviewEngine
from app.services.github_service import GitHubService
from app.templates.report_template import ReportTemplate

console = Console()

SAMPLE_VULNERABLE_DIFF = """diff --git a/app/routes/user.py b/app/routes/user.py
new file mode 100644
index 0000000..8b13789
--- /dev/null
+++ b/app/routes/user.py
@@ -0,0 +1,27 @@
+import sqlite3
+from flask import Flask, request, jsonify
+
+app = Flask(__name__)
+
+# Hardcoded secret key for demo
+STRIPE_API_KEY = "sk_live_REDACTED_EXAMPLE"
+
+@app.route("/user/search", methods=["GET"])
+def search_user():
+    username = request.args.get("username", "")
+    conn = sqlite3.connect("database.db")
+    cursor = conn.cursor()
+    
+    # Direct string formatting - SQL Injection!
+    query = f"SELECT id, username, email FROM users WHERE username = '{username}'"
+    cursor.execute(query)
+    rows = cursor.fetchall()
+    
+    # Potential IndexError if rows is empty
+    first_user = rows[0]
+    
+    return jsonify({"first_user": first_user, "total": len(rows)})
+
+def format_greeting(name: str) -> str:
+    \"\"\"Clean helper function with proper typing and docstring.\"\"\"
+    return f"Hello, {name.strip().title()}!"
"""


def main():
    parser = argparse.ArgumentParser(description="Simulate an AI Code Review locally")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run simulation with built-in vulnerable code diff",
    )
    parser.add_argument(
        "--repo",
        type=str,
        help="GitHub repository (e.g. 'octocat/Hello-World')",
    )
    parser.add_argument(
        "--pr",
        type=int,
        help="Pull request number to review",
    )
    parser.add_argument(
        "--diff-file",
        type=str,
        help="Path to a local .diff or .patch file",
    )
    parser.add_argument(
        "--post",
        action="store_true",
        help="Post the generated review comment directly to the GitHub PR",
    )

    args = parser.parse_args()

    console.print(
        Panel.fit(
            "[bold cyan]AI Code Review Simulator[/bold cyan]\n"
            f"Provider: [bold magenta]{settings.effective_llm_provider.upper()}[/bold magenta] | Model: [bold green]{settings.effective_llm_model}[/bold green]",
            border_style="cyan",
        )
    )

    pr_title = "Demo Pull Request: User search feature"
    pr_description = "Adds user search endpoint and greeting utility."
    raw_diff = ""

    if args.repo and args.pr:
        console.print(f"[dim]Fetching PR #{args.pr} from GitHub repo [bold]{args.repo}[/bold]...[/dim]")
        gh = GitHubService()
        raw_diff = gh.get_pr_diff(args.repo, args.pr)
        pr_title = f"{args.repo} #{args.pr}"
        pr_description = "Imported from GitHub PR"
    elif args.diff_file:
        console.print(f"[dim]Reading local diff file: {args.diff_file}...[/dim]")
        with open(args.diff_file, "r", encoding="utf-8") as f:
            raw_diff = f.read()
        pr_title = f"Local Diff: {os.path.basename(args.diff_file)}"
    else:
        console.print("[dim]Using built-in demo diff containing intentional test vulnerabilities...[/dim]")
        raw_diff = SAMPLE_VULNERABLE_DIFF

    # 1. Parse Diff
    files = DiffParser.parse_diff(raw_diff)
    console.print(f"[green]✔[/green] Parsed [bold]{len(files)}[/bold] reviewable files from diff.\n")

    for f in files:
        console.print(f"  • [bold]{f.path}[/bold] ({len(f.added_line_numbers)} lines added/modified)")

    # 2. Check LLM credentials
    if not settings.effective_llm_api_key or "your_" in settings.effective_llm_api_key:
        console.print(
            f"\n[bold yellow]⚠️ Cannot run review: API key for {settings.effective_llm_provider.upper()} is not configured in .env[/bold yellow]\n"
            "Please configure your API key in [bold].env[/bold] and run again:\n"
            "[bold cyan].venv\\Scripts\\python.exe scripts\\simulate_pr_review.py --demo[/bold cyan]\n"
        )
        return

    # 3. Execute Review
    console.print(f"\n[bold yellow]⚡ Running multi-level AI analysis via {settings.effective_llm_provider.upper()}...[/bold yellow]")
    engine = ReviewEngine()
    report = engine.review_pull_request(
        pr_title=pr_title,
        pr_description=pr_description,
        files=files,
    )

    # 4. Display Results
    console.print("\n" + "=" * 60 + "\n")
    console.print(Panel(f"[bold]Verdict:[/bold] {report.verdict.value}  |  [bold]Risk Score:[/bold] {report.risk_score}/100", title="Review Verdict"))
    console.print(f"[bold cyan]Summary:[/bold cyan] {report.summary}\n")

    if report.issues:
        table = Table(title="Detected Code Issues", show_header=True, header_style="bold magenta")
        table.add_column("Severity")
        table.add_column("Category")
        table.add_column("Location")
        table.add_column("Issue Title")

        for issue in report.issues:
            table.add_row(
                issue.severity.value,
                issue.category.value,
                f"{issue.file_path}:{issue.line_number}",
                issue.title,
            )
        console.print(table)

    console.print("\n[bold green]Preview of Generated GitHub Markdown Report:[/bold green]\n")
    md_output = ReportTemplate.generate_summary_markdown(report)
    console.print(Markdown(md_output))

    if args.post:
        if not args.repo or not args.pr:
            console.print("\n[yellow]⚠️ Cannot post: Please specify both --repo and --pr to publish to GitHub.[/yellow]")
        else:
            console.print(f"\n[bold green]Publishing review directly to GitHub PR {args.repo}#{args.pr}...[/bold green]")
            repo_obj = gh.client.get_repo(args.repo)
            pr_obj = repo_obj.get_pull(args.pr)
            res = gh.post_pr_review(
                repo_full_name=args.repo,
                pr_number=args.pr,
                commit_sha=pr_obj.head.sha,
                report=report,
                files=files,
            )
            console.print(f"[bold green]✔ Review published successfully! Check PR at {pr_obj.html_url}[/bold green]")


if __name__ == "__main__":
    main()
