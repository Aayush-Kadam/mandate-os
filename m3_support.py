"""Isolated simulation test fixtures; never exposes a retained owner key to workers."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from mandate_os.authority import new_owner_key
from mandate_os.lifecycle import OwnerAuthority,AuthorityReader,key_id
from mandate_os.fixtures import million,draft_v2,NOW
from mandate_os.risk import RiskLimit
from mandate_os.schema import stamp
from mandate_os.transactions import TransactionExecutor,ExecutableIntent,initialize_transactions,bootstrap_portfolio
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def setup(path,updates=None,state=None,policy=None,clock=lambda:NOW):
    initialize_transactions(path);key=new_owner_key();draft=draft_v2()
    if updates:draft.update(updates)
    owner=OwnerAuthority(path,key,'OWNER',clock);owner.approve(draft,lambda text,d:'APPROVE '+d)
    s,snap=million()
    if state is not None:s=state
    bootstrap_portfolio(path,s,snap,policy or RiskLimit())
    public=key.public_key().public_bytes_raw().hex()
    return owner,executor(path,public,clock=clock),public


def executor(path,public,clock=lambda:NOW,**kw):
    k=Ed25519PublicKey.from_public_bytes(bytes.fromhex(public))
    reader=AuthorityReader(path,{('OWNER',key_id(k)):k},clock)
    return TransactionExecutor(path,reader,'OWNER','AGENT','PORT',**kw)


def intent(name='ORDER',**kw):
    p=dict(intent_id=name,portfolio_id='PORT',agent_id='AGENT',mandate_id='MND-002',mandate_version=1,
           instrument_id='COMPANY-A',issuer_id='ISSUER-A',side='BUY',quantity=80,
           minimum_price='99',maximum_price='101',expires_at=stamp(NOW+timedelta(minutes=2)),authorization_id='AUTH-'+name)
    p.update(kw);return ExecutableIntent(**p)
