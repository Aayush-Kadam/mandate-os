"""Verifier-only bounded profiling; no production module imports."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import statistics
import time
from evidence_format import loads
from .engine import verify


def main():
    p=argparse.ArgumentParser();p.add_argument('--bundle',required=True);p.add_argument('--trust',required=True);p.add_argument('--checkpoint',required=True);p.add_argument('--runs',type=int,default=3);args=p.parse_args()
    if not 1<=args.runs<=100:raise ValueError('bounded sample count')
    start=time.perf_counter();raw=Path(args.bundle).read_bytes();bundle=loads(raw);trust=loads(Path(args.trust).read_bytes());checkpoint=loads(Path(args.checkpoint).read_bytes());parse=time.perf_counter()-start
    latencies=[];last=None
    for _ in range(args.runs):
        tick=time.perf_counter();last=verify(bundle,trust,checkpoint);latencies.append(time.perf_counter()-tick)
        if last['verdict']!='VERIFIED':print(json.dumps(last));return 2
    class C(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
    c=C();c.cb=ctypes.sizeof(c);ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(C),wintypes.DWORD]
    ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
    print(json.dumps({'verdict':'VERIFIED','bytes':len(raw),'records':last['records'],'decisions':last['decisions'],'runs':args.runs,'parse_seconds':parse,
         'p50_seconds':statistics.median(latencies),'p95_seconds':sorted(latencies)[int(.95*len(latencies))],'max_seconds':max(latencies),
         'decision_verifications_per_second':last['decisions']*args.runs/sum(latencies),'chain_seconds_last':last['chain_seconds'],
         'replay_seconds_last':last['replay_seconds'],'peak_process_working_set_bytes':c.peak if ok else None},sort_keys=True));return 0


if __name__=='__main__':raise SystemExit(main())
