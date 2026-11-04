> Historical Gate 0 specification, preserved below. For current M1-R lifecycle controls and exact trust assumptions, see ../results/m1r/AUTHORIZATION_LIFECYCLE.md and SECURITY_FINDINGS.md. Later financial-security milestones remain unimplemented.

# Invariant status
F-01: committed cash nonnegative (Gate 0 tested minimum cash).
F-02: committed positions nonnegative (Gate 0 short-sale test).
F-03: projected issuer value <= authorized ratio * projected NAV (Company A fixture tested only).
F-04: derived gross order notional <= maximum (tested).
F-05: authorization consumed at most once (M3, unimplemented).
F-06: exactly one financial effect per committed intent (M3, unimplemented).
F-07: revocation prohibits subsequent execution (M1/M3, unimplemented).
F-08: exact binding and fresh authority/state/price required (M1-M3, unimplemented).
F-09: every fill and audit committed atomically (M3/M5, unimplemented).
F-10: rejected proposal leaves financial state identical (tested).
F-11: aggregate pending obligations cannot bypass limits (M2/M3, unimplemented).
F-12: unsupported currency, instrument, venue fail closed (fixture tested).

An ALLOW returned by the pure calculator is not an executable cryptographic authorization. The developer simulator must not be exposed to an agent.
