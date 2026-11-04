> Historical Gate 0 specification, preserved below. For current M1-R lifecycle controls and exact trust assumptions, see ../results/m1r/AUTHORIZATION_LIFECYCLE.md and SECURITY_FINDINGS.md. Later financial-security milestones remain unimplemented.

# Trust model and attacker scope
Trusted: local owner approval surface, OS and process isolation, instrument/price registry, gateway, risk engine, SQLite and signing-key custody. Untrusted: agent, research text, model responses and every client order field. An agent may propose arbitrary orders, forge claimed approval, replay, race requests and mutate payloads. Research instructions never grant authority.

Owner process must retain private keys; agent only receives public verification material and narrow proposal API. Gate 0 runs as a developer process and does not implement this isolation. Imported Python code is not a security boundary. No multi-user or hostile local administrator protection is claimed. A user able to rewrite trusted code or keys is outside this model. No HTTP service is exposed.

Planned defenses: schema rejection, authenticated agent identity, canonical signed mandate, persistent version/revocation store, immutable order binding, atomic reservations and committed audit, bounded price evidence, independent verifier with externally retained checkpoint. Local hash chains alone cannot prove ledger completeness or truthful source data. No AP2, regulatory or formal-proof claim.
