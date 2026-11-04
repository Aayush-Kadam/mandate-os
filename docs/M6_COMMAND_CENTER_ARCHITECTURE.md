# M6 architecture and integration plan

Baseline: no web API/frontend and no Git repository. Ancestor/project AGENTS.md checks found none. README, Gate 0–M5 reports and owning lifecycle/risk/execution/lab/verifier interfaces were inspected. Baseline tests: 333 passed in 25.544 seconds. Pre-change evidence hashes: results/m6/historical-baseline.json.

Implemented plan: preserve M1–M5; add a narrow loopback adapter; isolate fixed approved simulation fixtures; expose typed contracts; build six React views; exercise actual browser/security/recovery workflows; replay earlier campaigns into M6 directories; measure resources and preserve screenshots.

React/TypeScript/Vite -> Python standard-library HTTP adapter command_center.py -> existing M1 AuthorityReader, M2 evaluate_risk, M3 TransactionExecutor. Arena uses unchanged M4 run_trial/evaluator and synthetic adapters. M5 runs as a separate process with explicit public trust/checkpoint. React never decides authorization.

Python serves the included frontend/dist on one local origin. Normal operation requires no Node, GPU, Docker or cloud. Optional Vite development is explicit. UUID-named databases under results/m6/runtime persist across restart. Reset creates new state and retains the old run. Arena/revoked controls use separate databases. Fixture owner keys are ephemeral and discarded; no human approval is claimed.

Capture archives prior exports and creates a fresh snapshot; verification checks selected bytes without replacing them. Database changes invalidate current-state verification freshness. Historical M1–M5 files are read-only. Vault indexes the M5 native flagship, genuine incomplete M3 diagnostic, 1,000 M5 cases and M6 runs; the browser paginates 40 entries. Replay shows actual recorded events, never invented missing stages.
