# AI GitHub Issue Agent

A review-first software engineering application that connects to an authorized repository, prioritizes open bug issues, locates bounded relevant source files, proposes an AI-assisted fix, validates exact edits, and opens a **draft** pull request on a separate branch only after an operator approves the immutable patch.

## Try the complete local demo (no credentials)

Python 3.12+:

```shell
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell: `$env:DEMO_MODE="1"; python app.py`  
macOS/Linux: `DEMO_MODE=1 python app.py`

Open http://127.0.0.1:8000, enter the demo, connect `demo/inventory-api`, select issue **#42**, authorize synthetic analysis, inspect the exact diff and validation details, and simulate a draft PR. The sample issue reports a division-by-zero in an inventory average. A guard plus regression test is proposed. The demo never makes network calls or opens a GitHub PR.

Docker: copy `.env.example` to `.env`, then `docker compose up --build`. This launches the web and worker services. The demo queues are processed inline to make the walk-through instant. Docker image/Compose configuration is provided; run Docker smoke tests in your own environment (Docker runtime was not available in the build environment).

## Live mode: connected repository

Use a disposable test repository you own first. Create a fine-grained GitHub token limited to that exact repository. Required scopes: Metadata/read, Issues/read, Contents/read-write, Pull requests/read-write. Short-lived GitHub App installation tokens work too, but this version does not mint/rotate app tokens or implement the OAuth installation flow. Configure a secret manager and rotate tokens outside the application; never paste tokens into a browser form, commit them, or put them in an issue.

Generate a local operator password hash and server session key:

```shell
python -c "from werkzeug.security import generate_password_hash; import getpass; print(generate_password_hash(getpass.getpass('Password: ')))"
python -c "import secrets; print(secrets.token_hex(32))"
```

Set `DEMO_MODE=0`, `OPERATOR_PASSWORD_HASH`, `SECRET_KEY` (32+ chars), `GITHUB_TOKEN`, `GITHUB_ALLOWED_REPOS=owner/repo` (comma-separated exact repo names), `OPENAI_API_KEY`, and `OPENAI_MODEL` (a Responses API model supporting strict JSON schemas). Use a secret manager instead of a production plaintext .env. If Compose reads a password hash containing dollar signs, quote it appropriately or inject the environment variable at deployment. **Live mode enforces secure cookies, so serve through an HTTPS reverse proxy.** Restrict network access and configure a single authorized operator; this version is intentionally not a multi-tenant SaaS.

Run the web process with Gunicorn and one worker process using the same absolute `DATABASE_PATH`:
```shell
gunicorn --preload -w 2 --threads 4 -b 127.0.0.1:8000 wsgi:app
python worker.py
```

From the dashboard, connect your authorized repository, pick an open issue and explicitly approve sending bounded evidence to OpenAI. Review the proposed patch, tests to run, and all validation notes. Approve the exact proposed diff to create a separate branch and draft PR. Review CI and merge yourself on GitHub, following the project's contribution rules. Do not use it to mass-submit PRs or violate repository maintainers' contribution policies.

### Architecture

- Flask + Jinja + JavaScript dashboard, local fonts, responsive design.
- SQLite WAL durable job queue and event history. Atomic claim/approval; separate worker in live mode. One operator / workspace. No autonomous merge.
- GitHub REST API: list latest 50 open issues (exclude PRs, prioritize bug labels), get issue, snapshot commit/tree, rank and read up to seven bounded UTF-8 files. No arbitrary clone, filesystem or command tools.
- OpenAI Responses API strict JSON-schema output, store=false, source treated as untrusted data. Model cannot publish or invoke tools.
- Exact unique text replacements on evidence files, path allowlist, size budget, secret patterns, Python AST syntax check, and unified diff. Non-Python changes are scope/text-validated only. Proposed test plan is not proof of test execution. Use trusted GitHub CI; arbitrary repository code is never executed by this app.
- Publication via Git blobs → tree → commit → unique ref → draft PR. Verify push permission, base SHA, idempotent open-PR check, draft response. No direct writes to main, force pushes or merge endpoint.
- Login password hash, session with CSRF, Secure/HttpOnly/SameSite cookies in live mode, login attempt throttling, CSP, fixed API hosts, no redirect forwarding credentials. A token is server-side only.
- No automatic write retries: failed or interrupted publish can leave an isolated branch; inspect remote before retrying. Retry analysis only after reviewing a failed run.

## Operational readiness

This is a **production-oriented, deployable single-operator reference implementation**, not an audited enterprise service. Live API calls and Docker execution require credentials/runtime not provided here. Before enabling actual repository writes: test against a disposable repository, validate token permissions and API model availability, use TLS, monitor worker failures and API rate limits, set up database backups, rotate secrets, restrict access, and review privacy requirements. For multi-user use, add SSO/OAuth (GitHub App), tenant RBAC, dedicated job queue, per-tenant rate limits, isolated test runners and monitored execution.

Issue/body and selected source can contain private data. Only send evidence from repos you have authorization to disclose to the model. The secret-pattern filter is a best-effort defense, not a guarantee or DLP system; no external model calls occur in synthetic mode. Store the SQLite volume on encrypted storage. Use `python manage.py purge --days 30` to preview, add `--confirm` periodically to delete inactive runs and their source snapshots and audit events when no longer needed (review policy before purging). Live mode should be deployed with a secret manager, logging/monitoring, HTTPS and protected branch settings.

## Tests
```shell
python -m unittest discover -s tests -v
```
Includes demo end-to-end HTTP workflow, exact patch/AST validation, malformed model output, secret-path checks, authentication/CSRF, approval/decline, duplicate prevention, mocked GitHub draft-only call sequence and stale-base rejection. The fixture regression exercises empty and nonempty inventory cases; no untrusted repository code is executed.

References: [GitHub REST trees](https://docs.github.com/en/rest/git/trees), [Git references](https://docs.github.com/en/rest/git/refs), [Pull requests](https://docs.github.com/en/rest/pulls/pulls), [OpenAI structured outputs](https://platform.openai.com/docs/guides/structured-outputs).

## No paid OpenAI key? Hosted Groq or local Ollama
Set `MODEL_PROVIDER=groq` and provide a Groq free-tier key using `GROQ_API_KEY`. The configured default is Groq-hosted GPT-OSS 20B, with strict structured output and bounded evidence to conserve quota. No OpenAI account key needed. Use `MODEL_PROVIDER=ollama`, `OLLAMA_MODEL=llama3.2:1b` (or a stronger downloaded model) and a local Ollama URL for offline model inference; model quality varies, so review all changes. Neither optional provider falls back automatically to paid OpenAI. Both run through the same validation and approval gates.

For a **live hosted trial from GitHub**, follow [FREE-CLOUD-DEPLOY.md](FREE-CLOUD-DEPLOY.md), including Render Docker Blueprint, confidential secrets, free-tier limits, and separate disposable repository. No laptop-hosted process needed. The included trial Docker command runs the queue consumer inside a single Gunicorn process. It is not a durable always-on deployment.

### Zero AI-key hosted mode
Set `MODEL_PROVIDER=rules` (default for the free Render Blueprint). This bounded AST rule can identify the supplied empty-average division-by-zero bug and dynamically generate an exact patch from source without an external AI request. Unsupported/ambiguous issues return an investigation-needed result; no fabricated fix. It is not a replacement for general AI reasoning. Groq remains optional for broader issue diagnosis. A scoped GitHub token is still required for real repository operations.
