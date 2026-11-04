# M5 evidence specification — v1

A bundle contains schema_version, stream_id, portfolio_id, records and an included checkpoint. Each record contains body, previous_hash and hash. Body contains schema_version, stream_id, portfolio_id, sequence (contiguous from 1), kind, time and data. The first previous hash is 64 zero hex digits. Identity, ordering and references must agree throughout the stream.

BOOTSTRAP captures initial state, market, fees and risk policy; MARKET captures quote changes. MANDATE_EVENT preserves original signed owner approval/lifecycle artifacts. AUTHORITY records the authority used for evaluation. DECISION preserves phase (PROPOSE, EXECUTE or FINAL), exact intent, owner and mandate digest, before-state including reservations, market, policy, verdict, reasons, calculations, rule outcomes and projected positions. BINDING preserves original nonce material, state/quote/mandate/intent digests and expiry. EVENT, CLOSE and OUTCOME capture transitions, commit results and terminal status. INVALID_REQUEST records malformed requests without treating them as executable orders. CALL_RESULT and SNAPSHOT expose durable state for replay comparison.

Capture runs in the same SQLite transaction as the corresponding financial changes. Rollback rolls back both effects and uncommitted evidence. A trusted export transaction captures a consistent tail and appends a snapshot only when needed. The exporter supplies a separate Ed25519 checkpoint. Private signing keys are never exported. Existing legacy reports are not upgraded by inventing missing signed history.

See mandate_os/vault.py, transactions.py and lifecycle.py; independent interpretation is in mandate_verify/engine.py. Machine evidence is indexed by results/m5/EVIDENCE_INVENTORY.md.
