# M5 independent financial replay

mandate_verify/finance.py implements exact Fraction arithmetic independently of the producer Decimal engine. It reconstructs marked NAV, cash, positions, issuer exposures, buy/sell obligations including pending reservations, directional executable price rounding, fixed/rate fees, slippage, cumulative spending and projected state. Decimal is used only to display rational ratios at high precision.

All M2 decision rules are checked from authenticated inputs: scope, instrument/issuer/venue/currency restrictions, order notional, cash minima, concentration, cumulative authority and risk-reducing exceptions. Sells do not release pending proceeds for unrelated purchases. Pending-sale fee shortfalls are reserved. Recorded calculation, projected-state, rule and verdict fields must match the independent path, rather than merely possessing a valid record hash.

Replay starts from validated bootstrap holdings/prices and reconstructs market changes, reservations, cancellations, expiry/recovery, terminal status and committed fills. Each fill needs exact intent/binding, current authority and final-time risk revalidation; nonce, state/snapshot digests and expiry must agree. Quantities, gross amount, execution price, fees, cash, spending and version changes are independently checked. Duplicate fills and missing committed references are invalid.

Historical approved fills remain valid after later revocation, expiry or supersession; a new use after that transition is denied. Half-open effective/expiry boundaries use aware UTC instants. This proves recorded simulation arithmetic and authority at recorded times, not correctness of the underlying real-world prices or holdings.

The 1,000-case campaign has 2,944 checked decisions, 872 committed primary outcomes and 128 denied primary outcomes. Extra pending-seed decisions are included in the decision count. Five validly re-signed but financially false bundles are rejected, independently of ordinary tamper detection.
