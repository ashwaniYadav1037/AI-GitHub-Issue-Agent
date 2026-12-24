# AI GitHub Issue Agent

A review-first assistant for GitHub issues. It identifies likely bug causes, locates relevant source files, proposes a focused patch and opens a **draft pull request only after human approval**.

## Features

- Connect an allowlisted GitHub repository and prioritize open bug issues.
- Analyze bounded source context with Groq, OpenAI or local Ollama.
- Use a keyless Python static-analysis rule for the supported empty-list division-by-zero case.
- Review exact code diffs, syntax checks, suggested tests and audit history.
- Open draft PRs on isolated branches with a stale-base check; never auto-merge.

**Stack:** Python, Flask, GitHub REST API, Groq/OpenAI/Ollama, SQLite, JavaScript, Docker.

## Screenshots

Actual synthetic demo captures (not real GitHub PR receipts).

| Dashboard | Issue analysis |
| --- | --- |
| ![Dashboard](docs/screenshots/01-dashboard.jpg) | ![Analysis](docs/screenshots/02-analysis.jpg) |
| **Patch review** | **Simulated draft PR** |
| ![Patch review](docs/screenshots/03-patch-review.jpg) | ![Draft PR](docs/screenshots/04-draft-pr.jpg) |

## Run or deploy

- **Demo:** Run `Start-Demo.cmd` on Windows, or follow [setup instructions](docs/SETUP.md). No credentials needed.
- **Hosted trial:** Deploy from GitHub using the included Render Docker Blueprint. See [free cloud deployment](docs/FREE-CLOUD-DEPLOY.md).
- **Live GitHub:** Configure a narrowly scoped token and an authorized test repository. Optional Groq free-tier key enables broader AI reasoning. Never commit secrets.

## Verification

32 automated tests passed, including a complete issue-to-draft request sequence against simulated GitHub API responses. The bundled Python fixture has a dynamically generated fix. Browser demo and HTTP smoke tests passed. On December 22, 2026, a Render deployment passed its health check, and the agent created a real draft PR in an authorized private test repository for an empty-inventory average bug. The fix was reviewed and merged. Broader bug patterns, live LLM inference and production-scale regression testing remain unverified; free hosting has ephemeral storage.

See [release checklist](docs/RELEASE-CHECKLIST.md) and [security scope](docs/THREAT-MODEL.md).
