# AI Repository Copilot — upgrade report

The original Issue Agent remains the write-enabled workspace for explicitly authorized repositories. Repository Copilot is a separate, authenticated, **read-only** exploration workspace.

## Before vs. after

| Feature | Original Issue Agent | Repository Copilot upgrade |
|---|---|---|
| Repository access | Operator-configured allowlist | Public GitHub repos by owner/name, read-only; original private/authorized workflow preserved |
| Issue discovery | Open issue list, bug labels first | Open issues with suggested category, severity, priority and complexity; optional five-minute refresh while workspace is visible |
| Code retrieval | Filename-ranked bounded source files | Filename shortlist, content-based sparse TF-IDF/cosine vector retrieval over chunks, commit SHA/line links, declared Python/JS/TS imports |
| AI | Rules or configured Groq, OpenAI, Ollama | Same optional model; repository evidence and issue data feed a structured proposal; rules mode remains keyless |
| Replies | Proposed patch and draft PR body | Copy-ready draft issue or pasted discussion response; no comment is posted |
| Patch validation | Exact replacements, scope and Python AST checks | Same validator, plus restricted arithmetic AST check for the known average guard; no arbitrary code execution |
| PR workflow | Approved draft PR in allowlisted repository | Original flow preserved; public Copilot only proposes a patch and never creates a PR |
| Contribution tracking | Stored analysis and draft-PR result | Fetch recent PRs; inspect GitHub-reported head-SHA reviews, combined status, checks and merge state on demand |
| Security | Server-side token, allowlist, CSRF, approval hash | Public explorer never uses GITHUB_TOKEN; GET-only GitHub client plus explicit public-visibility check |
| Deployment | Flask + Docker + Render, SQLite | Same runtime and environment variables; optional separate GITHUB_PUBLIC_READ_TOKEN to increase public API quota |

## Architecture

```mermaid
flowchart TD
    U[Authenticated operator] --> D{Choose workspace}
    D -->|Public research| P[Read-only Copilot API]
    P --> G[GitHub public GET API]
    G --> I[Issue list and PR metadata]
    I --> T[Heuristic issue triage]
    G --> C[Commit-pinned source shortlist]
    C --> S[Secret and scope filters]
    S --> V[Local TF-IDF chunk vectors and cosine retrieval]
    V --> M{Rules or configured LLM}
    M --> A[Exact replacement and static AST validation]
    A --> R[Review patch and copy draft response]
    G --> Q[PR reviews, head SHA checks, merge state]
    Q --> U
    D -->|Authorized fix| W[Existing allowlist and write token]
    W --> J[Queued analysis and validation]
    J --> H{Human approves exact patch?}
    H -->|Yes| B[Isolated branch and draft PR]
    H -->|No| N[No GitHub write]
```

## How to use

1. Open the app and sign in using the existing operator account.
2. Select **Repository Copilot**, enter a public repo as `owner/repository`, and click **Explore**.
3. Select an open issue or paste the title and text of a public GitHub discussion. Confirm evidence sharing and click **Analyze read-only**.
4. Review the suggested classification, commit-pinned source links, dependency hints, proposed diff and validation. Copy the draft only if you agree with it.
5. Select a pull request to see its current state, reviews, checks and commit SHA. Refresh when needed, or enable five-minute issue/PR list refresh while the workspace is visible.
6. For authorized fixes, switch to the original **Issue workspace**, review the exact patch, and approve the draft PR. Never apply public suggestions directly to another owner's repository.

## Verification

- 47 unit and Flask route tests: original 32 plus 15 new tests; all pass.
- JavaScript syntax checks passed.
- Browser demo was exercised with the bundled, explicitly labeled synthetic inventory fixture: explorer → select issue → consent → analysis, evidence, patch, guard validation, draft reply.
- Live anonymous GitHub API smoke test: `kishoren18-hue/metacognition-gap` issue #1 returned ten bounded files and eight ranked evidence chunks at commit `459ee9cf2127e30f4a20ca00fc202d11f000e45f`. Rules mode correctly declined to guess an implementation (low confidence). PR #3 was read as open and mergeable; no review/check runs returned in that response, **not** a passing CI claim.
- Screenshots below are **synthetic demo** captures, not actual GitHub submissions.

![Read-only explorer](screenshots/05-copilot-explorer.jpg)

![Evidence and proposed change](screenshots/06-copilot-evidence.jpg)

## Real public-repository browser smoke test

The same local app (live GitHub read mode, not the hosted Render deployment) was exercised with a real public repo. Screenshots record directly returned GitHub data and a conservative no-patch decision. No GitHub writes were made.

![Live PR status returned by GitHub](screenshots/07-copilot-live-pr.jpg)

![Live source evidence returned by GitHub](screenshots/08-copilot-live-evidence.jpg)

## Stack

Python 3.12 • Flask • SQLite • GitHub REST API • TF-IDF sparse vectors and cosine similarity (Python standard library) • AST-based validation • optional Groq/OpenAI/Ollama • HTML/CSS/JavaScript • Docker • Gunicorn • Render.

## Honest limits

- No persistent vector database or neural embeddings: local sparse vectors are calculated in memory for a bounded source set. This is retrieval-augmented analysis, not full-repository semantic search.
- Public GitHub quota, API/network failures and large/truncated trees may prevent a scan; archived/disabled repositories and private repositories are excluded from public exploration. Optional public-only read token is distinct from the existing write token. No credentials are stored in the browser.
- Triage is a heuristic, not a maintainer decision. Import hints are declarations, not a resolved dependency graph.
- Discussion text must be supplied manually; no automatic posting or third-party PR creation. Actual LLM behavior depends on configured provider and quota; the free rules mode only handles a narrow supported bug pattern. Drafts should be read and edited before posting.
- Static Python checks and limited arithmetic AST evaluation are not a general execution sandbox. Arbitrary external repo code is never executed on the hosted service. Full regression validation must run in a separately isolated trusted CI environment; check results are GitHub-reported. Optional five-minute refresh runs only while the dashboard is visible; PR detail is refreshed manually. No always-on background monitoring.
- Public explorer analysis runs synchronously in the authenticated request and is bounded; API latency and model availability can affect completion. Production-scale load, a full external LLM invocation, comprehensive security audit, broader automated tests and durable history are future work.
