# M5 independence audit

The verifier package has no imports of mandate_os, reference_finance or m3_support. Static AST inspection records its imports in results/m5/fresh-process-results.json. Fresh-process acceptance copies only mandate_verify and evidence_format into an isolated temporary working directory, strips PYTHONPATH and installs an import blocker for all three forbidden modules. Nineteen process cases pass, including genuine accepted evidence and deliberate failures.

Producer risk arithmetic uses Decimal and production domain objects. Verifier arithmetic is newly implemented over exact Fraction values and wire dictionaries; lifecycle and transaction replay are implemented separately. It does not call the production RiskEngine, executor, signature-validation service, legacy reference engine or SQLite state loader. It requires no private key and cannot submit transactions.

Shared code is limited to evidence_format.py (wire/canonical JSON, strict loading, SHA256 framing) and external cryptographic/standard libraries. Shared public registries and schema definitions are inputs. Shared canonical primitives are a common-mode risk: independent financial logic does not provide independently developed canonicalization. Direct canonicalization and altered-byte tests supplement this limitation.

Five deliberately rehashed/re-signed false fee, gross, NAV, price and cumulative-obligation bundles fail FINANCIAL_MISMATCH. This demonstrates that successful signature validation does not substitute for financial replay. It is a controlled test with a test auditor key, not a guarantee against arbitrary malicious roots or total key compromise.

Assessment: implementation independence from production financial logic is demonstrated by code structure, blocked imports and arithmetic negative controls. Organizational independence, external review and formal verification have not been established.
