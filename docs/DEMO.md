# 30-second product walkthrough
1. Connect to the synthetic repository **demo/inventory-api**.
2. Select bug #42 — average stock crashes for empty inventory.
3. Check analysis authorization and click Analyze. In real mode this triggers bounded GitHub source retrieval and structured OpenAI output.
4. Inspect two relevant files, root-cause summary, green additions in the unified diff and syntax checks. Notice the draft button stays disabled until review approval.
5. Approve the patch and simulate a draft PR. Check branch name and audit trail; no GitHub action is made in demo.
6. Open Run history to inspect the outcome. Reset demo to try Decline.

The live Python backend runs locally using **Start-Demo.cmd** or Docker. The hosted preview is private and synthetic; it doesn't accept real repositories, secrets, source files or external actions.
