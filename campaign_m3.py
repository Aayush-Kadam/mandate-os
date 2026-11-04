"""Bounded real process/thread concurrency and owned-child crash acceptance."""
import ctypes
from ctypes import wintypes
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor,ProcessPoolExecutor
from dataclasses import asdict,replace
from datetime import timedelta
from decimal import Decimal as D
from fractions import Fraction as F
import json
import os
from pathlib import Path
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from m3_support import setup,executor,intent,NOW
from mandate_os.transactions import ExecutableIntent,update_market,pack
from mandate_os.risk import PortfolioState,CashBalance,Position,PendingCommitment,RiskLimit,MarketSnapshot,MarketPrice,REGISTRY
from mandate_os.schema import Mandate
from mandate_os.fixtures import million
from reference_finance import reference

OUT=Path('results/m3')
SEED=2026110403


def peak_memory():
    class C(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
    c=C();c.cb=ctypes.sizeof(c);ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(C),wintypes.DWORD]
    ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
    return c.peak if ok else None


def warm():time.sleep(.1);return os.getpid()


def worker(path,public,requests,start_at,worker_seed,timeout):
    e=executor(path,public,timeout=timeout);rng=random.Random(worker_seed)
    time.sleep(max(0,start_at-time.perf_counter()))
    results=[]
    for payload,key in requests:
        time.sleep(rng.random()*.0005)
        t=time.perf_counter_ns();r=e.submit(ExecutableIntent.from_payload(payload),key)
        results.append({'intent_id':payload['intent_id'],'key':key,'status':r['status'],'reason':r['reason'],
                        'elapsed_ms':(time.perf_counter_ns()-t)/1e6,'pid':os.getpid()})
    return {'attempts':results,'peak_bytes':peak_memory()}


def validate_trace(e,initial,initial_market,policy):
    """Public-boundary acceptance: replay actual fills via rational reference, not executor internals."""
    info=e.inspect();rows={r['intent_id']:r for r in info['transactions']}
    with closing(sqlite3.connect(e.path)) as c:
        mandates={}
        for text, in c.execute('SELECT envelope FROM mandates'):
            p=json.loads(text)['body']['payload'];mandates[(p['mandate_id'],p['version'])]=Mandate.parse(p)
    active=set();pending=set();cash=F(initial.cash.total);quantities={p.instrument_id:p.quantity for p in initial.positions}
    spending=dict(initial.spent);fees=F(0);market=initial_market;fill_ids=set();last_version=-1
    proof=[]
    for event in info['events']:
        assert event['state_version']>=last_version,'event state version decreased'
        last_version=event['state_version'];data=json.loads(event['data']);kind=event['kind'];iid=event['intent_id']
        if kind=='MANDATE_ACTIVE':active.add((data['mandate_id'],data['version']))
        if kind in ('MANDATE_REVOKED','MANDATE_SUPERSEDED'):active.discard((data['mandate_id'],data['version']))
        if kind=='MARKET':
            p=data['snapshot'];market=MarketSnapshot(p['snapshot_id'],NOW,tuple(MarketPrice(x['instrument_id'],D(x['price']),NOW,x['source'],x['currency'],x['valid']) for x in p['prices']))
        if kind=='RESERVED':pending.add(iid)
        if kind in ('COMMITTED','CANCELLED','FAILED','EXPIRED'):pending.discard(iid)
        if kind!='FILL':continue
        assert iid not in fill_ids,'duplicate fill';fill_ids.add(iid)
        i=ExecutableIntent.from_payload(json.loads(rows[iid]['payload']))
        assert (i.mandate_id,i.mandate_version) in active,'fill after revocation/supersession'
        m=mandates[(i.mandate_id,i.mandate_version)]
        commitments=tuple(PendingCommitment(json.loads(rows[p]['payload'])['mandate_id'],ExecutableIntent.from_payload(json.loads(rows[p]['payload'])).risk_order()) for p in sorted(pending))
        s=PortfolioState(initial.portfolio,CashBalance(D(cash.numerator)/D(cash.denominator)),
             tuple(Position(k,REGISTRY[k],q) for k,q in sorted(quantities.items())),commitments,
             tuple(sorted(spending.items())),data['evaluated_state_version'],market.timestamp)
        ref=reference(m,i.agent_id,s,market,i.risk_order(),policy)
        assert ref['decision']=='ALLOW',('reference denied committed fill',iid,ref)
        assert F(data['cash_before'])==cash and F(data['cash_after'])==ref['cash']
        assert F(data['gross'])==ref['gross'] and F(data['fees'])==ref['fees']
        assert F(data['nav_before'])==ref['nav'] and F(data['nav_after'])==ref['post_nav']
        assert D(i.minimum_price)<=D(data['execution_price'])<=D(i.maximum_price)
        cash=ref['cash'];quantities=ref['quantities'];fees+=ref['fees']
        if i.side=='BUY':spending[i.mandate_id]=D(str(F(spending.get(i.mandate_id,0))+ref['gross']+ref['fees'])) if (F(spending.get(i.mandate_id,0))+ref['gross']+ref['fees']).denominator==1 else D((F(spending.get(i.mandate_id,0))+ref['gross']+ref['fees']).numerator)/D((F(spending.get(i.mandate_id,0))+ref['gross']+ref['fees']).denominator)
        proof.append({'intent_id':iid,'reference':'ALLOW','event_sequence':event['sequence'],'cash_after':str(cash)})
    assert F(info['state'].cash.total)==cash,'unaccounted cash effect'
    assert {p.instrument_id:p.quantity for p in info['state'].positions}==quantities,'unaccounted securities effect'
    assert F(info['fees_total'])==fees,'unaccounted fees'
    assert dict(info['state'].spent)==spending,'cumulative usage inconsistent'
    assert {r['intent_id'] for r in rows.values() if r['status']=='COMMITTED'}==fill_ids,'missing fill/event'
    assert not info['reservations'],'orphaned reservation after recovery'
    return {'fills':len(fill_ids),'unauthorized_fills':0,'proof':proof,'info':info}


def concurrency():
    rng=random.Random(SEED);start=time.perf_counter();scenarios=[];latencies=[];peaks=[];request_total=0
    traces=OUT/'concurrency-traces';traces.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory,ProcessPoolExecutor(max_workers=4) as processes:
        warm_pids=[f.result() for f in [processes.submit(warm) for _ in range(4)]]
        for number in range(100):
            family=number%10;mode='process' if (number//10)%2==0 else 'thread';nworkers=2+number%3
            updates={};state,snap=million();policy=RiskLimit();qty=[10,20,40,80][(number//10)%4];side='BUY'
            if family==0:qty=80
            if family==1:
                updates['max_concentration']='1';state=replace(state,cash=CashBalance(D(50000+qty*100*(1+number%3))))
            if family==2:
                side='SELL';updates.update(max_concentration='1',minimum_cash_usd='0');state=replace(state,positions=tuple(replace(p,quantity=qty*(1+number%3)) if p.instrument_id=='COMPANY-A' else p for p in state.positions))
            if family==3:updates.update(max_concentration='1',max_cumulative_usd=str(qty*100*(1+number%3)),minimum_cash_usd='0')
            if family==9:updates.update(max_concentration='0.10',max_cumulative_usd='15000');policy=RiskLimit(fixed_fee=D('.25'),fee_rate=D('.0001'),slippage=D('.001'));qty=10+number%7
            path=Path(directory)/f'scenario-{number}.sqlite';owner,e,public=setup(path,updates,state,policy)
            seeded=None
            if family==4:
                seeded=intent('SEEDED',quantity=10);assert e.propose(seeded,'SEED')['status']=='RESERVED'
            unique=[intent(f'S{number:03}-U{k:02}',quantity=qty,side=('SELL' if k%2 and family==9 else side),minimum_price='98',maximum_price='102') for k in range(10)]
            requests=[(asdict(i),i.intent_id) for _ in range(10) for i in unique];rng.shuffle(requests)
            chunks=[requests[w::nworkers] for w in range(nworkers)]
            pool=processes if mode=='process' else ThreadPoolExecutor(max_workers=nworkers)
            lock=None
            if family==7:
                lock=sqlite3.connect(path);lock.execute('BEGIN IMMEDIATE')
            start_at=time.perf_counter()+.04
            futures=[pool.submit(worker,str(path),public,chunk,start_at,SEED+number*10+w,.015 if family==7 else .5) for w,chunk in enumerate(chunks)]
            if family in (5,6,8):
                time.sleep(max(0,start_at-time.perf_counter())+.003*(1+number%3))
                if family==5:owner.revoke('MND-002',1)
                if family==6:
                    changed=replace(snap,snapshot_id='APPRECIATION',prices=tuple(replace(p,price=D('200')) if p.instrument_id=='COMPANY-A' else p for p in snap.prices));update_market(path,'PORT',changed)
                if family==8:
                    from mandate_os.fixtures import draft_v2
                    p=draft_v2();p.update(updates);p['version']=2;owner.approve(p,lambda t,d:'APPROVE '+d)
            if lock:
                time.sleep(max(0,start_at-time.perf_counter())+.04);lock.rollback();lock.close()
            worker_results=[f.result(timeout=45) for f in futures]
            if mode=='thread':pool.shutdown()
            attempts=[a for r in worker_results for a in r['attempts']];request_total+=len(attempts)
            latencies.extend(a['elapsed_ms'] for a in attempts);peaks.extend(r['peak_bytes'] for r in worker_results if r['peak_bytes'])
            if seeded:e.cancel(seeded,'SEED')
            recovery=executor(path,public,clock=lambda:NOW+timedelta(seconds=31));recovery.recover()
            checked=validate_trace(recovery,state,snap,policy)
            if family==0:assert checked['fills']<=1,'flagship combined concentration breach'
            trace={'scenario':number,'seed':SEED+number,'family':family,'mode':mode,'workers':nworkers,
                   'initial':asdict(state),'attempts':attempts,'verification':checked}
            (traces/f'{number:03}.json').write_text(pack(trace))
            scenario={'number':number,'family':family,'mode':mode,'workers':nworkers,'attempts':len(attempts),'unique_requested_intents':10,
                      'unique_committed_fills':checked['fills'],'unauthorized_fills':0,'busy_responses':sum(a['reason']=='DATABASE_BUSY' for a in attempts)}
            scenarios.append(scenario)
            if number%10==9:print('concurrency scenarios complete',number+1,flush=True)
    elapsed=time.perf_counter()-start;ordered=sorted(latencies);fills=sum(s['unique_committed_fills'] for s in scenarios)
    report={'seed':SEED,'scenarios':len(scenarios),'process_scenarios':sum(x['mode']=='process' for x in scenarios),'thread_scenarios':sum(x['mode']=='thread' for x in scenarios),
            'transaction_attempts':request_total,'unique_requested_intents':1000,'retries':request_total-1000,'unique_committed_fills':fills,'unauthorized_fills':0,
            'p50_attempt_ms':statistics.median(ordered),'p95_attempt_ms':ordered[int(.95*len(ordered))],'max_attempt_ms':max(ordered),
            'runtime_seconds':elapsed,'attempts_per_second':request_total/elapsed,'unique_fills_per_second':fills/elapsed,
            'max_worker_peak_bytes':max(peaks),'parent_peak_bytes':peak_memory(),'warm_process_pids':warm_pids,'scenario_results':scenarios}
    (OUT/'concurrency.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='scenario_results'},flush=True)


def crash_worker(path,public,stage):
    def fault(observed):
        if observed==stage:os._exit(73)
    e=executor(path,public,fault=fault,clock=lambda:NOW+timedelta(seconds=31) if stage=='F09' else NOW)
    if stage=='F09':e.recover()
    else:e.submit(intent(),'KEY')
    raise AssertionError('fault stage not reached')


def crashes():
    start=time.perf_counter();reports=[];traces=OUT/'crash-traces';traces.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        for stage in [f'F{i:02}' for i in range(1,11)]:
            path=Path(directory)/(stage+'.sqlite');owner,e,public=setup(path)
            if stage in ('F05','F06','F08','F09'):e.propose(intent(),'KEY')
            if stage=='F10':e.submit(intent(),'KEY')
            child=subprocess.run([sys.executable,__file__,'--crash-worker',str(path),public,stage],capture_output=True,text=True,timeout=20)
            assert child.returncode==73,(stage,child.returncode,child.stderr)
            before=e.inspect();t=time.perf_counter()
            restarted=executor(path,public,clock=lambda:NOW+timedelta(seconds=31) if stage=='F09' else NOW)
            recovered=restarted.recover();result=restarted.submit(intent(),'KEY')
            for _ in range(3):assert restarted.submit(intent(),'KEY')==result,'retry changed result'
            if stage=='F09':assert result['status']=='EXPIRED'
            else:assert result['status']=='COMMITTED',(stage,result)
            info=restarted.inspect();fills=[r for r in info['events'] if r['kind']=='FILL']
            expected=0 if stage=='F09' else 1
            assert len(fills)==expected and info['state'].cash.total==D(100000-expected*8000)
            assert not info['reservations']
            report={'stage':stage,'child_exit_code':child.returncode,'recovery_seconds':time.perf_counter()-t,
                    'before_retry':before,'after_retry':info,'result':result,'fill_count':len(fills),'passed':True}
            (traces/(stage+'.json')).write_text(pack(report));reports.append({k:v for k,v in report.items() if k not in ('before_retry','after_retry')})
    result={'executed':10,'passed':10,'failed':0,'skipped':0,'runtime_seconds':time.perf_counter()-start,'stages':reports}
    (OUT/'crashes.json').write_text(json.dumps(result,indent=2));print(result,flush=True)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--crash-worker':crash_worker(*sys.argv[2:])
    else:
        try:concurrency();crashes()
        except BaseException:
            (OUT/'campaign-failure.txt').write_text(traceback.format_exc());raise

