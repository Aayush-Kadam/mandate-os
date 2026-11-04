"""M3 full named regressions, idempotency and successful execution benchmark."""
from dataclasses import replace,asdict
from datetime import timedelta
from decimal import Decimal as D
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from m3_support import setup,executor,intent,NOW
from campaign_m3 import peak_memory

OUT=Path('results/m3')


def regressions():
    start=time.perf_counter();suite=unittest.defaultTestLoader.discover('tests')
    with (OUT/'tests-final.txt').open('w') as stream:
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    report={'executed':result.testsRun,'passed':result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
            'failed':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'runtime_seconds':time.perf_counter()-start}
    (OUT/'tests.json').write_text(json.dumps(report,indent=2));print(report,flush=True)
    if not result.wasSuccessful():raise AssertionError('named regressions failed')
    env=os.environ.copy();env['MANDATE_M2_RESULTS']=str(OUT/'m2-regression')
    with (OUT/'m2-regression-console.txt').open('w') as stream:
        subprocess.run([sys.executable,'campaign_m2.py'],env=env,stdout=stream,stderr=subprocess.STDOUT,check=True)
    with (OUT/'m1r-regression-console.txt').open('w') as stream:
        subprocess.run([sys.executable,'-c',"from acceptance_m1r import run; raise SystemExit(not run('results/m3/m1r-acceptance.json'))"],stdout=stream,stderr=subprocess.STDOUT,check=True)


def idempotency():
    start=time.perf_counter();reports=[]
    with tempfile.TemporaryDirectory() as directory:
        for case in ['buy','sell','denied','expired','reserved_restart','committed_revoked']:
            path=Path(directory)/(case+'.sqlite');owner,e,public=setup(path);i=intent()
            if case=='sell':i=replace(i,side='SELL')
            if case=='denied':i=replace(i,quantity=250)
            if case=='expired':i=replace(i,expires_at='2026-11-04T12:00:00Z')
            if case=='reserved_restart':e.propose(i,'KEY');e=executor(path,public)
            first=e.submit(i,'KEY');before=e.inspect()
            if case=='committed_revoked':owner.revoke('MND-002',1)
            outcomes=[]
            for n in range(100):
                retry=executor(path,public) if n%2 else e
                r=retry.submit(i,'KEY');assert r==first,(case,r,first);outcomes.append(r['status'])
            for n in range(10):assert e.submit(replace(i,quantity=i.quantity+n+1),'KEY')['status']=='CONFLICT'
            after=e.inspect()
            assert after['state']==before['state'] and after['fees_total']==before['fees_total']
            assert len([x for x in after['events'] if x['kind']=='FILL'])==len([x for x in before['events'] if x['kind']=='FILL'])
            reports.append({'case':case,'first_result':first,'identical_retries':100,'conflicts':10,'passed':True,
                            'final_cash':str(after['state'].cash.total),'fills':sum(x['kind']=='FILL' for x in after['events'])})
    report={'cases':6,'submit_attempts':666,'setup_proposals':1,'identical_retries':600,'conflicting_retries':60,
            'failures':0,'runtime_seconds':time.perf_counter()-start,'results':reports}
    (OUT/'idempotency.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='results'},flush=True)


def benchmark():
    start=time.perf_counter();latencies=[]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'benchmark.sqlite';_,e,_=setup(path,updates={'max_concentration':'1'})
        for n in range(200):
            i=intent(f'BENCH-{n}',quantity=1);t=time.perf_counter_ns();r=e.submit(i,'K'+str(n))
            latencies.append((time.perf_counter_ns()-t)/1e6);assert r['status']=='COMMITTED'
        info=e.inspect();assert sum(x['kind']=='FILL' for x in info['events'])==200
        ordered=sorted(latencies)
        report={'samples':200,'unique_successful_fills':200,'p50_execution_ms':statistics.median(ordered),
                'p95_execution_ms':ordered[190],'max_execution_ms':max(ordered),'timed_total_ms':sum(ordered),
                'elapsed_seconds':time.perf_counter()-start,'peak_process_working_set_bytes':peak_memory(),
                'database_bytes':path.stat().st_size,'positions':len(info['state'].positions),'quotes':len(info['market'].prices),
                'methodology':'serial unique submit() calls including authority, two writer transactions, reservation, final risk revalidation, financial+audit+result persistence; no duplicate cache hits; clock fixed to synthetic NOW'}
    (OUT/'execution-benchmark.json').write_text(json.dumps(report,indent=2));print(report,flush=True)


if __name__=='__main__':
    regressions();idempotency();benchmark()
    base=json.loads((OUT/'environment-baseline.json').read_text())
    checks={name:hashlib.sha256(Path(name).read_bytes()).hexdigest()==h for name,h in base['historical_hashes'].items()}
    (OUT/'preservation.json').write_text(json.dumps(checks,indent=2));assert all(checks.values())
