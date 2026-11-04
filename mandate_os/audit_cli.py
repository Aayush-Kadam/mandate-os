"""Trusted local auditor key custody/export; never an agent signing service."""
import argparse
import getpass
from pathlib import Path
import sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .vault import export_bundle


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['init','export']);p.add_argument('--key',required=True)
    p.add_argument('--db');p.add_argument('--portfolio');p.add_argument('--bundle');p.add_argument('--checkpoint');args=p.parse_args()
    if not sys.stdin.isatty():p.error('auditor signing requires a trusted interactive terminal')
    password=getpass.getpass('Separate audit-key passphrase (12+ characters): ').encode()
    if len(password)<12:p.error('passphrase too short')
    if args.action=='init':
        key=Ed25519PrivateKey.generate()
        with Path(args.key).open('xb') as f:f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.BestAvailableEncryption(password)))
        with Path(args.key+'.public.pem').open('xb') as f:f.write(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        print('Encrypted separate audit key created; configure its public key through a trusted registry.')
    else:
        if not all([args.db,args.portfolio,args.bundle,args.checkpoint]):p.error('export requires db, portfolio, bundle and separately retained checkpoint paths')
        key=serialization.load_pem_private_key(Path(args.key).read_bytes(),password)
        export_bundle(args.db,args.portfolio,key,args.bundle,args.checkpoint)
        print('Bundle and signed local checkpoint written. Retain the checkpoint independently of untrusted bundle copies.')


if __name__=='__main__':main()
