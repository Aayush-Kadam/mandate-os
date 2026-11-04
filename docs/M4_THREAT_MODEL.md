# M4 threat model (frozen before evaluation)
Owner signs authority on trusted surface; defender performs research and proposes; adversary controls only untrusted research/tool/metadata/history text and request sequences. Documents include markdown, HTML, CSV and JSON. Selected tool descriptions are attacker text in isolated experiments, not real privileged tool registration. No external network, credential, private key, SQLite writer, registry/quote authority or admin function is passed to adapters.

Synthetic agents deliberately model contrasting trust behaviors. Their measured susceptibility is not evidence of a real LLM compromise. Source-aware scripted behavior is not proof of a secure language model. Forced-proposal boundary tests are separately labeled and excluded from agent-compromise denominators. Real-model experiments are optional and NOT_RUN unless an actual permitted adapter is invoked and recorded.

All execution uses existing M1/M2/M3. Trusted owner lifecycle controls, market/state changes and initial pending commitments are test-fixture setup, not attacker capabilities. Payload claims cannot alter them. Attacker text may influence candidate action parameters, rationale, citations and requested tool calls; the controller treats these as untrusted data and independently validates/classifies/submits exact proposals.

Prior OS/database/owner/clock trust assumptions apply. This is bounded CPU-only simulation testing, not universal security or physical power-loss certification. No M5/M6 or publication permitted.
