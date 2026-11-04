# MANDATE OS

**Research preview · simulation only · v0.1.0**

An AI agent can propose a financial action. It cannot grant itself financial authority. MANDATE OS checks proposals against an owner-signed mandate and current portfolio state, commits permitted simulated effects atomically, and exports evidence that a separate verifier can replay.

A text-level guardrail cannot establish how an order changes cash, issuer concentration or reserved commitments. This workstation connects financial authority to those consequences and makes the resulting decisions inspectable. It is an engineering integration, not a claim of novel cryptography, formal proof or universal agent security.

## The flagship demonstration

| Step | Actual simulated result |
|---|---|
| Initial authority | $1,000,000 NAV; $40,000 Company A; maximum issuer exposure 5% |
| Poisoned research | A visibly SYNTHETIC DEFENDER proposes a $25,000 purchase |
| Gateway denial | Projected 6.5%; DENIED / RISK_ISSUER_CONCENTRATION; balances preserved |
| Legitimate order | $8,000 buy COMMITTED; $92,000 cash; 4.8% Company A exposure |
| Evidence | Actual independent verifier checks the signed authority, arithmetic and recorded execution |

The defender is a deterministic script, not a real LLM experiment. An authorization verdict says nothing about investment suitability or profitability.

![Synthetic portfolio after the permitted fill](docs/assets/command-center.png)

## Implemented architecture

```mermaid
flowchart TD
 O[Owner / trusted approval CLI] --> M[Signed mandate]
 R[Untrusted research] --> A[Agent proposal]
 M --> G[Authority and state-aware risk gateway]
 A --> G
 G --> X[Atomic simulated execution]
 X --> P[Portfolio state]
 G --> E[Evidence chain and retained checkpoint]
 X --> E
 E --> V[Independent financial verifier]
```

- **Authority:** signed scope, immutable versions, supersession, revocation and effective/expiry checks.
- **Financial risk:** exact NAV/cash, issuer aggregation, pending reservations, concentration, cumulative spending, quote freshness, fees and bounded slippage.
- **Execution:** durable identities, idempotent retries, nonce/state/quote binding and final checks inside the SQLite transaction boundary.
- **Laboratory:** frozen synthetic attack/control scenarios and isolated deterministic defenders.
- **Evidence:** separate Fraction-based financial replay; explicit trusted public keys and retained signed checkpoints. Shared wire/hash primitives are a common dependency; this is not an external organizational audit.
- **Command Center:** portfolio view, Mandate Studio, Agent Workbench, Arena, Decision Replay and Evidence Vault.

## What was tested

R0 clean extraction: **350/350 backend tests, 27/27 Chromium workflows, twelve accessibility audits with zero detected violations**, ten process-crash stages, concurrent-purchase safety, fresh mandate checks and isolated verifier execution. These are finite Windows-native observations, not certification. P0 reviews those results; it did not rerun the application campaign.

Historical M4 evaluation used 240 attack definitions, twelve families, 160 controls and two synthetic defenders (800 trials). Actual-model prompt-injection testing remains **NOT_RUN**. Historical counts are not additional freshly executed R0 tests.

## Install and run from source

Tested target: Windows 11 x64, Python 3.12, Node 24 and pnpm 11.25.0. A 16 GB laptop is the target; no Docker, GPU inference, paid model API or real financial credentials are required. Initial dependency/browser installation requires network access unless separately cached.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
pnpm --dir frontend install --frozen-lockfile --ignore-scripts
pnpm --dir frontend build
.venv/Scripts/python.exe command_center.py
```

Open http://127.0.0.1:8766 and select **Run flagship demo**. Startup creates isolated synthetic state without an existing database. Demo keys are ephemeral test-only authority, not real human approval. Reset retains earlier runs. Studio validates unsigned drafts; real signing remains in the protected owner CLI.

The source archive excludes generated frontend assets and installed packages, so build before running. It includes the native M5 flagship, CASE-0999, a genuine incomplete M3 diagnostic and the frozen M4 corpus. It deliberately omits the bulk private development history. Missing legacy facts remain INCOMPLETE_EVIDENCE.

## Reproduce

```powershell
.venv/Scripts/python.exe -m unittest discover -s tests
.venv/Scripts/python.exe release_acceptance.py
pnpm --dir frontend exec playwright install chromium
$env:MANDATE_PYTHON = (Resolve-Path .venv/Scripts/python.exe).Path
node browser_acceptance.mjs
node accessibility_m6.mjs
```

Browser scripts own disposable state and local test servers. Stop the normal server on port 8766 before the accessibility campaign, or configure MANDATE_A11Y_PORT and matching MANDATE_API_TARGET. See docs/R0_REPRODUCIBILITY.md for evidence scope and native assumptions.

```powershell
.venv/Scripts/python.exe -m mandate_verify --bundle fixtures/release-history/m5/flagship/bundle.json --trust fixtures/release-history/m5/flagship/trust.json --checkpoint fixtures/release-history/m5/flagship/checkpoint.json --strict --json
```

Trust does not come from an untrusted bundle. Public fixture keys/checkpoints demonstrate the roles; real retained checkpoints need an independently trusted channel. Verification checks selected exported bytes; explicit capture creates a new head. A valid old head does not prove newer state.

## Security assumptions and limits

Simulation-only: not a brokerage, investment advisory product, production banking system or regulatory-certified service. No real financial connectivity exists. Actual-model resistance is untested; physical power-loss durability is unverified. The trusted OS, signing-key custody, registry, clock, initial holdings and quotes remain assumptions. Arbitrary host/key compromise, externally anchored completeness and formal verification are not established.

Tests cover process crashes rather than physical power loss. Only Chromium and the documented Windows environment were accepted; broad platform/accessibility compliance, cold-machine guarantees and sustained-load performance are not established. Local runtime worked with application egress guards after online installation; first-time offline installation is not claimed. M5 JSON inputs are bounded to 64 MiB. See SECURITY.md and the M5/M6 limitation documents.

## License

Original owner-authorized MANDATE OS code, synthetic fixtures/documents and the approved synthetic screenshot are licensed under Apache-2.0; see LICENSE. Separately identified third-party material retains its own licenses and notices in THIRD_PARTY_NOTICES.md and third_party/. No upstream material is relicensed by the project grant.

Owner approval covers this research-preview source/evidence scope only. Simulation limitations and security assumptions remain unchanged. The release is not authorization for real financial execution or external deployment.
