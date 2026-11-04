# MANDATE OS engineering report

## Problem and design

An agent may generate persuasive but unauthorized transaction proposals. A text filter alone does not calculate the consequence of a trade against current holdings and reservations. MANDATE OS integrates owner-signed scoped mandates, state-aware exact financial evaluation, a transactional simulated fill boundary and independently replayable evidence. This integration is the engineering contribution; novelty over all existing systems is not established.

The design draws on established capability/signed-authorization ideas, exact accounting, database atomicity/idempotency and hash-chain/checkpoint verification. Ed25519/SHA256 are standard primitives provided by cryptography; no new cryptographic algorithm or formal proof is claimed. There is no assertion of a new financial-market model.

## Financial and authority semantics

Mandate versions are immutable and signed. Current-only supersession, durable revocation and effective-inclusive/expiry-exclusive time are enforced. M2 uses Decimal arithmetic and conservative reservations: pending sells do not finance unrelated buys, pending purchases consume headroom, fees/slippage and cumulative limits matter. Canonical issuer aliases share concentration limits. Final execution rechecks authority, quotes and portfolio under the serialized SQL boundary.

M3 binds nonce, intent, authority, state and market snapshot; commits cash/positions/fees/reservation/result/audit together; durable identity handles exact retry and rejects conflicts. Process-crash recovery is experimentally tested; physical power loss is not. M5 independently implements Fraction arithmetic and lifecycle replay from exported records. It shares canonical/hash primitives, so common-mode serialization risks remain. Explicit trusted public keys and a separately retained signed checkpoint are required. Real-world data truth and external anchoring are outside scope.

## Method and historical observations

Historical milestones progressed from Gate 0 feasibility through signed authority, state-aware risk, atomic execution, synthetic attacks, independent replay and browser integration. M2 exposed a pending-sale fee-shortfall defect; M3 exposed a quote becoming stale before final execution. Original counterexamples remain preserved and regression fixes are tested. M4 coverage counting and M5 mutation diversity were corrected without erasing earlier runs. M6 separated verification from fresh capture and corrected accessible naming/scroll focus. Passing final tests do not erase these failures.

M4 uses two authored deterministic synthetic parsers, not actual LLMs: 240 attack definitions across twelve families and 160 controls. Historical counts are distinct from fresh R0 execution. Original M5 verification covered 1,000 financial cases and 208 distinct protected mutants. Fresh R0 tests use all named modules, the real browser suite, crash/concurrency and standalone verification from a source extraction; exact new results live in the accompanying R0 reproducibility archive and reports.

## R0 findings and limits

R0 found hardcoded browser paths and an implicit dependency on bulky development history. Portable tool selection and curated, clearly labelled original public fixtures repair clean-source startup. Maintainer advisories motivated updated Vite and cryptography pins, with resolved package audits and full fresh tests required before acceptance. No release-only financial bypass was added.

The scope remains fixed-clock, synthetic USD equities, all-or-nothing simulated fills, trusted local host/key custody, no real brokerage/model/regulatory certification and no formal guarantee. Future work may include independently reviewed specifications, external audit anchoring, broader accessibility/platform testing and separately authorized real-model experiments. Publication and any external activation require explicit owner approval.
