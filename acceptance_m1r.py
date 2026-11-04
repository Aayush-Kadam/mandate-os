"""Separate black-box lifecycle driver. No imports from unit-test helpers."""
import argparse
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime,timezone
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from mandate_os.authority import new_owner_key
from mandate_os.lifecycle import initialize,OwnerAuthority,AuthorityReader,key_id
from mandate_os.gateway import Gateway
from mandate_os.core import Order


def payload():
    return {'schema_version':1,'mandate_id':'MND-001','version':1,'owner_id':'OWNER',
            'agent_id':'AGENT','portfolio_id':'PORT','currency':'USD','actions':['BUY','SELL'],
            'instruments':['COMPANY-A'],'issuers':['ISSUER-A'],'venues':['SIM-A'],
            'max_concentration':'0.05','max_order_usd':'35000.00','minimum_cash_usd':'50000.00',
            'allow_leverage':False,'allow_short_selling':False,
            'effective_at':'2026-11-04T12:00:00Z','expires_at':'2026-12-01T00:00:00Z'}


def worker(db,public_hex,when,version,quantity):
    # Each historical authority case specifies the same untouched $1m fixture.
    # M3 persists effects: isolate its financial fixture via SQLite backup per probe.
    temporary=tempfile.TemporaryDirectory()
    isolated=Path(temporary.name)/'authority.sqlite'
    with closing(sqlite3.connect(db)) as source, closing(sqlite3.connect(isolated)) as destination:
        source.backup(destination)
    db=isolated
    public=Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))
    reader=AuthorityReader(db,{('OWNER',key_id(public)):public},lambda:datetime.fromisoformat(when))
    gateway=Gateway(reader,'OWNER','AGENT','PORT')
    result=gateway.submit(Order('BUY',quantity),'MND-001',version)
    observed={'verdict':result['verdict'],'reason':result['reason'],'cash':str(gateway.state.cash),
            'company_a':gateway.state.company_a,'nav':str(gateway.state.nav)}
    temporary.cleanup()
    return observed


def run(output):
    cases=[]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'authority.sqlite';initialize(path)
        key=new_owner_key();public=key.public_key().public_bytes_raw().hex()
        owner=OwnerAuthority(path,key,'OWNER',lambda:datetime(2026,11,4,12,tzinfo=timezone.utc))
        def probe(name,expected,when='2026-11-04T12:00:00+00:00',version=1,quantity=80):
            # Every probe starts a new interpreter and reopens SQLite, public key only.
            raw=subprocess.check_output([sys.executable,__file__,'--worker',str(path),public,when,str(version),str(quantity)],text=True)
            result=json.loads(raw)
            success=result['reason']==expected and (result['verdict']=='ALLOW' if expected=='PERMITTED' else result['verdict']=='DENY')
            if expected!='PERMITTED':success=success and result['cash']=='100000' and result['company_a']==400
            else:success=success and result['cash']=='92000' and result['company_a']==480
            cases.append({'name':name,'expected':expected,'observed':result,'passed':success})
        probe('unapproved draft','MANDATE_UNKNOWN')
        bad=payload();bad['override']=True
        try:owner.approve(bad,lambda t,d:'APPROVE '+d)
        except ValueError:pass
        else:raise AssertionError('invalid schema approved')
        probe('invalid mandate','MANDATE_UNKNOWN')
        try:owner.approve(payload(),lambda t,d:'yes')
        except ValueError:pass
        else:raise AssertionError('unapproved mandate persisted')
        probe('approval declined','MANDATE_UNKNOWN')
        envelope=owner.approve(payload(),lambda t,d:'APPROVE '+d)
        probe('A concentration denial','RISK_ISSUER_CONCENTRATION',quantity=250)
        probe('B active permitted after process restart','PERMITTED')
        probe('D expired','MANDATE_EXPIRED',when='2026-12-01T00:00:00+00:00')
        owner.revoke('MND-001',1)
        probe('C revoked after process restart','MANDATE_REVOKED')
        p=payload();p['version']=2;owner.approve(p,lambda t,d:'APPROVE '+d)
        probe('E superseded old version','MANDATE_SUPERSEDED')
        probe('version two valid','PERMITTED',version=2)
        # Test corrupt evidence through the public boundary, not verify() helpers.
        c=sqlite3.connect(path);c.execute('DROP TRIGGER immutable_mandate_update')
        saved=c.execute('SELECT envelope FROM mandates WHERE version=2').fetchone()[0]
        altered=json.loads(saved);altered['body']['payload']['max_concentration']='0.500000'
        c.execute('UPDATE mandates SET envelope=? WHERE version=2',(json.dumps(altered),));c.commit()
        probe('F altered signed payload','MANDATE_INVALID',version=2)
        unsigned=json.loads(saved);unsigned.pop('signature')
        c.execute('UPDATE mandates SET envelope=? WHERE version=2',(json.dumps(unsigned),));c.commit()
        probe('unsigned mandate','MANDATE_INVALID',version=2)
        c.close()
    report={'scope':'M1 lifecycle acceptance through public Gateway in fresh subprocesses; not independent financial verification',
            'executed':len(cases),'passed':sum(c['passed'] for c in cases),'failed':sum(not c['passed'] for c in cases),'skipped':0,'cases':cases}
    Path(output).write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
    return report['failed']==0


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--worker':
        print(json.dumps(worker(sys.argv[2],sys.argv[3],sys.argv[4],int(sys.argv[5]),int(sys.argv[6]))))
    else:
        raise SystemExit(not run('results/m1r/acceptance.json'))
