"""Run only in the trusted owner's OS session. No agent-callable signing endpoint."""
import argparse
import getpass
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from .lifecycle import initialize,OwnerAuthority,key_id
from .authority import new_owner_key


def load_json(path):
    def unique(items):
        result={}
        for k,v in items:
            if k in result:
                raise ValueError('duplicate JSON field')
            result[k]=v
        return result
    return json.loads(Path(path).read_text(),object_pairs_hook=unique)


def review(text,d):
    print('Exact normalized authority proposed for owner approval:')
    print(json.dumps(json.loads(text),indent=2))
    print('SHA-256:',d)
    return input('Type APPROVE '+d+' to approve: ')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['init','approve','revoke'])
    parser.add_argument('--db',required=True);parser.add_argument('--key',required=True)
    parser.add_argument('--owner',required=True);parser.add_argument('--draft')
    parser.add_argument('--mandate');parser.add_argument('--version',type=int)
    args=parser.parse_args(argv)
    if not sys.stdin.isatty():
        parser.error('owner operations require an interactive trusted terminal')
    password=getpass.getpass('Owner key passphrase (at least 12 characters): ').encode()
    if len(password)<12:
        parser.error('passphrase too short')
    if args.action=='init':
        k=new_owner_key()
        # Exclusive create: never overwrite an existing owner key.
        with Path(args.key).open('xb') as f:
            f.write(k.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                    serialization.BestAvailableEncryption(password)))
        with Path(args.key+'.public.pem').open('xb') as f:
            f.write(k.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        initialize(args.db)
        print('Initialized owner key ID:',key_id(k.public_key()))
        return 0
    k=serialization.load_pem_private_key(Path(args.key).read_bytes(),password)
    authority=OwnerAuthority(args.db,k,args.owner,lambda:datetime.now(timezone.utc))
    if args.action=='approve':
        if not args.draft: parser.error('--draft required')
        e=authority.approve(load_json(args.draft),review)
        print('Approved and persisted:',e['body']['payload']['mandate_id'])
    else:
        if not args.mandate or not args.version: parser.error('--mandate and --version required')
        if input(f'Type REVOKE {args.mandate} {args.version}: ')!=f'REVOKE {args.mandate} {args.version}':
            parser.error('revocation not confirmed')
        authority.revoke(args.mandate,args.version)
        print('Revocation persisted')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
