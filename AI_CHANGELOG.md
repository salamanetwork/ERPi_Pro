# ERPi Pro — AI engineering log

## 2026-12-16 · ChatGPT · v2.47.1 candidate
Base 9d2146dbe. Technical commits cce6ce30d, 26a224340, 07f335efb, 329a95bad.
## v2.47.1 — Financial integrity and automation hardening (review candidate)

Base master 9d2146dbe. Branch fix/v2.47.1-financial-hardening. Pending WSL acceptance.
- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- 43 additional tests authored. See docs/checkpoints/CHECKPOINT_V2_47_1.md for evidence and outstanding checks.


Gemini local review: inspect the actual diff, preserve any uncommitted work and follow docs/acceptance/ACCEPTANCE_V2_47_1_AR.md. Record SHA, environment, exact checks, failures and counts before requesting human approval. No live external calls during acceptance. No merge, release tag or production upgrade until Ahmed approves.
