import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import time
import unittest
import tempfile
import sys
from dataclasses import asdict
from mandate_os.core import Simulator, Order

root=Path(__file__).parent/'results'/'m1r'/'gate0-replay'
root.mkdir(parents=True,exist_ok=True)
start=time.perf_counter()
suite=unittest.defaultTestLoader.discover('tests',pattern='test_gate0.py')
with (root/'tests.txt').open('w') as stream:
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
sys.path.insert(0,str(Path(__file__).parent/'tests'))
from support import approved_simulator
temporary=tempfile.TemporaryDirectory()
sim=approved_simulator(temporary.name)
inputs=[Order('BUY',250),Order('BUY',80)]
outputs=[sim.submit(o) for o in inputs]
(root/'demo-input.json').write_text(json.dumps([asdict(o) for o in inputs],indent=2))
(root/'demo-output.json').write_text(json.dumps(outputs,default=lambda x:asdict(x) if hasattr(x,'__dataclass_fields__') else str(x),indent=2))
temporary.cleanup()
class Counters(ctypes.Structure):
    _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(x,ctypes.c_size_t) for x in ('peak','working','quota_peak_paged','quota_paged','quota_peak_nonpaged','quota_nonpaged','pagefile','peak_pagefile')]
c=Counters();c.cb=ctypes.sizeof(c)
ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
ok=ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),ctypes.byref(c),c.cb)
report={'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'runtime_seconds':time.perf_counter()-start,'peak_working_set_bytes':c.peak if ok else None,'memory_api_succeeded':bool(ok),'workload':'11 tests including 400 integer-oracle comparisons; two demo submissions; serial; process includes interpreter and unittest'}
(root/'measurements.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
raise SystemExit(not result.wasSuccessful())
