from datetime import datetime,timezone
from pathlib import Path
from mandate_os.authority import new_owner_key
from mandate_os.lifecycle import initialize,OwnerAuthority,AuthorityReader,key_id
from mandate_os.gateway import Gateway
from mandate_os.core import Simulator

NOW=datetime(2026,11,4,12,tzinfo=timezone.utc)


def draft():
    return dict(schema_version=1,mandate_id='MND-001',version=1,owner_id='OWNER',
                agent_id='AGENT',portfolio_id='PORT',currency='USD',actions=['BUY','SELL'],
                instruments=['COMPANY-A'],issuers=['ISSUER-A'],venues=['SIM-A'],
                max_concentration='0.05',max_order_usd='35000.00',minimum_cash_usd='50000.00',
                allow_leverage=False,allow_short_selling=False,
                effective_at='2026-11-04T12:00:00Z',expires_at='2026-12-01T00:00:00Z')


def confirm(text,d):
    return 'APPROVE '+d


def setup(path,clock=lambda:NOW):
    initialize(path);k=new_owner_key();trusted={('OWNER',key_id(k.public_key())):k.public_key()}
    owner=OwnerAuthority(path,k,'OWNER',clock)
    reader=AuthorityReader(path,trusted,clock)
    return owner,reader


def approved_simulator(directory):
    path=Path(directory)/'authority.sqlite';owner,reader=setup(path)
    owner.approve(draft(),confirm)
    return Simulator(Gateway(reader,'OWNER','AGENT','PORT'),'MND-001',1)
