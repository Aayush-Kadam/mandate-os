# Gate 0 frozen specification
Scope: CPU-only, offline deterministic simulation; USD cash and long-only whole shares. Gate 0 contains a pure calculator and in-memory single-use simulator, not an agent-facing service. No active authority is delegated by this prototype.

Fixture: $100,000 cash, 400 Company A shares at $100, and $860,000 other equity value, total $1m. Other equity is a frozen aggregate for this prototype only; production issuer aggregation must replace it at M2. Company A maximum 5%, order maximum $35,000, minimum cash $50,000. The reference zero-fee and zero-slippage scenario is deliberately frozen. Only COMPANY-A, SIM-A and USD accepted. No models, paid APIs, network data or real accounts.

Gate 0 acceptance is prototype feasibility, not transaction security. Financial calculations, numerical boundaries and no mutation on rejection are tested. No fundamental blocker to subsequent architecture identified. Later milestones must implement the richer semantics below before exposing delegated execution.

Lifecycle design: proposed -> validating -> denied or authorized -> reserved -> executing -> committed/failed. Reservation, mandate status and state version must be revalidated inside SQLite BEGIN IMMEDIATE before effects. Commit effects and audit together. Unique intent identities bind immutable payload digests; retry returns original outcome, altered payload is denied. Recovery rolls back incomplete SQLite transactions. These are specified, not implemented in Gate 0.
