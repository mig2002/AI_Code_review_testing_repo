# 🤖 Production-Ready Multi-User AI Code Review Platform

A enterprise-ready, multi-user AI Code Review platform powered by **NVIDIA NIM AI Models** (such as `meta/llama-3.2-11b-vision-instruct`, `meta/llama-3.3-70b-instruct`, `deepseek-ai/deepseek-r1`), integrating seamlessly with **GitHub Apps**, **FastAPI**, **PostgreSQL**, an asynchronous background review worker, and a **Chrome / Edge Manifest V3 Browser Extension**.

---

## 🌟 Key Architecture & Capabilities

```mermaid
flowchart TD
    subgraph GitHub ["GitHub Infrastructure"]
        PR[Developer opens / updates PR]
        GH_APP[GitHub App Webhook]
        GH_API[GitHub REST API]
        PR -->|Trigger| GH_APP
    end

    subgraph Client ["Client Layer"]
        EXT[Chrome / Edge Extension]
        POPUP[Popup UI: Repositories & Review Jobs]
        CONTENT[Content Script: PR Status Badges]
        EXT --> POPUP
        EXT --> CONTENT
    end

    subgraph Backend ["FastAPI Core Platform"]
        ROUTER[API Router & HMAC Validator]
        AUTH[OAuth & JWT Auth Service]
        APP_SVC[GitHub App RS256 JWT Token Service]
        WORKER[Async Review Engine Worker]
        DB[(PostgreSQL / SQLite)]
        
        GH_APP -->|HMAC Verified POST| ROUTER
        ROUTER -->|Create ReviewJob| DB
        ROUTER -->|asyncio Task| WORKER
        
        POPUP <-->|JWT Bearer Token| AUTH
        POPUP <-->|Repo Toggle & History| ROUTER
        CONTENT <-->|Poll Job Status| ROUTER
        
        WORKER -->|Fetch Token| APP_SVC
        APP_SVC -->|Exchange App JWT| GH_API
        WORKER -->|Fetch Diff & Post Reviews| GH_API
    end

    subgraph AI ["NVIDIA NIM"]
        NIM[NVIDIA NIM Inference API]
        WORKER <-->|5-Tier Analysis Prompts| NIM
    end
```

### 1. Multi-User & Secure GitHub App Integration
- **Zero Static Tokens:** Uses RS256 JWT signatures and GitHub App installation access tokens that automatically expire after 1 hour.
- **Strict Tenant Isolation:** Each developer only views and toggles repositories they belong to or installed the GitHub App on.
- **Safe Browser Extension:** Manifest V3 extension never receives or stores backend secrets (`NVIDIA_API_KEY`, RSA Private Key, or Database credentials).

### 2. Five-Tier Specialized AI Inspection
1. **Level 1 — Secrets & Leaks:** Scans diffs for leaked API keys, tokens, exposed credentials, private keys.
2. **Level 2 — Security & OWASP:** SQL injection, XSS, SSRF, command injection, path traversal, CSRF.
3. **Level 3 — Logic Defects & Bugs:** Off-by-one errors, null/undefined safety, race conditions, edge cases.
4. **Level 4 — Performance & Scale:** N+1 queries, memory leaks, algorithmic complexity in hot loops.
5. **Level 5 — Clean Code & Testing:** Idiomatic style, maintainability, error handling, missing test coverage.

### 3. Smart Delivery & Idempotency
- **Inline GitHub Suggestions:** Formats remediation directly inside GitHub PR lines using `` ```suggestion `` blocks so developers can apply fixes with one click.
- **Idempotency Guarantee:** Reviews are uniquely keyed by `(repository_id, pr_number, commit_sha)`. Pushing new commits reviews only new code, never duplicating reports.
- **Large Diff Guardrails:** Safeguards against LLM token overflows by capping diff sizes (`MAX_DIFF_LINES = 5000`) and ignoring binary, lock, and minified files.

---

## 📁 System Architecture & Directory Structure

```
AI_Code_review/
├── app/
│   ├── main.py                     # FastAPI application lifecycle, middleware & routes
│   ├── config.py                   # Pydantic v2 configuration & environment settings
│   ├── api/                        # REST & Webhook endpoints
│   │   ├── auth.py                 # GitHub OAuth flow, Dev login & /api/me
│   │   ├── webhooks.py             # GitHub Webhook handler (HMAC-SHA256 verified)
│   │   ├── repositories.py         # Per-user repository listings & toggle switches
│   │   ├── reviews.py              # Review jobs status, issues & retry triggers
│   │   └── health.py               # Platform health check endpoint
│   ├── db/                         # Database layer (SQLAlchemy Async + Alembic)
│   │   ├── models.py               # User, GitHubInstallation, Repository, ReviewJob, Review
│   │   └── session.py              # Async engine (PostgreSQL asyncpg / SQLite aiosqlite)
│   ├── schemas/                    # Pydantic validation schemas
│   │   ├── auth.py                 # Token & User schemas
│   │   ├── repository.py           # Repository settings & toggle schemas
│   │   ├── review.py               # Review, Issue, and Severity schemas
│   │   └── webhook.py              # GitHub webhook event models
│   ├── services/                   # Business logic & external clients
│   │   ├── github_app.py           # RS256 JWT generator & Installation token cache
│   │   ├── auth_service.py         # OAuth code exchange & HS256 JWT issuer
│   │   ├── diff_parser.py          # Unified diff parser & line number mapper
│   │   ├── nvidia_client.py        # NVIDIA NIM API client (OpenAI-compatible)
│   │   ├── review_engine.py        # 5-tier prompt orchestrator & confidence filter
│   │   └── github_service.py       # GitHub REST client for reviews & inline comments
│   ├── templates/
│   │   └── report_template.py      # Rich GitHub Markdown generator with summary badges
│   └── workers/
│       └── review_worker.py        # Background review pipeline worker
├── extension/                      # Chrome & Edge Manifest V3 Extension
│   ├── manifest.json               # Manifest V3 specification
│   ├── assets/                     # Extension branding icons (16px, 48px, 128px)
│   ├── background/
│   │   └── service-worker.js       # Background message router & token storage
│   ├── content/
│   │   ├── github-content.js       # Injects AI Review status badges on GitHub PR pages
│   │   └── content.css             # Badge and modal styling
│   ├── popup/
│   │   ├── popup.html              # Modern dark-theme popup dashboard
│   │   ├── popup.css               # Glassmorphic UI styles
│   │   └── popup.js                # Auth, repo toggle switches & review monitoring
│   └── api/
│       └── client.js               # Extension HTTP API client
├── scripts/
│   ├── test_nvidia_connection.py   # Verify NVIDIA NIM credentials & latency
│   └── simulate_pr_review.py       # Standalone CLI simulator for local diffs / PRs
├── tests/                          # 100% Passing Unit & Integration Tests
│   ├── test_diff_parser.py         # Diff parser & line mapping tests
│   ├── test_github_app.py          # RS256 JWT & token caching tests
│   ├── test_auth.py                # OAuth & JWT authentication tests
│   ├── test_webhooks.py            # Webhook HMAC verification & idempotency tests
│   └── test_review_worker.py       # Review worker execution & issue persistence tests
├── Dockerfile                      # Production container image (Python 3.12-slim)
├── docker-compose.yml              # Multi-container orchestration (FastAPI + PostgreSQL 16)
├── requirements.txt                # Production dependencies
├── .env.example                    # Comprehensive configuration template
└── README.md
```

---

## 🛠️ Step-by-Step GitHub App Setup

To run in multi-user production mode with real GitHub repositories, configure a GitHub App:

### 1. Register GitHub App on GitHub
1. Navigate to **GitHub Settings** > **Developer settings** > **GitHub Apps** > **New GitHub App**.
2. **GitHub App name:** `AI Code Review Assistant` (or unique name).
3. **Homepage URL:** `https://yourdomain.com` (or your ngrok URL).
4. **Callback URL:** `https://yourdomain.com/api/auth/github/callback` (or `http://localhost:8000/api/auth/github/callback`).
5. **Webhook URL:** `https://yourdomain.com/webhooks/github` (or `https://<ngrok-id>.ngrok-free.app/webhooks/github`).
6. **Webhook secret:** Generate a strong secret passphrase and save it as `GITHUB_WEBHOOK_SECRET` in `.env`.

### 2. Permissions Required
Under **Permissions & events**:
- **Repository permissions:**
  - `Contents`: **Read-only** (to read files and diffs)
  - `Pull requests`: **Read and write** (to post reviews and comments)
  - `Metadata`: **Read-only** (mandatory for all apps)
- **Subscribe to events:**
  - Check **Pull request**
  - Check **Installation** and **Installation target**

### 3. Generate Private Key
1. In your GitHub App's settings, scroll to **Private keys** and click **Generate a private key**.
2. Save the downloaded `.pem` file inside your project directory as `github_private_key.pem` (it is automatically ignored by `.gitignore`).
3. Note your **App ID**, **Client ID**, and generate a **Client Secret**.

---

## 🚀 Running the Platform

### Option A: Using Docker Compose (Recommended for Production)

1. **Configure Environment:**
   ```bash
   cp .env.example .env
   # Add your NVIDIA_API_KEY, GITHUB_APP_ID, and GITHUB_WEBHOOK_SECRET
   ```

2. **Start Services (FastAPI + PostgreSQL 16):**
   ```bash
   docker compose up --build -d
   ```

3. **Check Service Logs:**
   ```bash
   docker compose logs -f backend
   ```
   The backend will be running at `http://localhost:8000`.

---

### Option B: Local Python Development

1. **Activate Virtual Environment:**
   ```powershell
   # Windows PowerShell
   .venv\Scripts\Activate.ps1
   ```

2. **Install Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Start Local FastAPI Server:**
   ```bash
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
   Interactive Swagger documentation is available at `http://localhost:8000/docs`.

4. **Expose Webhook Port with ngrok (for Webhooks):**
   ```bash
   ngrok http 8000
   ```
   Copy the HTTPS URL generated by ngrok and update your GitHub App's Webhook URL:
   `https://<your-subdomain>.ngrok-free.app/webhooks/github`

---

## 🧩 Installing the Browser Extension (Chrome / Edge)

The Manifest V3 extension allows developers to manage repository settings, review PR status badges, and monitor reviews in real time.

1. Open your browser:
   - **Google Chrome:** Go to `chrome://extensions`
   - **Microsoft Edge:** Go to `edge://extensions`
2. Toggle **Developer mode** on (top-right switch).
3. Click **Load unpacked** (top-left button).
4. Select the `extension/` directory inside this repository (`AI_Code_review/extension`).
5. Pin the **AI Code Review** icon to your browser toolbar!
6. Click the extension icon:
   - For local development, click **Developer Sign-in** to instantly authenticate without setting up OAuth.
   - Toggle repository reviews on or off with the switch.
   - Browse to any GitHub Pull Request (e.g. `github.com/{owner}/{repo}/pull/{number}`) to see the real-time AI review status badge injected into the page!

---

## 💻 CLI Simulation (Offline & Single-User Review)

You can run automated reviews on local code diffs or GitHub PRs directly from your terminal without webhooks:

```bash
# 1. Run simulation on built-in vulnerable test diff (SQLi, secrets, edge cases):
python scripts/simulate_pr_review.py --demo

# 2. Review any public GitHub PR using your PAT:
python scripts/simulate_pr_review.py --repo octocat/Hello-World --pr 1

# 3. Review a local git diff file:
git diff main..feature > changes.diff
python scripts/simulate_pr_review.py --file changes.diff
```

---

## 🧪 Running the Test Suite

The test suite covers diff parsing, RS256 token signing, OAuth authentication, webhook HMAC verification, and background worker idempotency:

```bash
python -m unittest discover tests -v
```

All 15 integration and unit tests execute in isolated SQLite test sessions with greenlet asyncio support:
```
test_file_filtering (test_diff_parser.TestDiffParser) ... ok
test_diff_parsing (test_diff_parser.TestDiffParser) ... ok
test_closest_diff_line (test_diff_parser.TestDiffParser) ... ok
test_create_and_verify_jwt (test_auth.TestAuthService) ... ok
test_dev_login (test_auth.TestAuthService) ... ok
test_me_endpoint_requires_auth (test_auth.TestAuthService) ... ok
test_generate_app_jwt (test_github_app.TestGitHubAppService) ... ok
test_get_installation_token_cached (test_github_app.TestGitHubAppService) ... ok
test_missing_credentials_raise_value_error (test_github_app.TestGitHubAppService) ... ok
test_ping_event (test_webhooks.TestWebhooksAndIdempotency) ... ok
test_pull_request_webhook_and_idempotency (test_webhooks.TestWebhooksAndIdempotency) ... ok
test_signature_verification (test_webhooks.TestWebhooksAndIdempotency) ... ok
test_safeguard_large_diff_skipped (test_review_worker.TestReviewWorker) ... ok
test_worker_handles_missing_token_gracefully (test_review_worker.TestReviewWorker) ... ok
test_worker_runs_review_and_persists_issues (test_review_worker.TestReviewWorker) ... ok

----------------------------------------------------------------------
Ran 15 tests in 23.557s

OK
```

---

## 📡 REST API Reference

| Endpoint | Method | Auth | Description |
| :--- | :---: | :---: | :--- |
| `/api/health` | `GET` | Public | System status, database connectivity, and active AI model. |
| `/webhooks/github` | `POST` | HMAC-SHA256 | Receives GitHub App events (`pull_request`, `installation`). Responds in < 50ms. |
| `/api/auth/github` | `GET` | Public | Initiates GitHub OAuth authorization flow. |
| `/api/auth/github/callback` | `GET` | Public | Exchanges GitHub OAuth code for application JWT. |
| `/api/auth/dev-login` | `POST` | Public | Instant developer login for local development and extension testing. |
| `/api/auth/me` | `GET` | Bearer JWT | Returns current authenticated user profile. |
| `/api/repositories` | `GET` | Bearer JWT | Lists all repositories installed for the authenticated user. |
| `/api/repositories/{id}` | `PATCH` | Bearer JWT | Toggle AI code review `enabled` status for a repository. |
| `/api/reviews/pr-status` | `GET` | Bearer JWT | Query latest review job state for a specific PR (`PENDING`, `IN_PROGRESS`, `COMPLETED`, `FAILED`). |
| `/api/reviews/history` | `GET` | Bearer JWT | Paginated list of completed reviews and risk scores for the user. |
| `/api/reviews/{id}` | `GET` | Bearer JWT | Detailed review report with summary, verdict, and detected issues. |
| `/api/reviews/jobs/{id}/retry`| `POST` | Bearer JWT | Re-queues a failed review job. |
| `/api/reviews/direct` | `POST` | Public / PAT | Synchronous direct review endpoint for CI/CD pipelines. |

---

## 🔒 Security Best Practices
- **HMAC Signatures:** All incoming webhook payloads are verified in constant time (`hmac.compare_digest`).
- **Secret Isolation:** API keys, database credentials, and RSA keys are never exposed to browser extensions or web clients.
- **Diff Sanitation:** Secret scans run prior to code analysis to identify leaked credentials within PR diffs.
- **Fail-Safe Worker:** Background workers update job statuses to `FAILED` with sanitized error messages if rate limits or network issues occur.
