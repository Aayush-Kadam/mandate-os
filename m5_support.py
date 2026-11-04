from pathlib import Path
import hashlib
from mandate_os.authority import new_owner_key
from mandate_os.vault import export_bundle
from mandate_os.universe import REGISTRY
from evidence_format import canonical


def trust_for(owner_public,audit_key):
    audit_public=audit_key.public_key().public_bytes_raw()
    return {'schema_version':1,'owners':{'OWNER':{hashlib.sha256(bytes.fromhex(owner_public)).hexdigest():owner_public}},
            'audit_keys':{hashlib.sha256(audit_public).hexdigest():audit_public.hex()},'registry':dict(REGISTRY)}


def export_case(path,public,directory,audit_key=None):
    audit_key=audit_key or new_owner_key();directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    bundle,checkpoint=export_bundle(path,'PORT',audit_key,directory/'bundle.json',directory/'checkpoint.json')
    trust=trust_for(public,audit_key);(directory/'trust.json').write_bytes(canonical(trust))
    return bundle,trust,checkpoint,audit_key
