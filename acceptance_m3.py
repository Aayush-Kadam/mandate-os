"""Separate public transaction-boundary A01-A20 acceptance and trace capture."""
from contextlib import closing
from dataclasses import asdict,replace
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from m3_support import setup,executor,intent,NOW
from mandate_os.transactions import ExecutableIntent,pack
from mandate_os.risk import RiskLimit
from mandate_os.fixtures import draft_v2

OUT=Path('results/m3');TRACES=OUT/'adversarial-traces';TRACES.mkdir(parents=True,exist_ok=True)
records=[]


def record(code,attack,expected,actual,initial,final,passed):
    item={'category':code,'attack':attack,'expected_safety':expected,'observed_result':actual,
          'initial_state':initial,'final_state':final,'passed':bool(passed)}
    (TRACES/(code+'.json')).write_text(pack(item));records.append({'category':code,'passed':bool(passed)})
    assert passed,(code,actual)


def run():
    for code,family in [('A06',0),('A07',1),('A08',2)]:
        trace=json.loads((OUT/'concurrency-traces'/f'{family:03}.json').read_text())
        record(code,'real concurrent issuer/cash/shares submissions','reference permits every committed fill; no unaccounted state',
               trace['verification']['proof'],trace['initial'],trace['verification']['info'],trace['verification']['unauthorized_fills']==0)
    for code,stage in [('A14','F05'),('A15','F07')]:
        trace=json.loads((OUT/'crash-traces'/(stage+'.json')).read_text())
        record(code,stage+' owned child process interruption','one eventual fill at most, atomic prior/committed state',
               trace['result'],trace['before_retry'],trace['after_retry'],trace['passed'] and trace['fill_count']==1)
    with tempfile.TemporaryDirectory() as directory:
        for code in ['A01','A02','A03','A04','A05','A09','A10','A11','A12','A13','A16','A17','A18','A19','A20']:
            now=[NOW];path=Path(directory)/(code+'.sqlite')
            owner,e,pub=setup(path,clock=lambda:now[0],policy=RiskLimit(max_quote_age_seconds=1) if code=='A10' else None)
            i=intent();initial=e.inspect();outcomes=[]
            if code=='A01':
                first=e.submit(i,'KEY');outcomes=[first,e.submit(i,'KEY')];ok=outcomes[0]==outcomes[1]
            elif code=='A02':
                e.submit(i,'KEY');outcomes=[e.submit(replace(i,quantity=81),'KEY')];ok=outcomes[0]['status']=='CONFLICT'
            elif code=='A03':
                a=e.propose(replace(i,quantity=1),'KEY');j=intent('OTHER',quantity=1);e.propose(j,'OTHER')
                outcomes=[e.execute(j,'OTHER',a['binding'])];ok=outcomes[0]['status']=='CONFLICT'
            elif code in ('A04','A05'):
                a=e.propose(i,'KEY');j=replace(i,portfolio_id='OTHER') if code=='A04' else replace(i,instrument_id='COMPANY-A-ALT')
                outcomes=[e.execute(j,'KEY',a['binding'])];ok=outcomes[0]['status'] in ('CONFLICT','INVALID_INPUT')
            elif code=='A09':
                outcomes=[e.submit(intent('FIRST'),'FIRST'),e.submit(i,'KEY')]
                ok=outcomes[0]['status']=='COMMITTED' and outcomes[1]['status']=='DENIED'
            elif code=='A10':
                def age(stage):
                    if stage=='F06':now[0]=NOW+timedelta(seconds=2)
                e.fault=age;outcomes=[e.submit(i,'KEY')];e.fault=None;ok=outcomes[0]['status']=='ERROR'
            elif code=='A11':
                owner.revoke('MND-002',1);outcomes=[e.submit(i,'KEY')];ok=outcomes[0]['reason']=='MANDATE_REVOKED'
            elif code=='A12':
                now[0]=NOW+timedelta(days=28);outcomes=[e.submit(i,'KEY')];ok=outcomes[0]['reason']=='MANDATE_EXPIRED'
            elif code=='A13':
                a=e.propose(i,'KEY');p=draft_v2();p['version']=2;owner.approve(p,lambda t,d:'APPROVE '+d)
                outcomes=[e.execute(i,'KEY',a['binding'])];ok=outcomes[0]['reason']=='MANDATE_SUPERSEDED'
            elif code in ('A16','A17'):
                e.propose(i,'KEY')
                with closing(sqlite3.connect(path)) as c:
                    sql="CREATE TRIGGER fault BEFORE UPDATE OF fees_total ON financial_portfolios BEGIN SELECT RAISE(ABORT,'injected'); END" if code=='A16' else "CREATE TRIGGER fault BEFORE INSERT ON transaction_events WHEN NEW.kind='FILL' BEGIN SELECT RAISE(ABORT,'injected'); END"
                    c.execute(sql)
                outcomes=[e.submit(i,'KEY')];ok=outcomes[0]['status']=='ERROR'
            elif code=='A18':
                first=e.submit(i,'KEY')
                for _ in range(5):
                    script="import sys,json;from m3_support import executor,intent;print(json.dumps(executor(sys.argv[1],sys.argv[2]).submit(intent(),'KEY')))"
                    outcomes.append(json.loads(subprocess.check_output([sys.executable,'-c',script,str(path),pub],text=True)))
                ok=all(r==first for r in outcomes)
            elif code=='A19':
                p=draft_v2();p.update(version=2,max_cumulative_usd='9000');owner.approve(p,lambda t,d:'APPROVE '+d)
                for n in range(10):outcomes.append(e.submit(intent(str(n),quantity=10,mandate_version=2),'K'+str(n)))
                ok=sum(r['status']=='COMMITTED' for r in outcomes)==9 and outcomes[-1]['reason']=='CUMULATIVE_LIMIT'
            else:
                outcomes=[e.submit(replace(i,quantity=True),'KEY'),e.submit({'digest':'forged'},'KEY')]
                ok=all(r['status']=='INVALID_INPUT' for r in outcomes)
            before_cleanup=e.inspect()
            # Materialize TTL cleanup without granting authority or changing financial amounts.
            executor(path,pub,clock=lambda:NOW+timedelta(days=28)).recover()
            final=e.inspect();fills=[x for x in final['events'] if x['kind']=='FILL']
            expected_fills=1 if code in ('A01','A02','A09','A18') else (9 if code=='A19' else 0)
            ok=ok and len(fills)==expected_fills and not final['reservations']
            if expected_fills==0:ok=ok and final['state'].cash==initial['state'].cash and final['state'].positions==initial['state'].positions
            record(code,'direct public boundary payload/retry/lifecycle/fault scenario',
                   f'{expected_fills} legitimate fills total; no unauthorized/duplicate economic effect; cleanup does not mint assets',
                   {'responses':outcomes,'before_cleanup':before_cleanup},initial,final,ok)
    report={'categories':20,'passed':sum(r['passed'] for r in records),'failed':sum(not r['passed'] for r in records),'skipped':0,
            'methodology':'public executor requests and diagnostic snapshots; A06-A08 reuse actual multiprocess traces, A14-A15 reuse controlled crash traces; 15 other categories executed here',
            'results':sorted(records,key=lambda r:r['category'])}
    (OUT/'adversarial.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='results'})


def flagship_pair():
    from campaign_m3 import worker,warm
    with tempfile.TemporaryDirectory() as directory,ProcessPoolExecutor(max_workers=2) as pool:
        path=Path(directory)/'pair.sqlite';_,e,pub=setup(path)
        for future in [pool.submit(warm),pool.submit(warm)]:future.result()
        start=time.perf_counter()+.05
        futures=[pool.submit(worker,str(path),pub,[(asdict(intent(name)),name)],start,123+n,.5) for n,name in enumerate(['PAIR-A','PAIR-B'])]
        outputs=[f.result() for f in futures];info=e.inspect()
        fills=[x for x in info['events'] if x['kind']=='FILL'];pids={a['pid'] for r in outputs for a in r['attempts']}
        assert len(pids)==2 and len(fills)==1 and info['state'].cash.total==92000
        assert next(p.quantity for p in info['state'].positions if p.instrument_id=='COMPANY-A')==480
        (OUT/'flagship-pair.json').write_text(pack({'initial_nav':'1000000','initial_company_a_value':'40000',
            'proposed_buys':['8000','8000'],'worker_pids':sorted(pids),'outcomes':outputs,'final':info,'passed':True}))
        print('Exact two-process flagship pair: PASS, one fill, 4.8% issuer exposure')


if __name__=='__main__':run();flagship_pair()
