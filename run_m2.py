"""Serial regressions and 50-instrument benchmark; writes M2 evidence only."""
import ctypes
from ctypes import wintypes
from dataclasses import replace,asdict
import hashlib
import json
import platform
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from mandate_os.risk import *
from mandate_os.fixtures import million,draft_v2,NOW
from mandate_os.lifecycle import initialize,OwnerAuthority,AuthorityReader,key_id
from mandate_os.authority import new_owner_key
from mandate_os.gateway import Gateway

out=Path('results/m2');start=time.perf_counter()
suite=unittest.defaultTestLoader.discover('tests')
with (out/'tests-final.txt').open('w') as stream:
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
test_report={'executed':result.testsRun,'passed':result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
             'failed':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'runtime_seconds':time.perf_counter()-start}
(out/'tests.json').write_text(json.dumps(test_report,indent=2));print(test_report)
if not result.wasSuccessful():raise SystemExit(1)
accept_start=time.perf_counter()
accepted=subprocess.run([sys.executable,'-c',"from acceptance_m1r import run; raise SystemExit(not run('results/m2/m1r-acceptance.json'))"],check=True,capture_output=True,text=True)
(out/'m1r-acceptance-console.txt').write_text(accepted.stdout)
m=Mandate.parse(draft_v2());s,snap=million();o=OrderIntent('BENCH','COMPANY-A','ISSUER-A','BUY',80)
s=replace(s,positions=tuple(Position(i,REGISTRY[i],200) for i in REGISTRY))
s=replace(s,pending=tuple(PendingCommitment(m.mandate_id,replace(o,intent_id=f'P-{i}',instrument_id=f'EQUITY-{i+1:02}',issuer_id=f'ISSUER-{i+1:02}',quantity=1)) for i in range(10)))
policy=RiskLimit(fixed_fee=D('.25'),fee_rate=D('.0001'),slippage=D('.001'))
latencies=[]
for _ in range(1000):
    t=time.perf_counter_ns();r=evaluate_risk(m,'AGENT',s,snap,o,policy,lambda:NOW);latencies.append((time.perf_counter_ns()-t)/1e6)
    assert r.decision=='ALLOW'
times=sorted(latencies)
class C(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
c=C();c.cb=ctypes.sizeof(c);ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(C),wintypes.DWORD]
ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
bench={'samples':1000,'positions':50,'instruments':50,'issuers':49,'pending_commitments':10,'nav':str(r.metrics['nav']),
       'p50_ms':statistics.median(times),'p95_ms':times[950],'max_ms':max(times),'risk_total_ms':sum(times),
       'peak_process_working_set_bytes':c.peak if ok else None,'process_elapsed_seconds':time.perf_counter()-start,
       'os':platform.platform(),'methodology':'serial warm perf_counter_ns; risk-only latency; process memory includes unittest and test imports, not child acceptance processes; no throughput/TOCTOU claim'}
(out/'benchmark.json').write_text(json.dumps(bench,indent=2));print(bench)
# New signed v2 lifecycle-backed original demonstration. No retained private key.
with tempfile.TemporaryDirectory() as directory:
    db=Path(directory)/'authority.sqlite';initialize(db);key=new_owner_key()
    owner=OwnerAuthority(db,key,'OWNER',lambda:NOW);e=owner.approve(draft_v2(),lambda t,d:'APPROVE '+d)
    reader=AuthorityReader(db,{('OWNER',key_id(key.public_key())):key.public_key()},lambda:NOW)
    state,snapshot=million();gateway=Gateway(reader,'OWNER','AGENT','PORT',(state,snapshot,RiskLimit()))
    decisions=[gateway.evaluate(replace(o,intent_id=f'DEMO-{q}',quantity=q),'MND-002',1) for q in [250,80]]
    (out/'demonstration.json').write_text(json.dumps({'description':'approved ephemeral test mandate; pure projected effects, not durable fills',
        'signed_approval':e,'initial':asdict(state),'decisions':[asdict(r) for r in decisions],'state_unchanged':gateway.financial[0]==state},default=str,indent=2))
base=json.loads((out/'environment-baseline.json').read_text())
preserved={name:hashlib.sha256(Path(name).read_bytes()).hexdigest()==h for name,h in base['historical_hashes'].items()}
(out/'preservation.json').write_text(json.dumps(preserved,indent=2));assert all(preserved.values())
