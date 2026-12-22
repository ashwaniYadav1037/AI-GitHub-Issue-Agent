# Release readiness checklist — 22 Dec 2026

**Status: GitHub-ready source / functional pilot candidate. Not verified as production-ready for customer repositories.**

| Gate | Result |
| --- | --- |
| 32 unit + integration tests | Passed locally |
| Flask/Gunicorn HTTP smoke | Passed: login, repository selection, analysis, human approval, synthetic draft, static assets |
| Browser demo workflow | Passed: inspect issue, analyze, view exact diff, approval, simulated draft, decline, reset |
| GitHub REST API contract | Full real-engine HTTP-contract test with simulated GitHub: issue list, exact source retrieval, dynamic static bug fix, review approval, separate branch and draft PR; stale-base rejection |
| OpenAI / Groq / Ollama | Structured request/response contracts tested with mocks; no paid OpenAI key required for Groq or local Ollama |
| Zero AI-key rule engine | Passed: finds the actual fixture division-by-zero and generates a working patch; unsupported semantics return no patch. |
| API credentials / real sandbox repository | Not supplied, so no live inference or actual draft PR verification |
| Actual Docker runtime / Render deploy | Configuration included, no Docker engine or Render account available in build environment |
| Persistent audit data in free hosted trial | Not guaranteed on sleep/restart; free filesystem is ephemeral |
| Enterprise security / tenant isolation / load tests | Not independently audited; single operator only |

Before labeling the live service production ready: verify one real GitHub draft PR against a disposable repository using configured Groq credentials, run its regression in trusted CI, test hosted authentication and role restrictions under HTTPS, validate rate-limit handling on the target account, provision durable encrypted data storage, configure monitoring/backups and rotate tokens. For broader customer usage, implement multi-tenant separation, GitHub App authorization and formal security review. The deployable source is suitable for portfolio and controlled pilot use; free hosting is not a commercial production SLA.
