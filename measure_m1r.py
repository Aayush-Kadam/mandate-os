"""Bounded serial timings; synthetic fixture and ephemeral keys only."""
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import statistics
import tempfile
import time
from datetime import datetime,timezone
from acceptance_m1r import payload
from mandate_os.authority import new_owner_key,canonical
from mandate_os.schema import Mandate
from mandate_os.lifecycle import initialize,OwnerAuthority,AuthorityReader,key_id,verify,DOMAIN
from mandate_os.gateway import Gateway
from mandate_os.core import Order


def measured(call,n):
    times=[]
    for _ in range(n):
        start=time.perf_counter_ns();call();times.append((time.perf_counter_ns()-start)/1e6)
    a=sorted(times)
    return {'n':n,'unit':'ms','p50':statistics.median(a),'p95':a[min(n-1,int(n*.95))],'max':max(a),'total_ms':sum(a)}


start=time.perf_counter()
with tempfile.TemporaryDirectory() as directory:
    path=Path(directory)/'measure.sqlite';initialize(path);k=new_owner_key()
    clock=lambda:datetime(2026,11,4,12,tzinfo=timezone.utc)
    owner=OwnerAuthority(path,k,'OWNER',clock);trusted={('OWNER',key_id(k.public_key())):k.public_key()}
    reader=AuthorityReader(path,trusted,clock);e=owner.approve(payload(),lambda t,d:'APPROVE '+d)
    gateway=Gateway(reader,'OWNER','AGENT','PORT')
    results={'validation':measured(lambda:Mandate.parse(payload()),200),
             'ed25519_verification_only':measured(lambda:k.public_key().verify(bytes.fromhex(e['signature']),DOMAIN+canonical(e['body'])),200),
             'signature_plus_schema_verification':measured(lambda:verify(e,trusted),200),
             'authorization_and_permitted_fixture_fill':measured(lambda:Gateway(reader,'OWNER','AGENT','PORT').submit(Order('BUY',80),'MND-001',1),200),
             'authorization_and_financial_denial':measured(lambda:gateway.submit(Order('BUY',250),'MND-001',1),200)}
    version=[1]
    def persist():
        version[0]+=1;p=payload();p['version']=version[0]
        owner.approve(p,lambda t,d:'APPROVE '+d)
    results['approval_sign_verify_and_sqlite_commit']=measured(persist,50)
    def reopen():
        r=AuthorityReader(path,trusted,clock)
        assert r.check('MND-001',version[0],'OWNER','AGENT','PORT')[0]=='ACTIVE'
    results['reopen_and_authority_check']=measured(reopen,50)
class Counters(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
c=Counters();c.cb=ctypes.sizeof(c)
ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
results.update(peak_working_set_bytes=c.peak if ok else None,total_runtime_seconds=time.perf_counter()-start,
               methodology='Single serial Python process; warm per-operation timings, perf_counter_ns, SQLite local disk, no injected delays; signatures include schema, persistence includes approval+signing+prior-verification+commit; not isolated storage latency. No cold-start or throughput extrapolation.')
Path('results/m1r/resource-measurements.json').write_text(json.dumps(results,indent=2));print(json.dumps(results,indent=2))
