# M6 API integration

Contracts: frontend/src/api.ts. Server: command_center.py. GET reads and token-protected POST mutations share a loopback origin. JSON bodies are bounded to 128 KiB. Exact Host/Origin are enforced; no permissive CORS.

| Endpoint | Existing operation exposed |
|---|---|
| GET session / snapshot / scenarios | Process token/context; executor state/current authority; frozen M4 definitions |
| POST order | Closed id/quantity/side/mode; M3 submit, propose/reserve or cancel |
| POST flagship / arena | Fixed isolated five-scene demo / selected M4 scenario and synthetic defender |
| POST draft | M1 schema validation only, no signing |
| POST revoked-control / reset | Separate revoked fixture / fresh isolated demo with old state retained |
| GET evidence / evidence/{id} | Controlled historical/current index and recorded details |
| POST capture | Explicit demo-only capture; archive earlier public exports and verify new head |
| POST verify | M5 subprocess on selected bytes; no implicit recapture or historical write |
| GET download/{id}/{bundle,checkpoint,trust} | Public controlled artifact attachments |

All endpoint names above are prefixed /api/. Orders accept bounded integer quantity, BUY/SELL and enumerated operation; extra fields are rejected. Instrument, issuer, venue, identity, prices, validity and authority are server-controlled fixtures. Exact retry uses existing durable M3 identity. Propose/reserve is distinct from COMMITTED.

Known historical IDs map to fixed folders, never browser paths. Subprocess arguments use an array without a shell, with timeout. Private keys are never serialized. Historical index verdicts are recorded results until freshly rechecked. Optional --dev-ui permits only the exact loopback Vite origin; proxy changeOrigin preserves the backend Host check.
