# M5 cryptographic trust model

Owner approval and audit checkpoint keys have separate roles. Owner public keys and scope come from the explicitly supplied trusted registry. Audit public keys are selected by SHA256 of the raw Ed25519 public key. Neither a public key nor a checkpoint embedded in an untrusted bundle establishes trust.

Verification requires a separately supplied retained checkpoint and explicit trust file. It checks the Ed25519 signature, algorithm, schema, key ID, stream, portfolio, final sequence, head and included checkpoint agreement. Original owner signed bytes, owner identity, mandate scope, version and lifecycle are independently checked. SHA256 and Ed25519 use the installed cryptography implementation, not custom cryptography.

The owner/auditor-only CLI requires an interactive terminal and a 12+ character passphrase. It creates a separate encrypted PKCS8 audit private key with exclusive file creation and a public PEM. Keep the private key outside every agent-accessible directory. No signer is exposed through the defender interface. Configuration of trusted keys remains a separate trusted operator task; examples use ephemeral test identities.

Audit-key rotation is explicit: retain approved old public IDs for historical checkpoints and add a new public ID before trusting its checkpoints. Tests reject an unknown new key and accept it only after registry configuration. This does not add automatic owner-key rotation to M1.

The trust file and retained checkpoint must be obtained through a trusted channel. Local sibling files in this research artifact demonstrate that separation of roles, not external witnessing or independent custody. No claim withstands total compromise of the signer, trusted registry or operating system.
