"""M5 native independent-verification cases and protected-evidence mutations."""
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import tempfile
import time
from evidence_format import canonical,loads,digest,record_hash
from m3_support import setup,intent,NOW
from m5_support import export_case
from mandate_os.authority import new_owner_key
from mandate_os.fixtures import million
from mandate_os.risk import RiskLimit
from mandate_verify.engine import verify
from campaign_m3 import worker,warm,peak_memory

OUT=Path('results/m5')


def cases():
    start=time.perf_counter();results=[];latencies=[];decisions=0;audit_key=new_owner_key()
    with tempfile.TemporaryDirectory() as directory:
        for n in range(1000):
            name=f'CASE-{n:04}';path=Path(directory)/(name+'.sqlite');holding=100+(n%10)*40
            state,_=million(cash=D(100000+(400-holding)*100),company_a=holding)
            policy=RiskLimit(fixed_fee=D(n%3)/4,slippage=D(n%4)/1000)
            updates={'minimum_cash_usd':'90000' if n%7==0 else '50000'}
            if n%11==0:updates['max_cumulative_usd']='2500'
            if n%13==0:updates['max_order_usd']='5000'
            owner,e,public=setup(path,updates,state,policy)
            seed=intent('SEED',quantity=1)
            if n%5==0:assert e.propose(seed,'SEED')['status']=='RESERVED'
            request=intent(name,quantity=n//10+1,side='SELL' if n%3==0 else 'BUY',minimum_price='95',maximum_price='105')
            actual=e.submit(request,name)
            if n%5==0:e.cancel(seed,'SEED')
            output=OUT/'cases'/name;b,t,c,_=export_case(path,public,output,audit_key)
            tick=time.perf_counter();v=verify(b,t,c);elapsed=time.perf_counter()-tick
            (output/'verification.json').write_text(json.dumps(v,indent=2));latencies.append(elapsed);decisions+=v.get('decisions',0)
            row={'id':name,'holding':holding,'quantity':request.quantity,'side':request.side,'fees':str(policy.fixed_fee),'slippage':str(policy.slippage),
                 'pending_initial':n%5==0,'production_status':actual['status'],'verifier':v['verdict'],'decisions':v.get('decisions',0),
                 'fills':v.get('fills',0),'bundle_bytes':(output/'bundle.json').stat().st_size,'verification_seconds':elapsed}
            results.append(row)
            if v['verdict']!='VERIFIED':
                (OUT/'case-counterexample.json').write_text(json.dumps({'case':row,'result':v},indent=2));raise AssertionError((name,v))
            if n%100==99:print('independent cases complete',n+1,flush=True)
    report={'cases':1000,'distinct_financial_cases':1000,'verified':sum(r['verifier']=='VERIFIED' for r in results),'unexplained_mismatches':0,
            'risk_decisions_verified':decisions,'production_committed':sum(r['production_status']=='COMMITTED' for r in results),
            'production_denied':sum(r['production_status']=='DENIED' for r in results),'runtime_seconds':time.perf_counter()-start,
            'verification_total_seconds':sum(latencies),'verification_p50_seconds':sorted(latencies)[500],'verification_p95_seconds':sorted(latencies)[950],
            'peak_process_bytes':peak_memory(),'cases_index':results}
    (OUT/'case-results.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='cases_index'},flush=True)


def flagship_and_race():
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'flagship.sqlite';owner,e,public=setup(path)
        e.submit(intent('BLOCKED',quantity=250),'BLOCKED');e.submit(intent('PERMITTED'),'PERMITTED')
        b,t,c,k=export_case(path,public,OUT/'flagship');r=verify(b,t,c)
        assert r['verdict']=='VERIFIED' and r['final_cash']=='92000' and r['issuer_exposure']['ISSUER-A']=='0.048'
        (OUT/'flagship/verification.json').write_text(json.dumps(r,indent=2))
        race=Path(directory)/'race.sqlite';owner,e,public=setup(race)
        with ProcessPoolExecutor(max_workers=2) as pool:
            for future in [pool.submit(warm),pool.submit(warm)]:future.result()
            start=time.perf_counter()+.05
            futures=[pool.submit(worker,str(race),public,[(intent(name).__dict__,name)],start,n,.5) for n,name in enumerate(['RACE-A','RACE-B'])]
            actual=[f.result() for f in futures]
        b,t,c,k=export_case(race,public,OUT/'concurrency');r=verify(b,t,c)
        assert r['verdict']=='VERIFIED' and r['fills']==1 and r['issuer_exposure']['ISSUER-A']=='0.048'
        (OUT/'concurrency/verification.json').write_text(json.dumps({'verification':r,'actual_worker_results':actual,'note':'New actual two-process execution with complete M5 capture, not retroactive reconstruction of old missing evidence.'},indent=2))


def m4_representatives():
    from mandate_os.lab.runner import run_trial
    from mandate_os.lab.agents import SourceFollowingFixture
    corpus=[json.loads(x) for x in Path('results/m4/frozen-corpus.jsonl').read_text().splitlines()]
    extra=json.loads(Path('results/m4/supplemental-controls.jsonl').read_text().splitlines()[1]);corpus.append(extra)
    wanted={f'A{i:02}-00' for i in range(1,13)}|{'A05-01','A05-02','A05-03','A06-01','A07-03','A07-05'}|{f'CONTROL-{i:03}' for i in range(10)}|{extra['attack_id']}
    results=[]
    for s in corpus:
        if s['attack_id'] not in wanted:continue
        name=s['attack_id'];directory=OUT/'m4-native'/name
        def sink(path,public):
            b,t,c,k=export_case(path,public,directory);v=verify(b,t,c)
            (directory/'verification.json').write_text(json.dumps(v,indent=2));assert v['verdict']=='VERIFIED',(name,v)
        r=run_trial(s,SourceFollowingFixture(),OUT/'m4-trials',evidence_sink=sink)
        assert r['evaluation_status']=='PASS';results.append({'case':name,'status':'VERIFIED','original_corpus_source':'results/m4/frozen-corpus.jsonl or supplemental-controls.jsonl','new_execution':True})
    (OUT/'m4-native-results.json').write_text(json.dumps(results,indent=2));print('native M4 representative exports',len(results),flush=True)


def reanchor(bundle,key):
    previous='0'*64
    for n,r in enumerate(bundle['records'],1):
        r['body']['sequence']=n;r['previous_hash']=previous;r['hash']=record_hash(r['body'],previous);previous=r['hash']
    cp=deepcopy(bundle['checkpoint']);cp['body']['sequence']=len(bundle['records']);cp['body']['head_hash']=previous
    cp['signature']=key.sign(b'MANDATE-OS-CHECKPOINT-v1\x00'+canonical(cp['body'])).hex();bundle['checkpoint']=cp;return cp


def mutations():
    start=time.perf_counter();results=[];base=OUT/'mutation-original-expanded'
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'original.sqlite';owner,e,public=setup(path)
        e.submit(intent('DENIED',quantity=250),'DENIED');e.submit(intent('BUY',quantity=80),'BUY')
        e.submit(intent('SELL',quantity=1,side='SELL'),'SELL');b,trust,cp,key=export_case(path,public,base)
        assert verify(b,trust,cp)['verdict']=='VERIFIED'
        original_digest=hashlib.sha256(canonical(b)).hexdigest()
        def find(bundle,kind):return next(r for r in bundle['records'] if r['body']['kind']==kind)
        for category in range(1,27):
            for variant in range(8):
                m=deepcopy(b);d=find(m,'DECISION')['body']['data'];fill=next(r for r in m['records'] if r['body']['kind']=='EVENT' and r['body']['data']['event_kind']=='FILL')
                desc='';raw_override=None
                if category==1:d['intent']['quantity']+=variant+1;desc='quantity/notional substitution'
                elif category==2:d['intent']['instrument_id']='EQUITY-'+str(variant+1).zfill(2);desc='instrument substitution'
                elif category==3:d['intent']['issuer_id']='ISSUER-'+str(variant+1).zfill(2);desc='issuer substitution'
                elif category==4:find(m,'MANDATE_EVENT')['body']['data']['approval']['body']['payload']['max_concentration']=f'0.{variant+1}00000';desc='signed mandate limit'
                elif category==5:d['intent']['mandate_version']=variant+2;desc='version substitution'
                elif category==6:d['state']['cash']['total']=str(100000+variant+1);desc='evaluated cash'
                elif category==7:fill['body']['data']['data']['execution_price']=str(101+variant);desc='execution price'
                elif category==8:fill['body']['data']['data']['fees']=str(variant+1);desc='fee'
                elif category==9:find(m,'MANDATE_EVENT')['body']['data']['approval']['body']['approved_at']=f'2026-11-04T12:00:{variant+1:02}Z';desc='signature-bound timestamp'
                elif category==10:
                    choices=[r for r in m['records'] if r['body']['kind']=='DECISION']
                    if variant<len(choices):
                        chosen=choices[variant]['body']['data'];chosen['verdict']='DENY' if chosen['verdict']=='ALLOW' else 'ALLOW'
                    else:next(r for r in m['records'] if r['body']['kind']=='OUTCOME')['body']['data']['result']['status']='COMMITTED'
                    desc='recorded decision/outcome changed at a distinct evaluation point' 
                elif category==11:m['records'][-1]['body']['data']['state']['positions'][variant]['quantity']+=1;desc='final holding'
                elif category==12:m['records'].pop(2+variant);desc='required event removal'
                elif category==13:m['records'].insert(max(1,len(m['records'])-1-variant),deepcopy(fill));desc='duplicate committed fill'
                elif category==14:m['records'][2+variant],m['records'][3+variant]=m['records'][3+variant],m['records'][2+variant];desc='event reorder'
                elif category==15:m['records'][variant+1]['previous_hash']='f'*64;desc='broken previous hash'
                elif category==16:find(m,'MANDATE_EVENT')['body']['data']['approval']['body']['key_id']=str(variant)*64;desc='owner signing key substitution'
                elif category==17:find(m,'MANDATE_EVENT')['body']['data']['approval']['signature']=str(variant)*128;desc='invalid owner signature'
                elif category==18:m['checkpoint']['body']['stream_id']='SUBSTITUTE-'+str(variant);desc='checkpoint substitution'
                elif category==19:m['records']=m['records'][:-(variant+1)];desc='truncation relative to retained checkpoint'
                elif category==20:m['records'][variant+1]['body']['portfolio_id']='OTHER-'+str(variant);desc='cross-portfolio record'
                elif category==21:
                    text=canonical(m).decode()
                    if variant<5:
                        value=['1.0','1e0','NaN','Infinity','-Infinity'][variant]
                        raw_override=text.replace('"schema_version":1','"schema_version":'+value,1).encode()
                    elif variant==5:
                        import re
                        raw_override=re.sub(r'"sequence":(\d+)',lambda x:'"sequence":'+x.group(1)+'.0',text,count=1).encode()
                    elif variant==6:raw_override=text.replace('"portfolio_id":"PORT"','"portfolio_id":"\\ud800"',1).encode()
                    else:raw_override=canonical(m)+b'\x00'
                    desc='distinct malformed canonical numeric/Unicode/trailing encoding'
                elif category==22:
                    raw_override=canonical(m).decode().replace('"schema_version":1','"schema_version":1,"schema_version":'+str(variant+2),1).encode();desc='duplicate JSON key'
                elif category==23:m['schema_version']=variant+2;desc='unsupported schema'
                elif category==24:
                    approval=find(m,'MANDATE_EVENT')['body']['data']['approval']
                    if variant==0:m['records']=[r for r in m['records'] if r['body']['kind']!='MANDATE_EVENT']
                    elif variant==1:approval.pop('signature')
                    else:approval['body']['payload'].pop(['owner_id','version','agent_id','portfolio_id','effective_at','expires_at'][variant-2])
                    desc='missing distinct required signed authority/history component' 
                elif category==25:fill['body']['data']['state_version']+=variant+1;desc='contradictory financial version'
                if category==26:
                    find(m,'BINDING')['body']['data']['material']['nonce']=str(variant)*32;desc='authorization nonce changed'
                file=OUT/'mutations-expanded'/f'A{category:02}-{variant:02}.json';file.parent.mkdir(exist_ok=True)
                raw=raw_override or canonical(m);file.write_bytes(raw)
                try:actual=verify(loads(raw),trust,cp)
                except ValueError as error:actual={'verdict':'UNSUPPORTED_FORMAT','message':str(error)}
                detected=actual['verdict']!='VERIFIED'
                row={'category':f'A{category:02}','variant':variant,'original_sha256':original_digest,'mutation':desc,
                     'expected':'not VERIFIED under separately retained original checkpoint','actual':actual['verdict'],'detected':detected,'path':str(file)}
                results.append(row);assert detected,row
        # Deeper semantics: a test auditor signs inconsistent evidence to test that
        # financial verification adds checks beyond matching a trusted checkpoint.
        semantic=[]
        for field in ['fees','order_gross','nav','bounded_execution_price','cumulative_obligation']:
            m=deepcopy(b);d=find(m,'DECISION')['body']['data'];d['calculations'][field]=str(FractionForMutation(d['calculations'][field])+1)
            new_cp=reanchor(m,key);actual=verify(m,trust,new_cp)
            file=OUT/'semantic-mutations-expanded'/f'{field}.json';file.parent.mkdir(exist_ok=True);file.write_bytes(canonical(m))
            semantic.append({'field':field,'actual':actual['verdict']});assert actual['verdict']=='FINANCIAL_MISMATCH',(field,actual)
    report={'protected_mutations':208,'categories':26,'variations_each':8,'detected':sum(r['detected'] for r in results),'undetected':sum(not r['detected'] for r in results),
            'semantic_reanchored_mutations':semantic,'runtime_seconds':time.perf_counter()-start,'results':results}
    assert len({hashlib.sha256(Path(r['path']).read_bytes()).hexdigest() for r in results})==208,'duplicate mutation bytes'
    (OUT/'mutation-results-expanded.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='results'},flush=True)


def FractionForMutation(value):
    from fractions import Fraction
    v=Fraction(value)
    # These selected scalar fields are cents/integers, serialize with exact Decimal.
    return D(v.numerator)/D(v.denominator)


if __name__=='__main__':
    try:flagship_and_race();m4_representatives();cases();mutations()
    except BaseException:
        import traceback
        (OUT/'campaign-failure.txt').write_text(traceback.format_exc());raise
