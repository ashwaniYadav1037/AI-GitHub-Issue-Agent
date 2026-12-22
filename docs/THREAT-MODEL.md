# Security scope & limitations

Trust boundaries: operator browser → authenticated Flask API → SQLite queue → separate worker → GitHub/OpenAI fixed HTTPS endpoints. Untrusted inputs: issue titles/bodies and repository files, all generated model output, and any remote API response. Live data must never be submitted without operator consent and explicit allowlisting. No repository execution or arbitrary model tool calls. Cookies use HTTPS in live mode; reverse-proxy TLS required. No public SaaS multi-tenant isolation is claimed.

| Risk | Mitigation | Residual risk |
| --- | --- | --- |
| Prompt injection | Source is clearly data, strict structured output, bounded patch scope, no tool model, human review | Malicious code can still be proposed; inspect exact diff before approval |
| Secret leakage | Exclude sensitive paths, size bounds, credential patterns, no store flag | Patterns incomplete; private source is sent to configured model |
| Unauthorized changes | Repository allowlist, narrow token, CSRF, login throttle, approval digest, no force push/merge | Protect base branch on GitHub, rotate token, restrict operator access |
| Duplicate writes | Atomic job transition, existing draft check, unique branch | Partial branch can remain; inspect remote manually, no blind write retry |
| Stale base | Snapshot SHA checked just before publication | Subsequent base updates require normal GitHub review/CI |
| Untrusted repository execution | No subprocess execution of model-generated code; AST syntax check only | Full semantic validation must occur in trusted isolated CI |
| Runtime downtime | Durable SQLite job records, worker queue, manual interruption recovery | Separate monitored workers and robust HA queue recommended |
