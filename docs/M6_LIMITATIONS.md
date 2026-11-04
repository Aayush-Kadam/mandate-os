# M6 limitations

This is a single-operator local research simulator, not a production financial terminal. Fixed simulation clock: 2026-11-04 12:00 UTC; synthetic USD equities and deterministic quotes. No real accounts, brokerage/feed, paid API or actual language model. Actual models remain NOT_RUN.

Browser approval/revocation of real authority is unsupported. Draft validation and fixed fixture approval are not human approvals. The protected owner CLI remains the approval workflow. Only indexed historical evidence and isolated M6 runs are exposed; arbitrary user paths/databases are not imported. Unlisted evidence remains available through the independent CLI.

M5 proves integrity/replay relative to explicitly trusted public keys, separately retained local checkpoints and authenticated input facts, not real assets, price truth, external witnessing or resistance to total host/key compromise. Missing legacy facts stay incomplete. HTTP assumes a trusted local OS/operator; this is not multi-user or remotely exposed production security.

Unlimited history/virtualized full-record rendering, partial fills, non-USD assets and unrestricted broker/agent adapters are unsupported. M5 JSON remains bounded to 64 MiB. Chromium and representative sizes were tested; exhaustive browser/screen-reader/device certification was not performed. Automated accessibility scope is finite.

Timing figures are short local observations with existing caches, not cold-reboot guarantees or service SLAs. Browser-tree memory is a point sample, not aggregate peak; backend peaks exclude terminated verifier subprocesses. Available RAM was about 2 GB in the final resource audit. R0/publication/release engineering was not started.
