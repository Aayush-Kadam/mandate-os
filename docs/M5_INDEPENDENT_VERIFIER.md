# M5 standalone verifier

From the project folder with pinned requirements installed:

```powershell
python -m mandate_verify --bundle results/m5/flagship/bundle.json --trust results/m5/flagship/trust.json --checkpoint results/m5/flagship/checkpoint.json --strict --json
```

The program needs only mandate_verify/, evidence_format.py, standard libraries and cryptography. It does not open the producer SQLite database, use production signing keys, call the production risk engine or import reference_finance/m3_support. Verification is read-only. --strict is accepted; all current modes fail closed, including when the flag is omitted.

Exit 0 means VERIFIED; exit 3 means INCOMPLETE_EVIDENCE or INCONCLUSIVE; exit 2 means invalid/unsupported. Reasons distinguish INVALID_SIGNATURE, INVALID_HASH_CHAIN, INVALID_CHECKPOINT, MANDATE_MISMATCH, FINANCIAL_MISMATCH, STATE_MISMATCH, TRANSACTION_MISMATCH and UNSUPPORTED_FORMAT. A parser failure is never a successful verdict.

Inputs are bounded to 64 MiB each. Parsing rejects duplicate keys and numeric floats. A narrowly scoped legacy-format probe may read floating diagnostic timings only to classify missing historical evidence; it does not verify those calculations.

The verifier validates trust and chain, replays lifecycle and state, recalculates decisions and independently reconstructs fills, comparing durable snapshots to the reconstructed state. Human and JSON output report verdict, decisions, fills, final cash/NAV/version, issuer exposures and timings.

Fresh-process acceptance copies only the verifier and shared wire module into a temporary directory, removes producer path access and blocks production/reference imports. See results/m5/FRESH_PROCESS_VERIFICATION.md.
