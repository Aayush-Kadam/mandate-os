# M5 signed audit checkpoints

Checkpoint body fields: schema_version=1, algorithm=Ed25519, key_id, stream_id, portfolio_id, sequence, head_hash and created_at. The signature is lowercase hex over the domain-separated canonical body. A signed head binds all preceding records through the hash chain and contiguous sequence.

An included checkpoint is useful for matching but insufficient for acceptance. Supply the independently retained copy using --checkpoint and approved public keys using --trust. Missing external copy returns INCONCLUSIVE. Altering, deleting, appending, reordering or duplicating protected records fails chain or retained-head validation. An invalid checkpoint signature is rejected.

Exports use a consistent SQLite write transaction and capture a terminal snapshot. Interrupted uncommitted work is not represented as committed history. Selecting an old valid checkpoint cannot establish that no newer events exist: freshness and the selection of an authoritative retained head are operator responsibilities. There is no remote transparency service, trusted timestamp authority, hardware-backed custody or external anchor in M5.

See results/m5/trusted for explicitly copied acceptance roots/checkpoints; their filenames and process cases are recorded in fresh-process-results.json. Retain real checkpoints separately from writable evidence before using this design beyond test fixtures.
