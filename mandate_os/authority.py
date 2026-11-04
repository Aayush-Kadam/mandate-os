"""M1 cryptographic primitive only. Not an active mandate authority service."""
import json
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def canonical(payload):
    # Restricted JSON input; schema enforcement is still required before approval.
    return json.dumps(payload,sort_keys=True,separators=(',', ':'),ensure_ascii=True,allow_nan=False).encode('ascii')


def new_owner_key():
    return Ed25519PrivateKey.generate()


def sign_draft(private_key, payload):
    """Developer primitive; never interpreted as human approval or active authority."""
    return private_key.sign(b'MANDATE-OS-DRAFT-v1\x00'+canonical(payload))


def verify_draft(public_key, payload, signature):
    public_key.verify(signature,b'MANDATE-OS-DRAFT-v1\x00'+canonical(payload))
